"""Backoff, fallback, repair and pause, and the two real adapters against a local HTTP server."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from pydantic import BaseModel

from lfd.config import Settings
from lfd.models.anthropic_api import AnthropicProvider
from lfd.models.base import Call, Misconfigured, RateLimited, RawReply, Refused, Unavailable, cost_usd
from lfd.models.openai_compatible import OpenAICompatibleProvider
from lfd.models.router import NeedsHuman, Paused, Router


class Answer(BaseModel):
    word: str


CALL = Call(task="test", system="s", user="u", schema=Answer, images=[b"png"])
GOOD = RawReply('{"word": "ok"}', 10, 5)


class Script:
    offline = False

    def __init__(self, *steps):
        self.steps, self.calls = list(steps), []

    def complete(self, model, call):
        self.calls.append((model, call))
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def run(main, backup=None):
    log, naps = [], []
    settings = Settings(database_url="", main_model="a:big", fallback_model="b:small" if backup else "")
    router = Router(settings, providers={"a": main, "b": backup or Script()}, sleep=naps.append)
    try:
        result = router.run(CALL, lambda t, d: log.append((t, d)))
    except (Paused, NeedsHuman) as e:
        result = e
    return result, log, naps


def test_backoff_then_success():
    result, log, naps = run(Script(RateLimited("429", 5), Unavailable("503"), GOOD))
    assert result.word == "ok" and [t for t, _ in log] == ["model_retry", "model_retry", "model_called"]
    assert 5 <= naps[0] < 5.3 and 2 <= naps[1] < 2.3  # honours retry-after, then doubles


def test_fallback_model_after_three_limits():
    result, log, _ = run(Script(*[RateLimited("429")] * 3), Script(GOOD))
    assert result.word == "ok" and log[-1][1]["model"] == "small"


def test_pause_with_reason_when_both_are_limited():
    result, _, _ = run(Script(*[RateLimited("429")] * 3), Script(*[RateLimited("429")] * 3))
    assert isinstance(result, Paused) and str(result) == "big is rate limited; small is rate limited."


def test_one_repair_then_a_person():
    main = Script(RawReply('{"wor', 1, 1), GOOD)
    assert run(main)[0].word == "ok" and "could not be used" in main.calls[1][1].user
    result, log, _ = run(Script(RawReply("{}", 1, 1), RawReply("[]", 1, 1), GOOD))
    assert isinstance(result, NeedsHuman) and [t for t, _ in log].count("model_output_invalid") == 2


def test_unknown_model_is_priced_high():
    assert cost_usd("mystery", GOOD) == cost_usd("claude-opus-5-6", GOOD) > 0


@pytest.fixture
def server():
    """A real HTTP server with one canned reply. It keeps the requests it gets."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            self.server.seen.append((self.path, body))
            status, headers, reply = self.server.reply
            data = json.dumps(reply).encode()
            self.send_response(status)
            for k, v in {"content-type": "application/json", "content-length": str(len(data)), **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    httpd.seen = []
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()


def claude_reply(stop="end_turn"):
    return 200, {}, {"id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
                     "content": [{"type": "text", "text": '{"word": "ok"}'}], "stop_reason": stop,
                     "stop_sequence": None, "usage": {"input_tokens": 7, "output_tokens": 3}}


def openai_reply():
    return 200, {}, {"choices": [{"finish_reason": "stop", "message": {"content": '{"word": "ok"}'}}],
                     "usage": {"prompt_tokens": 7, "completion_tokens": 3}}


@pytest.fixture(params=["anthropic", "openai"])
def adapter(request, server, monkeypatch):
    base = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    if request.param == "anthropic":
        return AnthropicProvider(base_url=base), claude_reply()
    return OpenAICompatibleProvider(base + "/v1", "test"), openai_reply()


def test_adapter_success(server, adapter):
    provider, server.reply = adapter
    assert provider.complete("claude-opus-5-6", CALL) == RawReply('{"word": "ok"}', 7, 3)
    path, body = server.seen[0]
    assert body["model"] == "claude-opus-5-6"
    if path == "/v1/messages":
        assert body["output_config"]["format"]["schema"]["additionalProperties"] is False
        assert "temperature" not in body and "thinking" not in body


@pytest.mark.parametrize(("status", "error"), [(429, RateLimited), (503, Unavailable), (400, Misconfigured),
                                               (401, Misconfigured)])
def test_adapter_errors(server, adapter, status, error):
    provider, _ = adapter
    server.reply = (status, {"retry-after": "7"}, {"error": {"type": "x", "message": "no"}})
    with pytest.raises(error) as caught:
        provider.complete("m", CALL)
    assert len(server.seen) == 1  # the adapter itself never retries
    if status == 429:
        assert caught.value.retry_after == 7


def test_claude_refusal_is_not_an_answer(server, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    server.reply = claude_reply("refusal")
    with pytest.raises(Refused):
        AnthropicProvider(base_url=f"http://127.0.0.1:{server.server_port}").complete("m", CALL)
