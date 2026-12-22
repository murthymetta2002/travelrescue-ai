import pytest


@pytest.fixture(autouse=True)
def isolate_provider_configuration(monkeypatch):
    """Unit tests use mocked OpenAI transport unless explicitly testing Gemini."""
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("OPENCODE_API_KEY", "")
    monkeypatch.setattr("backend.llm.load_dotenv", lambda: None)

    def unexpected_request(*args, **kwargs):
        raise AssertionError("Unit tests must mock any model request.")

    monkeypatch.setattr("requests.post", unexpected_request)
