"""Browser authorization code login for the workbench."""

import re
from secrets import compare_digest

from flask import Blueprint, current_app, jsonify, redirect, request

from app.auth import huawei_account, huawei_web, service as auth


PREFIX = huawei_web.PREFIX
PUBLIC_PATHS = {PREFIX + suffix for suffix in ("/status", "/start", "/callback", "/finish")}
STATE_COOKIE = "__Host-ark-huawei-state"
HANDOFF_COOKIE = "__Host-ark-huawei-login"
COOKIE_OPTIONS = {"secure": True, "httponly": True, "samesite": "Lax", "path": "/"}
workbench_huawei = Blueprint("workbench_huawei", __name__, url_prefix=PREFIX)


@workbench_huawei.errorhandler(auth.AuthError)
def auth_error(error):
    return {"errorCode": error.error_code, "message": error.message}, error.status


def _repo():
    return current_app.extensions["repository"]


def _at_origin(config):
    return config is not None and request.host_url.rstrip("/") == config.origin


def _require_origin():
    config = huawei_web.configuration()
    if config is None:
        raise auth.AuthError("HUAWEI_WEB_UNAVAILABLE", "华为账号登录尚未开通", 503)
    if not _at_origin(config) or request.headers.get("Origin") != config.origin:
        raise auth.AuthError("AUTH_ORIGIN_MISMATCH", "请从工作台的正式 HTTPS 网址发起华为账号登录", 403)
    return config


@workbench_huawei.get("/status")
def status():
    config = huawei_web.configuration()
    return {"ready": _at_origin(config), "origin": config.origin if config else ""}


@workbench_huawei.post("/start")
def start():
    config = _require_origin()
    state = huawei_web.issue(_repo(), "state", huawei_web.STATE_TTL, clientId=config.client_id)
    response = redirect(config.authorization_url(state), code=303)
    response.headers["Referrer-Policy"] = "no-referrer"
    response.set_cookie(STATE_COOKIE, state, max_age=huawei_web.STATE_TTL, **COOKIE_OPTIONS)
    response.delete_cookie(HANDOFF_COOKIE, **COOKIE_OPTIONS)
    return response


def _return_to_workbench(outcome):
    response = redirect("/demo?huawei=" + outcome, code=303)
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@workbench_huawei.get("/callback")
def callback():
    config = huawei_web.configuration()
    if not _at_origin(config):
        return _return_to_workbench("unavailable")
    state = request.args.get("state", "")
    expected = request.cookies.get(STATE_COOKIE, "")
    if (not huawei_web.TICKET_PATTERN.fullmatch(state) or not expected.isascii() or
            not compare_digest(state, expected) or not huawei_web.take(_repo(), state, "state", config.client_id)):
        return _return_to_workbench("failed")

    if request.args.get("error"):
        response = _return_to_workbench("cancelled")
    else:
        code = request.args.get("code", "")
        if not re.fullmatch(r"[\x21-\x7e]{1,4096}", code):
            response = _return_to_workbench("failed")
        else:
            response = _authorize(config, code)
    response.delete_cookie(STATE_COOKIE, **COOKIE_OPTIONS)
    return response


def _authorize(config, code):
    try:
        open_id, _ = huawei_account.exchange_authorization_code(
            code, config.client_id, config.secret, redirect_uri=config.callback)
    except auth.AuthError as error:
        return _return_to_workbench("failed" if error.status == 401 else "unavailable")
    ticket = huawei_web.issue(_repo(), "login", huawei_web.HANDOFF_TTL, clientId=config.client_id,
                              subject=f"web:{config.client_id}:{open_id}")
    response = _return_to_workbench("ready")
    response.set_cookie(HANDOFF_COOKIE, ticket, max_age=huawei_web.HANDOFF_TTL, **COOKIE_OPTIONS)
    return response


@auth.atomic_auth
def _sign_in(repo, ticket, client_id):
    proof = huawei_web.take(repo, ticket, "login", client_id)
    if proof is None:
        raise auth.AuthError("AUTH_INVALID", "华为登录请求已失效，请重新授权", 401)
    return auth.login_with_huawei(repo, proof["subject"], "")


@workbench_huawei.post("/finish")
def finish():
    config = _require_origin()
    result = _sign_in(_repo(), request.cookies.get(HANDOFF_COOKIE, ""), config.client_id)
    response = jsonify(result)
    response.delete_cookie(HANDOFF_COOKIE, **COOKIE_OPTIONS)
    return response
