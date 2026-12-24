"""The failure lab: four faults that a visitor can put into a case.

Only the cause is staged, at the edge where the outside world would fail: the process, the model provider, the text
of the model's answer, or an evidence source. Everything that happens next is the ordinary code. A fault belongs to
one case, sits in its event log, and is gone once it has fired.
"""

from __future__ import annotations

from typing import Literal, Protocol

from .models.base import RateLimited, RawReply

Fault = Literal["crash", "rate_limit", "bad_output", "source_down"]
# The model task that a fault waits for, so that there is something on screen when it strikes.
TASK = {"rate_limit": "evidence", "bad_output": "draft"}
SOURCE = "get_terminal_closures"


class Staged(RateLimited):
    """A limit from the lab. It must not make the worker avoid that model for other visitors."""


class Trouble(Protocol):
    def before(self, target: int) -> None: ...

    def after(self, reply: RawReply) -> RawReply: ...


class Limited:
    """The provider answers HTTP 429: for every model, or only for the main one."""

    def __init__(self, everyone: bool):
        self.everyone = everyone

    def before(self, target: int) -> None:
        if self.everyone or target == 0:
            raise Staged("HTTP 429, staged by the failure lab")

    def after(self, reply: RawReply) -> RawReply:
        return reply


class Cut:
    """The real answer of the model arrives with its second half missing."""

    def before(self, target: int) -> None:
        pass

    def after(self, reply: RawReply) -> RawReply:
        return RawReply(reply.text[:len(reply.text) // 2], reply.input_tokens, reply.output_tokens)
