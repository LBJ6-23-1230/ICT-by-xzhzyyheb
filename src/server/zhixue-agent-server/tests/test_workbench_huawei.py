from urllib.parse import parse_qs, urlsplit

import pytest

from app import create_app
from app.auth import huawei_account


ORIGIN = "https://study.example.com"
ROOT = "/api/v2/workbench/auth/huawei"


@pytest.fixture
def workbench(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("DEMO_ENABLED", "0")
    monkeypatch.setenv("HUAWEI_WEB_ORIGIN", ORIGIN)
    monkeypatch.setenv("HUAWEI_WEB_CLIENT_ID", "1001")
    monkeypatch.setenv("HUAWEI_WEB_CLIENT_SECRET", "fake-huawei-web-secret")
    return create_app(tmp_path / "huawei.json").test_client()


def request(client, part, method="GET", **kwargs):
    return client.open(ROOT + part, base_url=ORIGIN, method=method, **kwargs)


def start(client):
    result = request(client, "/start", "POST", headers={"Origin": ORIGIN})
    assert result.status_code == 303
    authority = urlsplit(result.location)
    assert (authority.scheme, authority.netloc, authority.path) == (
        "https", "oauth-login.cloud.huawei.com", "/oauth2/v3/authorize",
    )
    params = parse_qs(authority.query)
    assert params["redirect_uri"] == [ORIGIN + ROOT + "/callback"]
    assert params["scope"] == ["openid"]
    assert "client_secret" not in params
    assert "Secure" in result.headers["Set-Cookie"] and "HttpOnly" in result.headers["Set-Cookie"]
    return params["state"][0]


def test_web_authorization_reuses_its_own_account_and_consumes_handoff(workbench, monkeypatch):
    exchanges = []

    def provider(url, fields):
        exchanges.append((url, fields))
        if len(exchanges) % 2:
            assert fields == {
                "grant_type": "authorization_code", "code": "provider-code",
                "client_id": "1001", "client_secret": "fake-huawei-web-secret",
                "redirect_uri": ORIGIN + ROOT + "/callback",
            }
            return {"access_token": "provider-token"}, ""
        assert fields["access_token"] == "provider-token"
        return {"client_id": "1001", "type": 0, "expire_in": 300, "open_id": "verified-huawei-id"}, ""

    monkeypatch.setattr(huawei_account, "_post_form", provider)
    users = []
    for _ in range(2):
        state = start(workbench)
        callback = request(workbench, "/callback", query_string={"code": "provider-code", "state": state})
        assert callback.location == "/demo?huawei=ready"
        assert "provider-token" not in str(callback.headers)
        assert callback.headers["Referrer-Policy"] == "no-referrer"
        assert request(workbench, "/finish", "POST", headers={"Origin": "https://foreign.example"}).status_code == 403
        finished = request(workbench, "/finish", "POST", headers={"Origin": ORIGIN})
        assert finished.status_code == 200
        users.append(finished.get_json())
        assert request(workbench, "/finish", "POST", headers={"Origin": ORIGIN}).status_code == 401
    assert users[0]["user"]["userId"] == users[1]["user"]["userId"]
    assert users[0]["created"] is True and users[1]["created"] is False


def test_callback_rejects_wrong_browser_and_can_report_cancellation(workbench, monkeypatch):
    monkeypatch.setattr(huawei_account, "_post_form", lambda *args: pytest.fail("unexpected provider call"))
    assert request(workbench, "/start", "POST", headers={"Origin": "https://foreign.example"}).status_code == 403
    state = start(workbench)
    stranger = workbench.application.test_client()
    assert request(stranger, "/callback", query_string={"code": "no-code", "state": state}).location == "/demo?huawei=failed"
    assert request(workbench, "/callback", query_string={"error": "access_denied", "state": state}).location == "/demo?huawei=cancelled"
    assert request(workbench, "/callback", query_string={"code": "no-code", "state": state}).location == "/demo?huawei=failed"


def test_current_public_ip_can_direct_users_to_the_configured_origin(workbench, monkeypatch):
    reply = workbench.get(ROOT + "/status", base_url="http://192.0.2.5:5002")
    assert reply.get_json() == {"ready": False, "origin": ORIGIN}
    assert request(workbench, "/status").get_json() == {"ready": True, "origin": ORIGIN}
    monkeypatch.delenv("HUAWEI_WEB_CLIENT_SECRET")
    assert request(workbench, "/status").get_json() == {"ready": False, "origin": ""}
