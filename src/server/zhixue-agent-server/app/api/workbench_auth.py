"""Browser-only passkey and password recovery endpoints."""

import os
from urllib.parse import urlsplit

from flask import Blueprint, current_app, g, request

from app.auth import passkeys, phone_recovery, service as auth
from app.settings import production


PREFIX = "/api/v2/workbench/auth"
PUBLIC_PATHS = {PREFIX + suffix for suffix in (
    "/passkeys/authentication-options", "/passkeys/login", "/phone-recovery/code", "/phone-recovery/reset",
)}
workbench_auth = Blueprint("workbench_auth", __name__, url_prefix=PREFIX)


@workbench_auth.before_request
def limit_auth_body():
    request.max_content_length = 32 * 1024


@workbench_auth.errorhandler(auth.AuthError)
def auth_error(error):
    return {"errorCode": error.error_code, "message": error.message, "details": error.details or None}, error.status


def _site(*, passkey=False):
    configured = os.getenv("WEBAUTHN_ORIGIN", "").strip().rstrip("/")
    expected = configured or request.host_url.rstrip("/")
    try:
        address = urlsplit(expected)
        host = address.hostname
        local = not production() and host in {"localhost", "127.0.0.1"}
        allowed_scheme = address.scheme == "https" or (local and address.scheme == "http")
        valid = (bool(host) and allowed_scheme and not any((address.username, address.password, address.path,
                                                          address.query, address.fragment))
                 and expected == f"{address.scheme}://{host}" + (f":{address.port}" if address.port else ""))
    except ValueError:
        valid, local, host = False, False, None
    if not valid or not (configured or local):
        raise auth.AuthError("AUTH_ORIGIN_REQUIRED", "此站点需要配置 HTTPS 登录地址", 503)
    if request.headers.get("Origin") != expected:
        raise auth.AuthError("AUTH_ORIGIN_MISMATCH", "请从工作台的正式网址发起验证", 403)
    if passkey and host == "127.0.0.1":
        raise auth.AuthError("PASSKEY_LOCALHOST_REQUIRED", "本机预览请使用 localhost 地址绑定或使用通行密钥", 400)
    return expected, host


def _body():
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise auth.AuthError("VALIDATION_ERROR", "请求数据格式无效", 400)
    return value


def _repo():
    return current_app.extensions["repository"]


def _token():
    token = getattr(g, "auth_token", "")
    if not token:
        raise auth.AuthError("UNAUTHORIZED", "请先登录", 401)
    return token


@workbench_auth.get("/passkeys")
def list_passkeys():
    _token()
    return {"passkeys": passkeys.list_keys(_repo(), g.current_user["userId"])}


@workbench_auth.post("/passkeys/registration-options")
def passkey_registration_options():
    token = _token()
    origin, rp_id = _site(passkey=True)
    return passkeys.registration_options(_repo(), token, _body().get("password"), origin, rp_id)


@workbench_auth.post("/passkeys/register")
def register_passkey():
    token = _token()
    origin, rp_id = _site(passkey=True)
    data = _body()
    return passkeys.register(_repo(), token, data.get("flowId"), data.get("credential"), origin, rp_id), 201


@workbench_auth.post("/passkeys/authentication-options")
def passkey_authentication_options():
    origin, rp_id = _site(passkey=True)
    return passkeys.authentication_options(_repo(), origin, rp_id)


@workbench_auth.post("/passkeys/login")
def passkey_login():
    origin, rp_id = _site(passkey=True)
    data = _body()
    return passkeys.login(_repo(), data.get("flowId"), data.get("credential"), origin, rp_id)


@workbench_auth.delete("/passkeys/<credential_id>")
def delete_passkey(credential_id):
    token = _token()
    _site()
    return passkeys.remove(_repo(), token, credential_id, _body().get("password"))


@workbench_auth.post("/phone-recovery/code")
def phone_recovery_code():
    _site()
    return phone_recovery.request_code(_repo(), _body().get("phone")), 202


@workbench_auth.post("/phone-recovery/reset")
def phone_recovery_reset():
    _site()
    data = _body()
    return phone_recovery.reset_password(_repo(), data.get("phone"), data.get("code"), data.get("newPassword"))
