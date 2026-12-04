"""Test the Flask, AgentArts and MCP boundaries without reaching the cloud."""

import io
import json
from types import SimpleNamespace

import pytest

from app import create_app
from app.agentarts import session
from app.agentarts.client import AgentArtsClient, AgentArtsError
from app.repositories import postgresql_repository
from zhixue_mcp import auth
from zhixue_mcp import server


def post_to_mcp(repository, payload, key):
    """Exercise the real HTTP handler without occupying a local port."""
    body = json.dumps(payload).encode()
    handler = object.__new__(server.McpHandler)
    handler.path = "/mcp"
    handler.repository = repository
    handler.api_key = "mcp-test-key"
    handler.headers = {"Content-Length": str(len(body)), "X-API-Key": key}
    handler.rfile = io.BytesIO(body)
    responses = []
    handler._send_json = lambda status, response: responses.append((status, response))
    handler.do_POST()
    return responses[0]


def test_mcp_and_flask_share_implicit_sqlite_and_resolve_session_ref(tmp_path, monkeypatch):
    path = tmp_path / "learning-state.json"
    monkeypatch.setattr(server, "SERVER_ROOT", tmp_path)
    monkeypatch.setenv("ZHIXUE_DB", "sqlite")
    monkeypatch.setenv("ZHIXUE_REPOSITORY", str(path))
    monkeypatch.setenv("DEMO_ENABLED", "false")
    flask_repository = create_app().extensions["repository"]
    mcp_repository = None
    try:
        mcp_repository = server.open_repository()
        assert flask_repository.path == mcp_repository.path == str(path.with_suffix(".sqlite"))
        flask_repository.save("profiles", "u-test", {"userId": "u-test", "goal": "专用链路验证"})
        record = session.bind_session(
            flask_repository, user_id="u-test", chat_session_id="cloud-local", agent_id="a-test"
        )
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "get_learning_context",
                "arguments": {"sessionRef": record["sessionRef"]},
            },
        }
        status, reply = post_to_mcp(mcp_repository, payload, "bad-key")
        assert status == 401
        assert reply["errorCode"] == "UNAUTHORIZED"

        status, reply = post_to_mcp(mcp_repository, payload, "mcp-test-key")
        assert status == 200
        result = json.loads(reply["result"]["content"][0]["text"])
        assert result["ok"] is True
        assert result["data"]["goal"] == "专用链路验证"

        payload["params"]["arguments"]["sessionRef"] = "unknown-session"
        status, reply = post_to_mcp(mcp_repository, payload, "mcp-test-key")
        assert status == 200
        assert json.loads(reply["result"]["content"][0]["text"])["errorCode"] == "UNAUTHORIZED"
    finally:
        flask_repository.close()
        if mcp_repository is not None:
            mcp_repository.close()


def test_mcp_uses_postgresql_and_requires_initialized_schema(tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIXUE_REPOSITORY", str(tmp_path / "should-not-be-used.json"))
    monkeypatch.setenv("ZHIXUE_DB", " PostgreSQL ")
    monkeypatch.setenv("DATABASE_URL", "postgresql://test.invalid/test")
    calls = []

    def repository(database_url, check_schema=True):
        calls.append((database_url, check_schema))
        raise RuntimeError("database schema mismatch")

    monkeypatch.setattr(postgresql_repository, "PostgreSQLRepository", repository)
    with pytest.raises(RuntimeError, match="schema mismatch"):
        server.open_repository()
    assert calls == [("postgresql://test.invalid/test", True)]


def test_mcp_rejects_missing_postgresql_url_and_invalid_backend(tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIXUE_REPOSITORY", str(tmp_path / "should-not-be-used.json"))
    monkeypatch.setenv("ZHIXUE_DB", "postgresql")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        server.open_repository()

    monkeypatch.setenv("ZHIXUE_DB", "postgress")
    with pytest.raises(ValueError, match="ZHIXUE_DB"):
        server.open_repository()


def test_runtime_preserves_controller_inputs_in_both_envelopes(monkeypatch):
    cfg = SimpleNamespace(
        is_runtime=True, invocation_url=lambda: "https://gateway.test/run", api_key="test-api-key"
    )
    client = AgentArtsClient(cfg, tokens=None)
    requests = []

    def post(url, body, headers, **kwargs):
        requests.append(body)
        if len(requests) == 1:
            raise AgentArtsError("alternate envelope required", status=422)
        yield {"event": "done"}

    monkeypatch.setattr(client, "_post_stream", post)
    fields = {
        "query": "wrong value",
        "sessionRef": "sref-test",
        "trigger": "assessment",
        "courseName": "数据结构",
        "score": 0,
        "availableMinutes": 25,
        "perKnowledgeResults": [{"knowledgePointName": "二叉树"}],
        "review": "{}",
        "deadlineChanges": [],
    }
    assert list(client.run_agent("conversation", "verify", fields)) == [{"event": "done"}]
    expected = {
        **fields,
        "perKnowledgeResults": '[{"knowledgePointName":"二叉树"}]',
        "deadlineChanges": "[]",
    }
    expected.pop("query")
    assert requests == [
        {"inputs": {**expected, "query": "verify"}},
        {"query": "verify", "inputs": expected},
    ]
    assert fields["perKnowledgeResults"] == [{"knowledgePointName": "二叉树"}]


def test_runtime_never_falls_back_to_query_without_session_ref(monkeypatch):
    cfg = SimpleNamespace(
        is_runtime=True, invocation_url=lambda: "https://gateway.test/run", api_key="test-api-key"
    )
    client = AgentArtsClient(cfg, tokens=None)

    def post(url, body, headers, **kwargs):
        if not body.get("inputs", {}).get("sessionRef"):
            pytest.fail("runtime dropped the authenticated user's session ref")
        raise AgentArtsError("input rejected", status=422)
        yield

    monkeypatch.setattr(client, "_post_stream", post)
    with pytest.raises(AgentArtsError, match="input rejected"):
        list(client.run_agent("conversation", "verify", {"sessionRef": "sref-test"}))


def test_invalid_non_ascii_mcp_key_fails_closed():
    assert not auth.check_api_key("clé-invalide", "key-123")
