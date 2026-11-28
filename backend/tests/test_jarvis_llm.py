"""The AI endpoint Jarvis talks to: Claude, Groq or Gemini, chosen by an admin."""
import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.claude.claude_code_service import ClaudeCodeError
from app.routes import jarvis_llm
from app.services.claude_usage import ClaudeUsage

KEY = "gsk_test_key_for_jarvis_123456"


class FakeClaude:
    def __init__(self, answer="", error=None):
        self.answer, self.error, self.seen = answer, error, {}

    async def run_custom(self, prompt, options, timeout=120, sem=None):
        self.seen = {"prompt": prompt, "system": options.system_prompt, "model": options.model, "tools": options.tools}
        if self.error:
            raise ClaudeCodeError(self.error)
        return self.answer


def make(provider, claude=None, handler=None, monkeypatch=None):
    monkeypatch.setenv("GROQ_API_KEY", KEY)
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    app = FastAPI()
    usage = ClaudeUsage([], "", {})
    usage.jarvis_provider = provider
    app.state.claude_usage = usage
    app.state.claude = claude
    app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler or (lambda r: httpx.Response(200, json={}))))

    class S:  # the settings the endpoint reads
        jarvis_claude_model = "haiku"
        shared_claude_tokens = ()

    app.state.settings = S()
    app.include_router(jarvis_llm.router)
    return TestClient(app)


BODY = {"model": "qwen/x", "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": "Be Jarvis."}, {"role": "user", "content": "save: milk"}]}


def test_refuses_callers_without_the_key(monkeypatch):
    c = make("claude", FakeClaude("{}"), monkeypatch=monkeypatch)
    assert c.post("/internal/llm/v1/chat/completions", json=BODY).status_code == 401
    assert c.post("/internal/llm/v1/chat/completions", json=BODY, headers={"Authorization": "Bearer nope"}).status_code == 401


def test_claude_answers_in_openai_shape_with_json_instruction_and_chosen_model(monkeypatch):
    fake = FakeClaude('```json\n{"title": "Milk"}\n```')
    c = make("claude", fake, monkeypatch=monkeypatch)
    r = c.post("/internal/llm/v1/chat/completions", json=BODY, headers={"Authorization": f"Bearer {KEY}"})
    assert r.status_code == 200
    assert r.json()["choices"][0]["message"]["content"] == '{"title": "Milk"}'  # the code fence is removed
    assert fake.seen["prompt"] == "save: milk" and "Be Jarvis." in fake.seen["system"] and "ONE valid JSON object" in fake.seen["system"]
    assert fake.seen["model"] == "haiku" and fake.seen["tools"] == []  # Claude only writes text here, no tools


def test_claude_failure_is_a_normal_error_so_jarvis_can_use_its_backup(monkeypatch):
    c = make("claude", FakeClaude(error="usage limit reached"), monkeypatch=monkeypatch)
    r = c.post("/internal/llm/v1/chat/completions", json=BODY, headers={"Authorization": f"Bearer {KEY}"})
    assert r.status_code == 502 and "usage limit" in r.json()["error"]["message"]


def test_groq_and_gemini_are_forwarded_with_their_own_keys(monkeypatch):
    seen = {}

    def handler(request):
        seen.update(url=str(request.url), auth=request.headers["authorization"], body=request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    c = make("groq", handler=handler, monkeypatch=monkeypatch)
    assert c.post("/internal/llm/v1/chat/completions", json=BODY, headers={"Authorization": f"Bearer {KEY}"}).status_code == 200
    assert seen["url"].startswith("https://api.groq.com/") and seen["auth"] == f"Bearer {KEY}" and b"qwen/x" in seen["body"]
    c = make("gemini", handler=handler, monkeypatch=monkeypatch)
    c.post("/internal/llm/v1/chat/completions", json=BODY, headers={"Authorization": f"Bearer {KEY}"})
    assert "generativelanguage" in seen["url"] and seen["auth"] == "Bearer gem-key" and b"qwen/x" not in seen["body"]


def test_dashboard_keeps_the_per_feature_numbers_not_just_names(monkeypatch):
    """The Claude tab crashed when 'features' was replaced by a list of names."""
    import types
    from app.auth.dependencies import get_current_session
    from app.config import get_settings
    from app.routes import claude_routes
    from app.services.claude_switcher import AccountSwitcher
    from app.services.claude_usage import LimitsCache

    monkeypatch.setenv("ADMIN_EMAILS", "boss@example.com")
    get_settings.cache_clear()
    app = FastAPI()
    usage = ClaudeUsage([], "", {})
    usage.record_event({"token": None, "feature": "Jarvis", "ok": True, "input": 100, "output": 50, "cost": 0.01, "latency": 2.0})
    app.state.claude_usage, app.state.claude_limits = usage, LimitsCache()
    app.state.http = httpx.AsyncClient()
    app.state.switcher = AccountSwitcher(usage, app.state.claude_limits, app.state.http, {}, None, [], 90)
    app.state.jarvis_providers = ["claude"]
    app.dependency_overrides[get_current_session] = lambda: types.SimpleNamespace(user=types.SimpleNamespace(email="boss@example.com", name="B"))
    app.include_router(claude_routes.router)
    d = TestClient(app).get("/api/claude/dashboard").json()
    assert all(isinstance(f, dict) and "share" in f and "tokensPerCall" in f for f in d["features"])
    assert {f["name"] for f in d["features"]} >= {"Meetings", "Jarvis"}
    get_settings.cache_clear()
