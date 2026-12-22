import json

import pytest
import requests

from backend.llm import (
    OPENCODE_MODEL,
    ModelConfig,
    gemini_json,
    model_config,
    opencode_json,
)


def test_gemini_transport_authentication_and_schema(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    config = model_config()
    assert config.provider == "gemini"
    assert "test-gemini-key" not in repr(config)
    recorded = {}

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {
                "modelVersion": "gemini-3.5-flash-lite",
                "usageMetadata": {"totalTokenCount": 12},
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {"text": "internal thought", "thought": True},
                                {"text": json.dumps({"answer": "ok"})},
                            ]
                        },
                    }
                ],
            }

    def post(url, **kwargs):
        recorded.update({"url": url, **kwargs})
        return Response()

    monkeypatch.setattr("backend.llm.requests.post", post)
    schema = {"type": "object", "properties": {"answer": {"type": "string"}}}
    result, meta = gemini_json(config, "instruction", "data", schema, 100, (5, 10))
    assert result == {"answer": "ok"}
    assert meta["model_version"] == config.model
    assert meta["usage"]["totalTokenCount"] == 12
    assert (
        recorded["url"]
        == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent"
    )
    assert recorded["headers"] == {"x-goog-api-key": "test-gemini-key"}
    assert recorded["allow_redirects"] is False
    assert recorded["json"]["generationConfig"]["responseJsonSchema"] == schema


@pytest.mark.parametrize(
    "result",
    [
        {"candidates": []},
        {
            "candidates": [
                {"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "{}"}]}}
            ]
        },
    ],
)
def test_gemini_rejects_incomplete_output(monkeypatch, result):
    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return result

    monkeypatch.setattr("backend.llm.requests.post", lambda *args, **kwargs: Response())
    with pytest.raises(ValueError):
        gemini_json(
            ModelConfig("gemini", "gemini-3.5-flash-lite", "test"),
            "a",
            "b",
            {},
            20,
            (5, 10),
        )


def test_gemini_rejects_model_id_with_path():
    with pytest.raises(ValueError):
        gemini_json(
            ModelConfig("gemini", "gemini-x/../../bad", "test"),
            "a",
            "b",
            {},
            20,
            (5, 10),
        )


def test_gemini_retries_transient_capacity_error(monkeypatch):
    class Response:
        def __init__(self, status):
            self.status_code = status

        def raise_for_status(self):
            assert self.status_code == 200

        def json(self):
            return {
                "candidates": [
                    {"finishReason": "STOP", "content": {"parts": [{"text": "{}"}]}}
                ]
            }

    results = iter([Response(503), Response(503), Response(200)])
    delays = []
    monkeypatch.setattr(
        "backend.llm.requests.post", lambda *args, **kwargs: next(results)
    )
    monkeypatch.setattr("backend.llm.sleep", delays.append)
    value, _ = gemini_json(
        ModelConfig("gemini", "gemini-3.5-flash-lite", "test"),
        "a",
        "b",
        {},
        20,
        (5, 10),
    )
    assert value == {}
    assert delays == [2, 4]


@pytest.mark.parametrize("status, expected_attempts", [(429, 1), (503, 3), (401, 1)])
def test_gemini_stops_at_bounded_failure(monkeypatch, status, expected_attempts):
    attempts = []
    response = requests.Response()
    response.status_code = status

    def post(*args, **kwargs):
        attempts.append(status)
        return response

    monkeypatch.setattr("backend.llm.requests.post", post)
    monkeypatch.setattr("backend.llm.sleep", lambda _seconds: None)
    with pytest.raises(requests.HTTPError):
        gemini_json(
            ModelConfig("gemini", "gemini-3.5-flash-lite", "test"),
            "a",
            "b",
            {},
            20,
            (5, 10),
        )
    assert len(attempts) == expected_attempts


def test_opencode_only_approved_model(monkeypatch):
    requests_seen = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "model": OPENCODE_MODEL,
                "choices": [
                    {"finish_reason": "stop", "message": {"content": '{"ok":true}'}}
                ],
            }

    def post(url, **kwargs):
        requests_seen.append((url, kwargs))
        return Response()

    monkeypatch.setattr("backend.llm.requests.post", post)
    value, meta = opencode_json(
        ModelConfig("opencode", OPENCODE_MODEL, "test-key"), "a", "b", {}, 1024, (5, 10)
    )
    assert value == {"ok": True}
    assert meta["model"] == "deepseek-v4.1-flash"
    assert requests_seen[0][1]["json"]["model"] == "deepseek-v4.1-flash"
    assert requests_seen[0][1]["allow_redirects"] is False
    with pytest.raises(ValueError):
        opencode_json(
            ModelConfig("opencode", "deepseek-v4-pro", "test-key"),
            "a",
            "b",
            {},
            1024,
            (5, 10),
        )
    assert len(requests_seen) == 1
    value, meta = opencode_json(
        ModelConfig("opencode", OPENCODE_MODEL, "test-key", "go"),
        "a",
        "b",
        {},
        1024,
        (5, 10),
    )
    assert value == {"ok": True}
    assert meta["plan"] == "go"
    assert (
        requests_seen[-1][0]
        == "https://opencode.ai/inference/go/openai/v1/chat/completions"
    )
    assert requests_seen[-1][1]["headers"]["x-opencode-session"].startswith("ses_")


def test_opencode_rejects_unapproved_returned_model(monkeypatch):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "model": "deepseek-v4-pro",
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            }

    monkeypatch.setattr("backend.llm.requests.post", lambda *args, **kwargs: Response())
    with pytest.raises(ValueError, match="approved DeepSeek"):
        opencode_json(
            ModelConfig("opencode", OPENCODE_MODEL, "test-key", "go"),
            "a",
            "b",
            {},
            1024,
            (5, 10),
        )
