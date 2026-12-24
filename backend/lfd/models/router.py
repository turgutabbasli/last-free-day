"""Runs a call: backoff, then the fallback model, then a clear stop. Checks the shape of every answer."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ValidationError

from ..config import Settings
from ..lab import Staged, Trouble
from .anthropic_api import AnthropicProvider
from .base import Call, Misconfigured, Provider, RateLimited, RawReply, Refused, Unavailable, cost_usd
from .offline import OfflineProvider
from .openai_compatible import OpenAICompatibleProvider

Log = Callable[[str, dict[str, Any]], None]
TRIES = 3
LONGEST_WAIT = 20.0  # seconds. A provider that asks for more is out for now, so the next model takes over.
REST = 60.0
LONGEST_REST = 600.0
MINUTE_LIMIT = 65.0  # when every model is out, wait this long at most before the case pauses


class Paused(Exception):
    """No model can answer right now. The case waits."""


class NeedsHuman(Exception):
    """The models answered, but not in a usable way."""


def make_provider(name: str, settings: Settings) -> Provider:
    if name == "offline":
        return OfflineProvider()
    if name == "anthropic":
        return AnthropicProvider(settings.effort)
    if name == "openai":
        return OpenAICompatibleProvider(settings.openai_base_url, settings.openai_api_key)
    raise Misconfigured(f"unknown model provider '{name}'")


class Router:
    def __init__(self, settings: Settings, *, providers: dict[str, Provider] | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.providers = dict(providers or {})
        self.sleep = sleep
        self.targets: list[tuple[str, str]] = []
        self.resting: dict[tuple[str, str], float] = {}  # model -> when to put it first again
        for spec in (settings.main_model, settings.fallback_model):
            if spec:
                name, _, model = spec.partition(":")
                self.targets.append((name, model))
                if name not in self.providers:
                    self.providers[name] = make_provider(name, settings)

    def run[T: BaseModel](self, call: Call, log: Log, trouble: Trouble | None = None) -> T:
        reply = self._ask(call, log, trouble)
        try:
            return call.schema.model_validate_json(reply.text)  # type: ignore[return-value]
        except ValidationError as e:
            problem = _short(e)
        log("model_output_invalid", {"task": call.task, "problem": problem})
        repair = Call(task=call.task, system=call.system, schema=call.schema, images=call.images,
                      payload=call.payload, user=f"{call.user}\n\nYour last answer could not be used:\n{problem}\n"
                                                 "Answer again and follow the schema exactly.")
        reply = self._ask(repair, log, trouble)
        try:
            return call.schema.model_validate_json(reply.text)  # type: ignore[return-value]
        except ValidationError as e:
            log("model_output_invalid", {"task": call.task, "problem": _short(e)})
            raise NeedsHuman(f"The model gave an unusable answer twice ({call.task}).") from e

    def _ask(self, call: Call, log: Log, trouble: Trouble | None) -> RawReply:
        reply, reasons, asked = self._round(call, log, trouble)
        if reply is None and 0 < asked <= MINUTE_LIMIT:
            log("model_retry", {"task": call.task, "model": "every model", "attempt": 1, "problem": "rate limited",
                                "detail": "a limit per minute", "wait_seconds": asked})
            self.sleep(asked)
            self.resting.clear()
            reply, reasons, _ = self._round(call, log, trouble)
        if reply is None:
            raise Paused("; ".join(reasons) + ".")
        return reply

    def _round(self, call: Call, log: Log, trouble: Trouble | None) -> tuple[RawReply | None, list[str], float]:
        """Asks each model in turn. Without an answer: the reasons, and the shortest wait that a provider asked for."""
        reasons: list[str] = []
        waits: list[float] = []
        now = time.monotonic()
        # A model that just failed goes to the back of the line, so that each call does not wait for it again.
        for name, model in sorted(self.targets, key=lambda t: self.resting.get(t, 0) > now):
            provider = self.providers[name]
            for attempt in range(1, TRIES + 1):
                started = time.monotonic()
                try:
                    if trouble:
                        trouble.before(self.targets.index((name, model)))
                    reply = provider.complete(model, call)
                except (RateLimited, Unavailable) as e:
                    kind = "rate limited" if isinstance(e, RateLimited) else "unavailable"
                    asked = getattr(e, "retry_after", None) or 0
                    wait = max(asked, 2 ** (attempt - 1)) + random.uniform(0, 0.25)
                    last = attempt == TRIES or asked > LONGEST_WAIT
                    log("model_retry", {"task": call.task, "model": model, "attempt": attempt, "problem": kind,
                                        "detail": str(e)[:200], "wait_seconds": None if last else round(wait, 2)})
                    if last:
                        if not isinstance(e, Staged):
                            self.resting[name, model] = time.monotonic() + min(max(asked, REST), LONGEST_REST)
                        reasons.append(f"{model} is {kind}")
                        waits += [asked] if asked else []
                        break
                    self.sleep(wait)
                    continue
                except Refused as e:
                    log("model_retry", {"task": call.task, "model": model, "attempt": attempt, "problem": "refused",
                                        "detail": str(e)[:200], "wait_seconds": None})
                    reasons.append(f"{model} gave no answer")
                    break
                log("model_called", {
                    "task": call.task, "model": model, "offline": provider.offline,
                    "input_tokens": reply.input_tokens, "output_tokens": reply.output_tokens,
                    "cost_usd": Decimal(cost_usd(model, reply)), "seconds": round(time.monotonic() - started, 2)})
                return trouble.after(reply) if trouble else reply, [], 0
        return None, reasons, min(waits, default=0)


def _short(e: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, x['loc'])) or 'answer'}: {x['msg']}" for x in e.errors()[:5])
