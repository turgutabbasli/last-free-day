"""Claude through the official SDK, with structured outputs."""

from __future__ import annotations

import base64

import anthropic

from .base import Call, Misconfigured, RateLimited, RawReply, Refused, Unavailable


class AnthropicProvider:
    offline = False

    def __init__(self, effort: str = "medium", base_url: str | None = None):
        # Retries are ours, so that each one shows up in the event log.
        self.client = anthropic.Anthropic(max_retries=0, timeout=90.0, base_url=base_url)
        self.effort = effort

    def complete(self, model: str, call: Call) -> RawReply:
        content: list = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                      "data": base64.b64encode(png).decode()}}
                         for png in call.images]
        content.append({"type": "text", "text": call.user})
        try:
            reply = self.client.messages.create(
                model=model, max_tokens=16000, system=call.system,
                messages=[{"role": "user", "content": content}],
                output_config={"effort": self.effort, "format": {
                    "type": "json_schema", "schema": anthropic.transform_schema(call.schema)}},
            )
        except anthropic.RateLimitError as e:
            wait = e.response.headers.get("retry-after", "")
            raise RateLimited(str(e), float(wait) if wait.replace(".", "", 1).isdigit() else None) from e
        except (anthropic.APIConnectionError, anthropic.InternalServerError) as e:
            raise Unavailable(f"{type(e).__name__}: {e}") from e
        except anthropic.APIStatusError as e:
            raise Misconfigured(f"HTTP {e.status_code}: {e.message}") from e
        except anthropic.AnthropicError as e:  # no credentials
            raise Misconfigured(str(e)) from e
        if reply.stop_reason != "end_turn":
            raise Refused(f"the model stopped with '{reply.stop_reason}'")
        text = "".join(block.text for block in reply.content if block.type == "text")
        return RawReply(text, reply.usage.input_tokens, reply.usage.output_tokens)
