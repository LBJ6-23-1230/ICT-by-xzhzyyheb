"""Named web accounts and verified phone binding for the browser."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

import requests
from werkzeug.security import generate_password_hash

from app.auth import service as auth

LOGIN_NAMES = "web_login_names"
BINDINGS = "web_phone_bindings"
PHONE_LIMITS = "web_phone_sms_limits"
LOGIN_NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,31}")
PHONE_LOGIN = re.compile(r"(?:\+?86)?1[3-9]\d{9}")


def normalize_login_name(value):
    name = value.strip().lower() if isinstance(value, str) else ""
    if not LOGIN_NAME.fullmatch(name):
        raise auth.AuthError("VALIDATION_ERROR", "账号名需为 3 至 32 位字母、数字、点、横线或下划线", 400)
    return name


def active_user(repo, user_id):
    user = repo.get(auth.USERS, user_id)
    if not user or user.get("status") != "active":
        raise auth.AuthError("UNAUTHORIZED", "登录已失效，请重新登录", 401)
    return user


@auth.atomic_auth
def register(repo, login_name, nickname, password):
    name = normalize_login_name(login_name)
    if PHONE_LOGIN.fullmatch(name):
        raise auth.AuthError("VALIDATION_ERROR", "账号名不能使用手机号格式", 400)
    name_shown = auth.normalize_nickname(nickname)
    clean_password = auth.normalize_password(password)
    if repo.get(LOGIN_NAMES, name):
        raise auth.AuthError("ACCOUNT_EXISTS", "该账号名已被使用", 409)
    user_id = auth._new_user_id()
    while repo.get(auth.USERS, user_id):
        user_id = auth._new_user_id()
    stamp = auth._iso(auth._now())
    user = {
        "userId": user_id, "loginName": name, "nickname": name_shown, "grade": "", "avatar": "",
        "phone": "", "phoneVerified": False, "authProvider": "local", "authSubject": "",
        "status": "active", "createdAt": stamp, "lastLoginAt": stamp,
        "passwordHash": generate_password_hash(clean_password),
    }
    repo.save(auth.USERS, user_id, user)
    repo.save(LOGIN_NAMES, name, {"userId": user_id})
    auth.provision_starter_profile(repo, user_id, name_shown)
    session = auth.create_session(repo, user_id)
    return {"user": auth._public_user(user), "token": session["token"], "expiresAt": session["expiresAt"],
            "demoDataSeeded": False}


@auth.atomic_auth
def login(repo, account, password):
    raw = account.strip() if isinstance(account, str) else ""
    if PHONE_LOGIN.fullmatch(raw):
        return auth.login_by_phone(repo, raw, password)
    name = normalize_login_name(raw)
    record = repo.get(LOGIN_NAMES, name) or {}
    user = repo.get(auth.USERS, record["userId"]) if record.get("userId") else None
    if not user or user.get("status") != "active":
        raise auth.AuthError("UNAUTHORIZED", "账号或密码错误", 401)
    auth._verify_password(user, password)
    return issue_login(repo, user)


def issue_login(repo, user):
    user["lastLoginAt"] = auth._iso(auth._now())
    repo.save(auth.USERS, user["userId"], user)
    session = auth.create_session(repo, user["userId"])
    return {"user": auth._public_user(user), "token": session["token"], "expiresAt": session["expiresAt"]}


def password_version(user):
    return hashlib.sha256((user.get("passwordHash") or "").encode()).hexdigest()


def sms_config():
    return {field: os.getenv("HUAWEI_SMS_" + field.upper(), "").strip()
            for field in ("endpoint", "app_key", "app_secret", "sender", "template_id", "signature")}


def sms_configured():
    config = sms_config()
    return all(config[field] for field in ("endpoint", "app_key", "app_secret", "sender", "template_id"))


class SmsDeliveryUnknown(auth.AuthError):
    """The provider may have accepted the request before the response failed."""


def send_binding_sms(phone, code):
    if not sms_configured():
        raise auth.AuthError("SMS_NOT_CONFIGURED", "尚未配置短信服务，手机号暂不可绑定", 503)
    config = sms_config()
    endpoint = config["endpoint"].rstrip("/")
    address = urlsplit(endpoint)
    if address.scheme != "https" or not address.hostname or address.username or address.query or address.fragment:
        raise auth.AuthError("SMS_NOT_CONFIGURED", "短信服务接入地址配置无效", 503)
    if not address.path or address.path == "/":
        endpoint += "/sms/batchSendSms/v1"
    nonce = secrets.token_hex(16)
    timestamp = auth._now().strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = hashlib.sha256((nonce + timestamp + config["app_secret"]).encode()).hexdigest()
    password_digest = base64.b64encode(digest.encode()).decode()
    headers = {
        "Authorization": 'WSSE realm="SDP",profile="UsernameToken",type="Appkey"',
        "X-WSSE": f'UsernameToken Username="{config["app_key"]}",PasswordDigest="{password_digest}",Nonce="{nonce}",Created="{timestamp}"',
    }
    form = {"from": config["sender"], "to": "+86" + phone, "templateId": config["template_id"],
            "templateParas": json.dumps([code])}
    if config["signature"]:
        form["signature"] = config["signature"]
    try:
        response = requests.post(endpoint, data=form, headers=headers, timeout=8, allow_redirects=False)
        payload = response.json()
        accepted = response.ok and isinstance(payload, dict) and payload.get("code") == "000000"
    except (requests.RequestException, ValueError) as error:
        raise SmsDeliveryUnknown("SMS_DELIVERY_FAILED", "短信服务暂未确认验证码请求，请稍后重试", 503) from error
    if not accepted:
        raise auth.AuthError("SMS_DELIVERY_FAILED", "短信服务暂未接收验证码请求，请稍后重试", 503)


@auth.atomic_auth
def start_binding(repo, user_id, phone, password):
    user = active_user(repo, user_id)
    auth._verify_password(user, password)
    target = auth.normalize_phone(phone)
    holders = auth.find_users_by_phone(repo, target)
    if any(holder["userId"] != user_id for holder in holders):
        raise auth.AuthError("PHONE_ALREADY_REGISTERED", "该手机号已绑定其他账号", 409)

    current = auth._now()
    phone_key = hashlib.sha256(target.encode()).hexdigest()
    limits = []
    for key in ("account:" + user_id, "phone:" + phone_key):
        row = repo.get(PHONE_LIMITS, key) or {}
        start = auth._parse_optional_time(row.get("startedAt"))
        count = row.get("sent", 0) if start and current - start < timedelta(hours=24) else 0
        last = auth._parse_optional_time(row.get("lastSentAt"))
        if last and (current - last).total_seconds() < auth.VERIFICATION_RESEND_SECONDS:
            raise auth.AuthError("RATE_LIMITED", "验证码发送过于频繁，请稍后再试", 429)
        if count >= 5:
            raise auth.AuthError("RATE_LIMITED", "验证码请求已达到今日上限", 429)
        limits.append((key, {"userId": user_id, "startedAt": row["startedAt"] if count else auth._iso(current),
                             "sent": count + 1, "lastSentAt": auth._iso(current)}))

    code = f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_hex(16)
    send_binding_sms(target, code)
    for key, row in limits:
        repo.save(PHONE_LIMITS, key, row)
    repo.save(BINDINGS, user_id, {"userId": user_id, "phone": target, "salt": salt,
        "digest": auth._verification_hash(code, salt), "attempts": 0,
        "expiresAt": auth._iso(current + timedelta(seconds=auth.VERIFICATION_CODE_TTL_SECONDS)),
        "passwordHash": user["passwordHash"]})
    return {"phoneMasked": auth.mask_phone(target), "expiresInSeconds": auth.VERIFICATION_CODE_TTL_SECONDS}


@auth.atomic_auth
def finish_binding(repo, user_id, phone, code):
    user = active_user(repo, user_id)
    target = auth.normalize_phone(phone)
    record = repo.get(BINDINGS, user_id) or {}
    expires_at = auth._parse_optional_time(record.get("expiresAt"))
    if (record.get("phone") != target or record.get("passwordHash") != user.get("passwordHash")
            or expires_at is None or expires_at <= auth._now()):
        raise auth.AuthError("CODE_EXPIRED", "请为这个号码重新获取验证码", 400)
    if record["attempts"] >= auth.VERIFICATION_MAX_ATTEMPTS:
        raise auth.AuthError("CODE_LOCKED", "验证次数用完，请重新获取验证码", 429)
    if not isinstance(code, str) or not re.fullmatch(r"\d{6}", code.strip()):
        raise auth.AuthError("VALIDATION_ERROR", "请输入 6 位短信验证码", 400)
    if not secrets.compare_digest(auth._verification_hash(code.strip(), record["salt"]), record["digest"]):
        repo.save(BINDINGS, user_id, dict(record, attempts=record["attempts"] + 1))
        raise auth.AuthError("CODE_INVALID", "验证码不正确", 400)
    if any(holder["userId"] != user_id for holder in auth.find_users_by_phone(repo, target)):
        raise auth.AuthError("PHONE_ALREADY_REGISTERED", "该手机号已绑定其他账号", 409)
    user = dict(user, phone=target, phoneVerified=True)
    repo.save(auth.USERS, user_id, user)
    repo.delete(BINDINGS, user_id)
    return {"user": auth._public_user(user)}


@auth.atomic_auth
def deactivate(repo, user_id, password):
    user = active_user(repo, user_id)
    auth._verify_password(user, password)
    owner = "account:" + user_id
    for turn in repo.query("workbench_turns", {"owner": owner}):
        key = hashlib.sha256(f"{owner}\0{turn['sessionId']}\0{turn['turnId']}".encode()).hexdigest()
        repo.delete("workbench_turns", key)
    repo.delete(BINDINGS, user_id)
    auth.deactivate_user(repo, user_id)
    return {"status": "deactivated"}
