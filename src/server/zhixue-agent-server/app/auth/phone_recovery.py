"""Reset a web account using its verified phone and a recovery-only code."""

import hashlib
import logging
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import BoundedSemaphore

from werkzeug.security import generate_password_hash

from app.auth import service as auth, web_accounts


CODES = "workbench_phone_recovery"
_sms_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="phone-recovery")
_sms_slots = BoundedSemaphore(8)
_logger = logging.getLogger(__name__)


def _account(repo, phone):
    holders = auth.find_users_by_phone(repo, phone)
    if len(holders) == 1 and holders[0].get("phoneVerified"):
        return holders[0]
    return None


def _key(phone):
    return hashlib.sha256(phone.encode()).hexdigest()


@auth.atomic_auth
def _reserve_code(repo, phone):
    user = _account(repo, phone)
    if user is None:
        return None
    current = auth._now()
    key = _key(phone)
    old = repo.get(CODES, key) or {}
    window = auth._parse_optional_time(old.get("windowStartedAt"))
    last = auth._parse_optional_time(old.get("lastSentAt"))
    if last and current - last < timedelta(seconds=auth.VERIFICATION_RESEND_SECONDS):
        return None
    count = old["sendCount"] if window and current - window < timedelta(hours=24) else 0
    if count >= 5:
        return None
    code = f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_hex(16)
    repo.save(CODES, key, {"userId": user["userId"], "passwordVersion": web_accounts.password_version(user),
                           "digest": auth._verification_hash(code, salt), "salt": salt, "attempts": 0,
                           "expiresAt": auth._iso(current + timedelta(seconds=auth.VERIFICATION_CODE_TTL_SECONDS)),
                           "lastSentAt": auth._iso(current), "windowStartedAt": auth._iso(window if count else current),
                           "sendCount": count + 1})
    return code, salt


@auth.atomic_auth
def _release_failed_delivery(repo, phone, salt):
    key = _key(phone)
    record = repo.get(CODES, key)
    if record and record.get("salt") == salt:
        repo.save(CODES, key, {"userId": record["userId"], "lastSentAt": record["lastSentAt"],
                               "windowStartedAt": record["windowStartedAt"], "sendCount": record["sendCount"] - 1})


def request_code(repo, phone):
    target = auth.normalize_phone(phone)
    if not web_accounts.sms_configured():
        raise auth.AuthError("SMS_NOT_CONFIGURED", "短信找回暂不可用，请尝试使用通行密钥", 503)
    if not _sms_slots.acquire(blocking=False):
        raise auth.AuthError("SMS_BUSY", "短信服务暂忙，请稍后重试", 503)
    try:
        future = _sms_pool.submit(_send_if_bound, repo, target)
    except RuntimeError:
        _sms_slots.release()
        raise auth.AuthError("SMS_BUSY", "短信服务暂忙，请稍后重试", 503) from None
    future.add_done_callback(_sms_finished)
    return {"resendAfterSeconds": auth.VERIFICATION_RESEND_SECONDS}


def _send_if_bound(repo, phone):
    reserved = _reserve_code(repo, phone)
    if reserved is None:
        return
    code, salt = reserved
    try:
        web_accounts.send_binding_sms(phone, code)
    except web_accounts.SmsDeliveryUnknown:
        raise
    except auth.AuthError:
        _release_failed_delivery(repo, phone, salt)
        raise


def _sms_finished(future):
    _sms_slots.release()
    if not future.cancelled() and future.exception() is not None:
        _logger.warning("phone_recovery_sms_failed")


def purge(repo, user):
    phone = user.get("phone")
    if phone:
        key = _key(phone)
        record = repo.get(CODES, key)
        if record and record["userId"] == user["userId"]:
            repo.delete(CODES, key)


@auth.atomic_auth
def reset_password(repo, phone, code, password):
    target = auth.normalize_phone(phone)
    clean_password = auth.normalize_password(password)
    if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code):
        raise auth.AuthError("VALIDATION_ERROR", "请输入 6 位短信验证码", 400)
    key = _key(target)
    record = repo.get(CODES, key)
    user = _account(repo, target)
    rejected = auth.AuthError("CODE_INVALID", "验证码无效，请重新获取", 400)
    if (not user or not record or not record.get("digest") or record["userId"] != user["userId"]
            or record["passwordVersion"] != web_accounts.password_version(user) or record["attempts"] >= auth.VERIFICATION_MAX_ATTEMPTS
            or auth._parse_optional_time(record["expiresAt"]) <= auth._now()):
        raise rejected
    if not secrets.compare_digest(auth._verification_hash(code, record["salt"]), record["digest"]):
        repo.save(CODES, key, dict(record, attempts=record["attempts"] + 1))
        raise rejected
    repo.save(CODES, key, {field: record[field] for field in ("userId", "lastSentAt", "windowStartedAt", "sendCount")})
    user["passwordHash"] = generate_password_hash(clean_password)
    auth.revoke_all_sessions(repo, user["userId"])
    return web_accounts.issue_login(repo, user)
