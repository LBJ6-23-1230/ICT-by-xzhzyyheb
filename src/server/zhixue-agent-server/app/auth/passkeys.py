"""Discoverable WebAuthn credentials for the browser workbench."""

import hashlib
import json
import re
import secrets
from datetime import timedelta

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorAttachment,
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app.auth import service as auth, web_accounts


KEYS = "workbench_passkeys"
FLOWS = "workbench_passkey_flows"
FLOW_TTL = timedelta(minutes=2)


def _user_handle(user_id):
    return hashlib.sha256(b"zhixue-passkey\0" + user_id.encode()).digest()


def _session_user(repo, token):
    user = auth.resolve_session(repo, token)
    if user is None:
        raise auth.AuthError("UNAUTHORIZED", "登录已失效，请重新登录", 401)
    return user


def _issue_flow(repo, options, origin, purpose, token="", user=None):
    now = auth._now()
    for old in repo.query(FLOWS, limit=20):
        if auth._parse_optional_time(old["expiresAt"]) > now:
            break
        repo.delete(FLOWS, old["flowId"])
    flow_id = f"{int(now.timestamp())}.{secrets.token_urlsafe(24)}"
    row = {"flowId": flow_id, "challenge": bytes_to_base64url(options.challenge), "origin": origin,
           "purpose": purpose, "expiresAt": auth._iso(now + FLOW_TTL)}
    if user is not None:
        row.update(userId=user["userId"], sessionHash=hashlib.sha256(token.encode()).hexdigest(),
                   passwordVersion=web_accounts.password_version(user))
    repo.save(FLOWS, flow_id, row)
    return {"flowId": flow_id, "publicKey": json.loads(options_to_json(options))}


def _take_flow(repo, flow_id, origin, purpose, token="", user=None):
    record = repo.get(FLOWS, flow_id) if isinstance(flow_id, str) and len(flow_id) <= 60 else None
    if (not record or record["purpose"] != purpose or record["origin"] != origin
            or auth._parse_optional_time(record["expiresAt"]) <= auth._now()):
        raise auth.AuthError("PASSKEY_FLOW_EXPIRED", "验证请求已失效，请重新开始", 400)
    if user is not None and (record["userId"] != user["userId"]
                             or record["sessionHash"] != hashlib.sha256(token.encode()).hexdigest()
                             or record["passwordVersion"] != web_accounts.password_version(user)):
        raise auth.AuthError("UNAUTHORIZED", "账号验证已失效，请重新开始", 401)
    repo.delete(FLOWS, flow_id)
    return base64url_to_bytes(record["challenge"])


def _key_record(repo, credential_id):
    if isinstance(credential_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,1364}", credential_id):
        return repo.get(KEYS, credential_id)
    return None


def list_keys(repo, user_id):
    return [{"id": row["credentialId"], "createdAt": row["createdAt"]}
            for row in repo.query(KEYS, {"userId": user_id})]


def purge(repo, user_id):
    for key in list_keys(repo, user_id):
        repo.delete(KEYS, key["id"])
    for flow in repo.query(FLOWS, {"userId": user_id}):
        repo.delete(FLOWS, flow["flowId"])


@auth.atomic_auth
def registration_options(repo, token, password, origin, rp_id, *, platform=False):
    user = _session_user(repo, token)
    auth._verify_password(user, password)
    keys = list_keys(repo, user["userId"])
    if len(keys) >= 10:
        raise auth.AuthError("PASSKEY_LIMIT", "已达到通行密钥数量上限，请先移除一把", 409)
    options = generate_registration_options(
        rp_id=rp_id, rp_name="知序方舟", user_id=_user_handle(user["userId"]),
        user_name=user.get("loginName") or user["userId"], user_display_name=user["nickname"],
        authenticator_selection=AuthenticatorSelectionCriteria(
            authenticator_attachment=AuthenticatorAttachment.PLATFORM if platform else None,
            resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED,
        ), exclude_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(key["id"])) for key in keys],
    )
    return _issue_flow(repo, options, origin, "register", token, user)


@auth.atomic_auth
def register(repo, token, flow_id, credential, origin, rp_id):
    user = _session_user(repo, token)
    challenge = _take_flow(repo, flow_id, origin, "register", token, user)
    if not isinstance(credential, dict):
        raise auth.AuthError("PASSKEY_INVALID", "无法验证这把通行密钥，请重新绑定", 400)
    try:
        verified = verify_registration_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=rp_id,
            expected_origin=origin, require_user_verification=True,
        )
    except (WebAuthnException, ValueError, TypeError) as exc:
        raise auth.AuthError("PASSKEY_INVALID", "无法验证这把通行密钥，请重新绑定", 400) from exc
    credential_id = bytes_to_base64url(verified.credential_id)
    if repo.get(KEYS, credential_id):
        raise auth.AuthError("PASSKEY_EXISTS", "这把通行密钥已经绑定，请选择其他密钥", 409)
    if len(list_keys(repo, user["userId"])) >= 10:
        raise auth.AuthError("PASSKEY_LIMIT", "已达到通行密钥数量上限，请先移除一把", 409)
    created_at = auth._iso(auth._now())
    repo.save(KEYS, credential_id, {"credentialId": credential_id, "userId": user["userId"],
                                   "publicKey": bytes_to_base64url(verified.credential_public_key),
                                   "signCount": verified.sign_count, "createdAt": created_at})
    return {"id": credential_id, "createdAt": created_at}


@auth.atomic_auth
def authentication_options(repo, origin, rp_id):
    options = generate_authentication_options(rp_id=rp_id, user_verification=UserVerificationRequirement.REQUIRED)
    return _issue_flow(repo, options, origin, "login")


@auth.atomic_auth
def login(repo, flow_id, credential, origin, rp_id):
    challenge = _take_flow(repo, flow_id, origin, "login")
    key = _key_record(repo, credential.get("id") if isinstance(credential, dict) else None)
    rejected = auth.AuthError("PASSKEY_INVALID", "无法用这把通行密钥登录，请重试或使用其他方式", 401)
    if not key:
        raise rejected
    user = repo.get(auth.USERS, key["userId"])
    if not user or user.get("status") != "active":
        raise rejected
    response = credential.get("response")
    if not isinstance(response, dict) or response.get("userHandle") != bytes_to_base64url(_user_handle(user["userId"])):
        raise rejected
    try:
        verified = verify_authentication_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=rp_id,
            expected_origin=origin, credential_public_key=base64url_to_bytes(key["publicKey"]),
            credential_current_sign_count=key["signCount"], require_user_verification=True,
        )
    except (WebAuthnException, ValueError, TypeError) as exc:
        raise rejected from exc
    repo.save(KEYS, key["credentialId"], dict(key, signCount=verified.new_sign_count))
    return web_accounts.issue_login(repo, user)


@auth.atomic_auth
def remove(repo, token, credential_id, password):
    user = _session_user(repo, token)
    auth._verify_password(user, password)
    key = _key_record(repo, credential_id)
    if not key or key["userId"] != user["userId"]:
        raise auth.AuthError("NOT_FOUND", "通行密钥不存在", 404)
    repo.delete(KEYS, credential_id)
    return {"status": "removed"}
