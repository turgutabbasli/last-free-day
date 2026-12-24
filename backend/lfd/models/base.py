from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

from pydantic import BaseModel


@dataclass(frozen=True)
class Call:
    """One structured request. `payload` is the same input as data; only the offline stand-in reads it."""

    task: str
    system: str
    user: str
    schema: type[BaseModel]
    images: list[bytes] = field(default_factory=list)  # PNG
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RawReply:
    text: str
    input_tokens: int
    output_tokens: int


class RateLimited(Exception):
    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class Unavailable(Exception):
    """The provider failed in a way that may pass: timeout, connection, 5xx."""


class Refused(Exception):
    """The model declined or stopped without a usable answer. Another model may still answer."""


class Misconfigured(Exception):
    """Wrong key, model name or request. Retrying cannot help."""


class Provider(Protocol):
    offline: bool

    def complete(self, model: str, call: Call) -> RawReply: ...


# USD per million tokens (input, output). Anthropic price list as of 10 December 2026, Google paid tier as read on
# 25 December 2026. On the Google free tier nothing is billed, so there these are list prices, not money spent.
PRICES: dict[str, tuple[Decimal, Decimal]] = {
    "claude-opus-5-6": (Decimal(4), Decimal(20)),
    "claude-sonnet-5-6": (Decimal(2), Decimal(10)),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "gemini-4-hydrogen": (Decimal("1.50"), Decimal("7.50")),
    "gemini-3.5-flash-lite": (Decimal("0.30"), Decimal("2.50")),
    "gemini-3.1-flash-lite": (Decimal("0.25"), Decimal("1.50")),
    "stand-in": (Decimal(0), Decimal(0)),
}


def cost_usd(model: str, reply: RawReply) -> Decimal:
    """Unknown models are charged at the highest known price, so the limits stay on the safe side."""
    rate_in, rate_out = PRICES.get(model) or max(PRICES.values())
    return (rate_in * reply.input_tokens + rate_out * reply.output_tokens) / 1_000_000
