"""P-1: one place for every request to an AI model: tries again, falls back, checks the answer, keeps to the budget."""
import json
import uuid

import pytest
from pg import database, db  # noqa: F401
from test_workspaces import agency, person  # noqa: F401
from web import api, browser, code, outbox, sql  # noqa: F401

import httpx

from app.config import Settings, get_settings
from app.core.tenancy import tenant_session
from app.engine import context
from app.modules.ai_gateway import service as ai
from app.services import llm
from app.services.llm_prices import cost_micros
from app.utils import runtime_settings

CLAUDE = {**runtime_settings.DEFAULTS, "llm_provider": "claude", "llm_model": "claude-sonnet-5-6", "llm_base_url": "",
          "llm_keys": {"claude": "k1", "gemini": "k2"}}
BACKUP = {"provider": "gemini", "model": "gemini-3.5-flash"}


def claude(text, stop="end_turn", tokens=(1000, 200)):
    return httpx.Response(200, json={"content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}],
                                     "stop_reason": stop,
                                     "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1]}})


def chat(text, **usage):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                                     "usage": usage})


class Port:
    def __init__(self, why=None):
        self.why, self.runs = why, []

    def refusal(self):
        return self.why

    def record(self, run):
        self.runs.append(run)


@pytest.fixture
def ask(monkeypatch):
    """Ask with these answers from the provider, one after another. Remembers requests, waits and recorded runs."""
    def go(cfg, *answers, port=None, **kw):
        go.sent, go.waits, go.port, left = [], [], port or Port(), list(answers)

        def handler(request):
            go.sent.append((request.url.host, json.loads(request.content)))
            answer = left.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(llm.time, "sleep", go.waits.append)
        with context.use(context.EngineContext(get_settings(), None, {}, None, go.port)):
            return llm.chat_json("system", "user", cfg, client=httpx.Client(transport=httpx.MockTransport(handler)), **kw)
    return go


def test_claude_gets_no_settings_it_refuses(ask):
    assert ask(CLAUDE, claude('{"a": 1}'), purpose="texts") == {"a": 1}
    host, body = ask.sent[0]
    assert host == "api.anthropic.com" and "temperature" not in body and body["max_tokens"] >= 8000
    run = ask.port.runs[0]
    assert (run.purpose, run.outcome, run.tokens_in, run.tokens_out, run.cost_micros) == ("texts", "ok", 1000, 200, 4000)
    old = {**CLAUDE, "llm_model": "claude-haiku-4-5"}
    no = httpx.Response(400, json={"error": {"message": "This model does not support the effort parameter."}})
    assert ask(old, no, claude('{"a": 1}')) == {"a": 1}
    assert "output_config" not in ask.sent[1][1] and len(ask.port.runs) == 1


def test_a_model_that_wants_its_own_temperature(ask):
    cfg = {**CLAUDE, "llm_provider": "chatgpt", "llm_model": "gpt-6-luna", "llm_keys": {"chatgpt": "k"}}
    no = httpx.Response(400, json={"error": {"message": "Unsupported value: 'temperature' does not support 0.7"}})
    assert ask(cfg, no, chat("{}", prompt_tokens=10, completion_tokens=5)) == {}
    assert "temperature" not in ask.sent[1][1] and "response_format" in ask.sent[1][1]


def test_a_long_question_fits_into_a_local_model(ask):
    cfg = {**CLAUDE, "llm_provider": "ollama", "llm_model": "llama3.1:8b", "llm_base_url": "http://localhost:11434"}
    answer = httpx.Response(200, json={"message": {"content": "{}"}, "prompt_eval_count": 1, "eval_count": 1})
    ask(cfg, answer)
    assert "num_ctx" not in ask.sent[0][1]["options"]  # Ollama's own choice
    assert llm._context_size("x" * 30_000) == 12_288 and llm._context_size("x" * 10**6) == 32_768


def test_a_busy_provider_is_asked_again(ask):
    busy = httpx.Response(429, headers={"retry-after": "7"}, text="slow down")
    assert ask(CLAUDE, busy, httpx.Response(529, text="overloaded"), claude("{}")) == {}
    assert ask.waits == [7, 4] and [r.outcome for r in ask.port.runs] == ["rate_limited", "error", "ok"]
    with pytest.raises(llm.LLMError, match="529"):
        ask(CLAUDE, *[httpx.Response(529, text="overloaded")] * 3)
    with pytest.raises(llm.LLMError, match="429"):  # an hour is too long to wait
        ask(CLAUDE, httpx.Response(429, headers={"retry-after": "3600"}))
    with pytest.raises(llm.LLMError, match="401"):  # a wrong key stays wrong
        ask(CLAUDE, httpx.Response(401, text="bad key"))
    with pytest.raises(llm.LLMError, match="too long"):
        ask(CLAUDE, httpx.ReadTimeout("x"), httpx.ReadTimeout("x"))
    assert [r.outcome for r in ask.port.runs] == ["timeout"] * 2


def test_the_backup_model_steps_in(ask):
    cfg = {**CLAUDE, "llm_fallback": BACKUP}
    for bad in (httpx.Response(401), claude("I can't help with that", stop="refusal")):
        assert ask(cfg, bad, chat('{"b": 2}', prompt_tokens=10, completion_tokens=5, total_tokens=115)) == {"b": 2}
        assert [host for host, _ in ask.sent] == ["api.anthropic.com", "generativelanguage.googleapis.com"]
        assert ask.port.runs[1].tokens_out == 105  # with its thinking
    with pytest.raises(llm.LLMError, match="401"):  # says what is wrong with the model that was chosen
        ask(cfg, httpx.Response(401), httpx.Response(403))


def test_an_unusable_answer_is_asked_for_once_more(ask):
    def check(d):
        if "title" not in d:
            raise ValueError("no title")
    assert ask(CLAUDE, claude("Sure!"), claude('{"title": "T"}'), check=check) == {"title": "T"}
    assert [r.outcome for r in ask.port.runs] == ["invalid_output", "ok"] and ask.port.runs[0].tokens_in == 1000
    for bad in ("[1]", '{"hook": 1}'):
        with pytest.raises(llm.LLMError, match="incomplete"):
            ask(CLAUDE, claude(bad), claude(bad), check=check)
    with pytest.raises(llm.LLMError, match="cut off"):
        ask(CLAUDE, *[claude('{"title": "T"}', stop="max_tokens")] * 2)
    with pytest.raises(llm.LLMError, match="unknown form"):
        ask(CLAUDE, httpx.Response(200, json=[]))


def test_nothing_is_asked_when_the_budget_is_used_up(ask):
    with pytest.raises(llm.LLMError, match="used up"):
        ask({**CLAUDE, "llm_fallback": BACKUP}, port=Port("The budget is used up"))
    assert ask.sent == [] and ask.port.runs == []


def test_prices():
    assert cost_micros("claude", "claude-haiku-5-5", 1_000_000, 0) == 500_000  # long prompts cost more
    assert cost_micros("claude", "claude-haiku-4-5-20251001", 1000, 1000) == 6000
    assert cost_micros("chatgpt", "gpt-4o-mini-2024-07-18", 1000, 0) == 150
    for unknown in (("claude", "claude-new-9"), ("kimi", "kimi-k2-turbo-preview"), ("chatgpt", "gpt-4o-audio")):
        assert cost_micros(*unknown, 1000, 1000) is None
    assert cost_micros("gemini", "gemini-2.5-pro", 300_000, 10) is None


# ---------------------------------------------------------------- the hosted edition
@pytest.fixture
def boss(agency, monkeypatch, db):
    who = agency()
    monkeypatch.setattr(ai.llm, "list_models", lambda *a, **k: ["claude-sonnet-5-6", "gemini-3.5-flash"])
    for p in ("claude", "gemini"):
        who.ok("PUT", f"/ai/providers/{p}/key", key=f"sk-{p}-secret")
    return who


def prefs(who):
    with tenant_session(who.org_uuid) as s:
        return ai.preferences(s)


def test_choosing_a_backup_and_a_budget(boss):
    main = {"provider": "claude", "model": "claude-sonnet-5-6"}
    for wrong in ({"fallback": main}, {"fallback": {**BACKUP, "model": "no-such"}}, {"monthly_tokens": -1}):
        assert code(boss("PUT", "/ai/choice", **{**main, **wrong})) == (422, "invalid"), wrong
    full = {**main, "fallback": BACKUP, "monthly_tokens": 5000}
    assert boss.ok("PUT", "/ai/choice", **full) == full == boss.get("/ai/choice")
    p = prefs(boss)
    assert p["llm_keys"] == {"claude": "sk-claude-secret", "gemini": "sk-gemini-secret"} and p["llm_fallback"].items() >= BACKUP.items()
    assert p["llm_rank"] is True
    boss.ok("DELETE", "/ai/providers/gemini/key")
    assert boss.get("/ai/choice") == {**full, "fallback": None} and prefs(boss)["llm_fallback"] is None
    boss.ok("DELETE", "/ai/providers/claude/key")
    assert boss.get("/ai/choice") == {"provider": None, "model": None, "fallback": None, "monthly_tokens": 5000}
    assert prefs(boss) == {}


def test_the_ledger_keeps_the_budget_and_the_log(boss, agency, ask, db):
    boss.ok("PUT", "/ai/choice", provider="claude", model="claude-sonnet-5-6", monthly_tokens=2000)
    client, job = uuid.uuid4(), uuid.uuid4()
    port = ai.Ledger(boss.org_uuid, client, job)
    for _ in range(2):  # 1,200 tokens each: the second one may still start
        ask(CLAUDE, claude("{}"), port=port, purpose="texts")
    with pytest.raises(llm.LLMError, match="budget is used up"):
        ask(CLAUDE, port=port)
    used = boss.get("/ai/usage")
    used.pop("month_start")
    assert used == {"monthly_tokens": 2000, "tokens": 2400, "requests": 2, "failed": 0, "cost_micros": 8000, "unpriced": 0}
    first = boss.get("/ai/runs?limit=1")
    second = boss.get(f"/ai/runs?limit=1&cursor={first['next_cursor']}")
    assert second["next_cursor"] is None and second["items"][0]["id"] < first["items"][0]["id"]
    assert first["items"][0]["client_id"] == str(client) and first["items"][0]["purpose"] == "texts"

    sql(db, "UPDATE ai_runs SET created_at = created_at - interval '40 days'")  # a new month
    assert port.refusal() is None and boss.get("/ai/usage")["tokens"] == 0
    other = agency("rival")
    assert other.get("/ai/runs")["items"] == [] and other.get("/ai/usage")["requests"] == 0


def test_a_broken_log_does_not_lose_the_answer(boss, ask, monkeypatch):
    port = ai.Ledger(boss.org_uuid, None)
    monkeypatch.setattr(ai, "AiRun", lambda **kw: ai_run(**{**kw, "outcome": "nonsense"}))
    from app.modules.ai_gateway.models import AiRun as ai_run
    port.refusal = lambda: None
    assert ask(CLAUDE, claude('{"a": 1}'), port=port) == {"a": 1}


# ---------------------------------------------------------------- AI on the operator's own computer
@pytest.fixture
def own_ai(monkeypatch):
    monkeypatch.setattr(get_settings(), "local_ai", "ollama=http://localhost:11999/, lmstudio=http://127.0.0.1:1234/v1")
    asked = []
    monkeypatch.setattr(ai.llm, "list_models", lambda p, url, key="": asked.append((p, url, key)) or [
        "llama3.1:8b" if p == "ollama" else "gemini-3.5-flash"])
    return asked


def test_local_ai_needs_no_key_and_keeps_to_its_address(agency, own_ai, monkeypatch):
    who = agency()
    listed = {p["id"]: p for p in who.get("/ai/providers")["items"]}
    assert {i for i, p in listed.items() if p["local"]} == {"ollama", "lmstudio"} and "openai" not in listed
    assert who.get("/ai/providers/ollama/models")["items"] == ["llama3.1:8b"]
    assert own_ai == [("ollama", "http://localhost:11999", "")]
    assert code(who("PUT", "/ai/providers/ollama/key", key="sk-not-needed-1")) == (409, "wrong_state")
    who.ok("PUT", "/ai/providers/gemini/key", key="sk-gemini-secret")
    own = {"provider": "ollama", "model": "llama3.1:8b"}
    who.ok("PUT", "/ai/choice", **own, fallback=BACKUP)
    p = prefs(who)
    assert (p["llm_provider"], p["llm_base_url"], p["llm_keys"]) == (
        "ollama", "http://localhost:11999", {"gemini": "sk-gemini-secret"})
    who.ok("PUT", "/ai/choice", **BACKUP, fallback=own)
    assert prefs(who)["llm_fallback"] == {**own, "url": "http://localhost:11999"}
    who.ok("PUT", "/ai/choice", **own)
    monkeypatch.setattr(get_settings(), "local_ai", "")  # the operator took it away: clips are made without AI
    assert prefs(who) == {} and all(not p["local"] for p in who.get("/ai/providers")["items"])
    assert code(who("GET", "/ai/providers/ollama/models")) == (404, "not_found")


def test_a_local_backup_is_asked_at_its_address_without_a_key(ask):
    cfg = {**CLAUDE, "llm_fallback": {"provider": "lmstudio", "model": "m", "url": "http://mac.internal:1234/v1"}}
    assert ask(cfg, httpx.Response(401), chat("{}", prompt_tokens=1, completion_tokens=1)) == {}
    assert [host for host, _ in ask.sent] == ["api.anthropic.com", "mac.internal"]


@pytest.mark.parametrize("bad", ["ollama", "claude=https://x.example", "ollama=file:///etc", "ollama=http://u:p@h"])
def test_a_malformed_local_ai_stops_the_start(bad):
    with pytest.raises(ValueError, match="LOCAL_AI"):
        Settings(local_ai=bad)
