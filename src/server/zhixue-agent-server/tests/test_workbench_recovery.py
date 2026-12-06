import hashlib
import json
from datetime import datetime, timedelta, timezone
from threading import Event

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

from app import create_app
from app.auth import phone_recovery, service as auth, web_accounts


ORIGIN = "http://localhost:5000"
ROOT = "/api/v2/workbench/auth"
PASSWORD = "original-password"
PHONE = "13900001234"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("DEMO_ENABLED", "0")
    monkeypatch.setenv("WEBAUTHN_ORIGIN", "")
    monkeypatch.setenv("ZHIXUE_DB", "sqlite:" + str(tmp_path / "auth.sqlite"))
    app = create_app()
    client = app.test_client()
    record = client.post("/api/v1/auth/register", json={
        "loginName": "passkey-test", "nickname": "测试", "password": PASSWORD,
    }).get_json()
    return client, app.extensions["repository"], record


def call(client, path, body, token=None, origin=ORIGIN, method="POST"):
    headers = {"Origin": origin}
    if token:
        headers["Authorization"] = "Bearer " + token
    return client.open(ROOT + path, method=method, base_url=ORIGIN, headers=headers, json=body)


def test_local_guest_isolated_from_account_and_public_requests(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("DEMO_ENABLED", "1")
    monkeypatch.setenv("ZHIXUE_DB", "sqlite")
    app = create_app(tmp_path / "local.json", local_guest=True)
    client = app.test_client()
    assert client.get("/api/status").get_json()["auth"]["localGuest"] is True
    assert client.get("/api/v2/agent/catalog").status_code == 200
    assert client.post("/api/v1/auth/register", json={}).status_code == 404
    assert client.get("/api/v2/agent/catalog", headers={"Origin": "https://external.example"}).status_code == 403
    assert client.get("/api/status", base_url="http://external.example").status_code == 400


def test_guest_query_does_not_unlock_public_workbench(setup):
    client, _, _ = setup
    assert client.get("/demo?guest=local").status_code == 200
    assert client.get("/api/status").get_json()["auth"]["localGuest"] is False
    assert client.get("/api/v2/agent/catalog").status_code == 401


class VirtualAuthenticator:
    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = bytes(range(32))

    @staticmethod
    def client_data(options, ceremony):
        return json.dumps({"type": ceremony, "challenge": options["challenge"], "origin": ORIGIN}).encode()

    def credential(self, client_data, fields):
        identifier = bytes_to_base64url(self.credential_id)
        return {"id": identifier, "rawId": identifier, "type": "public-key",
                "response": {"clientDataJSON": bytes_to_base64url(client_data), **fields}}

    def register(self, options):
        key = self.key.public_key().public_numbers()
        public_key = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: key.x.to_bytes(32, "big"), -3: key.y.to_bytes(32, "big")})
        authenticator_data = (
            hashlib.sha256(b"localhost").digest() + b"\x45" + bytes(4) + bytes(16)
            + len(self.credential_id).to_bytes(2, "big") + self.credential_id + public_key
        )
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": authenticator_data})
        return self.credential(self.client_data(options, "webauthn.create"), {
            "attestationObject": bytes_to_base64url(attestation),
        })

    def assert_identity(self, options, user_handle, *, flags=b"\x05", count=1):
        auth_data = hashlib.sha256(b"localhost").digest() + flags + count.to_bytes(4, "big")
        data = self.client_data(options, "webauthn.get")
        signature = self.key.sign(auth_data + hashlib.sha256(data).digest(), ec.ECDSA(hashes.SHA256()))
        return self.credential(data, {"authenticatorData": bytes_to_base64url(auth_data),
                                      "signature": bytes_to_base64url(signature), "userHandle": user_handle})


def test_passkey_signs_into_existing_account_without_username_and_cannot_be_replayed(setup):
    client, _, account = setup
    token = account["token"]
    assert call(client, "/passkeys/registration-options", {"password": PASSWORD}).status_code == 401
    assert call(client, "/passkeys/registration-options", {"password": "wrong-password"}, token).status_code == 401
    start = call(client, "/passkeys/registration-options", {"password": PASSWORD}, token).get_json()
    creation = start["publicKey"]
    assert creation["authenticatorSelection"]["residentKey"] == "required"
    assert creation["authenticatorSelection"]["userVerification"] == "required"
    virtual = VirtualAuthenticator()
    registration = {"flowId": start["flowId"], "credential": virtual.register(creation)}
    created = call(client, "/passkeys/register", registration, token)
    assert created.status_code == 201
    assert call(client, "/passkeys/register", registration, token).status_code == 400

    start = call(client, "/passkeys/authentication-options", {}).get_json()
    assert not start["publicKey"].get("allowCredentials")
    proof = virtual.assert_identity(start["publicKey"], creation["user"]["id"])
    authentication = {"flowId": start["flowId"], "credential": proof}
    login = call(client, "/passkeys/login", authentication)
    assert login.status_code == 200
    assert login.get_json()["user"]["userId"] == account["user"]["userId"]
    assert call(client, "/passkeys/login", authentication).status_code == 400

    for options in ({"flags": b"\x01", "count": 2}, {"count": 1}):
        start = call(client, "/passkeys/authentication-options", {}).get_json()
        proof = virtual.assert_identity(start["publicKey"], creation["user"]["id"], **options)
        assert call(client, "/passkeys/login", {"flowId": start["flowId"], "credential": proof}).status_code == 401

    identifier = bytes_to_base64url(virtual.credential_id)
    other = client.post("/api/v1/auth/register", json={
        "loginName": "other-test", "nickname": "另一账号", "password": PASSWORD,
    }).get_json()
    assert call(client, "/passkeys/" + identifier, {"password": PASSWORD}, other["token"], method="DELETE").status_code == 404
    assert call(client, "/passkeys/" + identifier, {"password": PASSWORD}, token, method="DELETE").status_code == 200
    start = call(client, "/passkeys/authentication-options", {}).get_json()
    proof = virtual.assert_identity(start["publicKey"], creation["user"]["id"], count=2)
    assert call(client, "/passkeys/login", {"flowId": start["flowId"], "credential": proof}).status_code == 401


def test_passkey_options_are_scoped_to_the_trusted_origin(setup):
    client, _, _ = setup
    assert call(client, "/passkeys/authentication-options", {}, origin="https://other.example").status_code == 403
    options = call(client, "/passkeys/authentication-options", {}).get_json()["publicKey"]
    assert options["rpId"] == "localhost"
    assert len(base64url_to_bytes(options["challenge"])) >= 32


def test_public_recovery_status_uses_configured_domain_without_revealing_sms_secrets(setup, monkeypatch):
    client, _, _ = setup
    monkeypatch.setenv("WEBAUTHN_ORIGIN", "https://study.example.com")
    monkeypatch.setattr(web_accounts, "sms_configured", lambda: True)
    on_http = client.get(ROOT + "/status", base_url="http://192.0.2.5:5002")
    assert on_http.get_json() == {"origin": "https://study.example.com", "passkeyReady": False, "smsReady": False}
    on_https = client.get(ROOT + "/status", base_url="https://study.example.com")
    assert on_https.get_json() == {"origin": "https://study.example.com", "passkeyReady": True, "smsReady": True}


def test_device_binding_requests_a_platform_authenticator(setup):
    client, _, account = setup
    start = call(client, "/passkeys/registration-options",
                 {"password": PASSWORD, "platform": True}, account["token"])
    options = start.get_json()["publicKey"]["authenticatorSelection"]
    assert options["authenticatorAttachment"] == "platform"
    assert options["userVerification"] == "required"


def test_bind_phone_and_reset_password_through_the_sms_provider(setup, monkeypatch):
    client, _, account = setup
    for key, value in {"ENDPOINT": "https://sms.example.com", "APP_KEY": "test-key",
                       "APP_SECRET": "test-app-secret", "SENDER": "test-channel",
                       "TEMPLATE_ID": "test-template"}.items():
        monkeypatch.setenv("HUAWEI_SMS_" + key, value)
    sms_ready = Event()
    delivered = []

    def post(url, *, data, headers, timeout, allow_redirects):
        assert url == "https://sms.example.com/sms/batchSendSms/v1"
        assert data["to"] == "+86" + PHONE
        assert data["templateId"] == "test-template"
        assert headers["X-WSSE"].startswith('UsernameToken Username="test-key"')
        assert not allow_redirects
        delivered.append(json.loads(data["templateParas"])[0])
        if len(delivered) == 2:
            sms_ready.set()
        return type("Accepted", (), {"ok": True, "json": lambda self: {"code": "000000"}})()

    monkeypatch.setattr(web_accounts.requests, "post", post)
    headers = {"Authorization": "Bearer " + account["token"]}
    assert client.post("/api/v2/workbench/account/phone-code", headers=headers,
                       json={"phone": PHONE, "password": PASSWORD}).status_code == 200
    assert client.post("/api/v2/workbench/account/phone", headers=headers,
                       json={"phone": PHONE, "code": delivered[0]}).status_code == 200
    assert call(client, "/phone-recovery/code", {"phone": PHONE}).status_code == 202
    assert sms_ready.wait(5)
    recovered = call(client, "/phone-recovery/reset",
                     {"phone": PHONE, "code": delivered[1], "newPassword": "replacement-password"})
    assert recovered.status_code == 200
    assert recovered.get_json()["user"]["userId"] == account["user"]["userId"]


def test_skill_turn_preserves_the_button_id_for_history(setup):
    client, _, account = setup
    headers = {"Authorization": "Bearer " + account["token"]}
    path = "/api/v2/workbench/conversations/chat-test-session"
    turn = {"question": "学情画像", "reply": "打开画像查看掌握度。", "status": "completed",
            "channel": "skill", "skillId": "profile"}
    assert client.put(path + "/turns/turn-test", headers=headers, json=turn).status_code == 200
    saved = client.get(path, headers=headers).get_json()["turns"][0]
    assert saved["channel"] == "skill"
    assert saved["skillId"] == "profile"


@pytest.mark.parametrize("legacy", [False, True])
def test_phone_recovery_resets_existing_account_and_revokes_other_sessions(setup, monkeypatch, legacy):
    client, repo, account = setup
    if legacy:
        account = client.post("/api/v1/auth/register", json={"phone": PHONE, "password": PASSWORD}).get_json()
    login_name = PHONE if legacy else "passkey-test"
    monkeypatch.setattr(web_accounts, "sms_configured", lambda: True)
    delivered = {}
    sms_ready = Event()

    def deliver(phone, code):
        delivered[phone] = code
        sms_ready.set()

    monkeypatch.setattr(web_accounts, "send_binding_sms", deliver)
    user_id = account["user"]["userId"]
    user = repo.get("users", user_id)
    repo.save("users", user_id, dict(user, phone=PHONE, phoneVerified=True))

    unknown = call(client, "/phone-recovery/code", {"phone": "13900001235"})
    known = call(client, "/phone-recovery/code", {"phone": PHONE})
    assert known.status_code == unknown.status_code == 202
    assert known.get_json() == unknown.get_json()
    assert sms_ready.wait(5)
    code = delivered[PHONE]
    assert "code" not in known.get_json()
    assert call(client, "/phone-recovery/code", {"phone": PHONE}).status_code == 202
    assert delivered == {PHONE: code}

    reset = {"phone": PHONE, "code": code, "newPassword": "replacement-password"}
    result = call(client, "/phone-recovery/reset", reset)
    assert result.status_code == 200
    assert result.get_json()["user"]["userId"] == user_id
    assert result.get_json()["user"].get("loginName") == (None if legacy else login_name)
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + account["token"]}).status_code == 401
    assert call(client, "/phone-recovery/reset", reset).status_code == 400
    assert client.post("/api/v1/auth/login", json={"loginName": login_name, "password": PASSWORD}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"loginName": login_name, "password": reset["newPassword"]}).status_code == 200


def test_confirmed_sms_rejections_do_not_consume_the_daily_quota(setup, monkeypatch):
    _, repo, account = setup
    user_id = account["user"]["userId"]
    repo.save("users", user_id, dict(repo.get("users", user_id), phone=PHONE, phoneVerified=True))
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    monkeypatch.setattr(auth, "_now", lambda: now)

    def reject(_phone, _code):
        raise auth.AuthError("SMS_DELIVERY_FAILED", "测试拒绝", 503)

    monkeypatch.setattr(web_accounts, "send_binding_sms", reject)
    for _ in range(5):
        with pytest.raises(auth.AuthError, match="测试拒绝"):
            phone_recovery._send_if_bound(repo, PHONE)
        now += timedelta(seconds=61)

    delivered = {}
    monkeypatch.setattr(web_accounts, "send_binding_sms", delivered.__setitem__)
    phone_recovery._send_if_bound(repo, PHONE)
    result = phone_recovery.reset_password(repo, PHONE, delivered[PHONE], "replacement-password")
    assert result["user"]["userId"] == user_id
