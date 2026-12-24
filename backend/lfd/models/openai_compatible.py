"""Any endpoint that speaks the OpenAI chat completions format."""

from __future__ import annotations

import base64
import json
import re
from typing import Any

import httpx

from .base import Call, Misconfigured, RateLimited, RawReply, Refused, Unavailable


class OpenAICompatibleProvider:
    offline = False

    def __init__(self, base_url: str, api_key: str, transport: httpx.BaseTransport | None = None):
        if not base_url or not api_key:
            raise Misconfigured("OPENAI_BASE_URL and OPENAI_API_KEY must both be set")
        self.http = httpx.Client(base_url=base_url.rstrip("/") + "/", timeout=45.0, transport=transport,
                                 headers={"Authorization": f"Bearer {api_key}"})

    def complete(self, model: str, call: Call) -> RawReply:
        content: list[dict[str, Any]] = [{"type": "text", "text": call.user}]
        content += [{"type": "image_url", "image_url": {"url": "data:image/png;base64,"
                                                               + base64.b64encode(png).decode()}}
                    for png in call.images]
        # The schema goes into the prompt as well: not every compatible endpoint enforces it.
        schema = call.schema.model_json_schema()
        system = (f"{call.system}\n\nAnswer with one JSON object that is an instance of this schema. Do not repeat "
                  f"the schema itself:\n{json.dumps(schema)}")
        body = {"model": model, "response_format": {"type": "json_schema",
                                                    "json_schema": {"name": call.task, "schema": schema}},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
        try:
            reply = self.http.post("chat/completions", json=body)
        except httpx.TransportError as e:
            raise Unavailable(f"{type(e).__name__}: {e}") from e
        if reply.status_code == 429:
            wait = reply.headers.get("retry-after", "")
            # Google puts it in the body.
            if not wait and (hint := re.search(r'"retryDelay":\s*"([\d.]+)s"', reply.text)):
                wait = hint[1]
            raise RateLimited(f"HTTP 429: {' '.join(reply.text.split())[:160]}",
                              float(wait) if wait.replace(".", "", 1).isdigit() else None)
        if reply.status_code >= 500:
            raise Unavailable(f"HTTP {reply.status_code}")
        if reply.status_code >= 400:
            raise Misconfigured(f"HTTP {reply.status_code}: {reply.text[:300]}")
        data = reply.json()
        choice = data["choices"][0]
        if choice.get("finish_reason") not in ("stop", None) or not choice["message"].get("content"):
            raise Refused(f"the model stopped with '{choice.get('finish_reason')}'")
        usage = data.get("usage") or {}
        tokens_in = usage.get("prompt_tokens", 0)
        # Some endpoints count hidden reasoning only in the total. It is billed as output.
        tokens_out = max(usage.get("completion_tokens", 0), usage.get("total_tokens", 0) - tokens_in)
        return RawReply(choice["message"]["content"], tokens_in, tokens_out)
