"""the model client: one http call to the messages api, forced to answer through a single tool whose
schema is the Interpretation. the model returns an intent, a language, a confidence and character spans
over the *masked* message for the address parts; app.interpret turns spans into text. it never returns
a date, a tms field or a reply, and nothing it says is executed: policy decides.

not exercised against the live api from the build environment (no key, no network route). the tests
use an injected transport. model id and key come from the environment, no default model is assumed."""
from __future__ import annotations

import os
from typing import Callable, Mapping

import httpx

from .crypto import Secret
from .llm_input import LLMInput

URL = "https://api.anthropic.com/v1/messages"
INTENTS = ["reschedule", "address_update", "prepaid", "refuse_rto", "opt_out", "abusive", "off_topic",
           "discount_request", "confirm_yes", "confirm_no", "already_received", "unsupported_request", "unclear"]
TOOL = {
    "name": "report_interpretation",
    "description": "report what the customer's latest message means. do not decide anything.",
    "input_schema": {
        "type": "object",
        "properties": {
            "intent": {"type": "string", "enum": INTENTS},
            "language": {"type": "string", "enum": ["en", "hi", "hinglish", "ta", "other"]},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "address_line1_span": {"type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2,
                                   "description": "[start, end) character span of the street address inside the latest message"},
            "landmark_span": {"type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2},
        },
        "required": ["intent", "language", "confidence"],
    },
}


class ModelError(Exception):
    """the call failed or answered in an unusable shape. only a class, never the payload."""


class AnthropicClient:
    def __init__(self, api_key: Secret, model: str, timeout: float = 15.0, max_tokens: int = 300,
                 post: Callable[..., httpx.Response] | None = None):
        if not model:
            raise ValueError("a model id is required")
        self._key, self.model, self.timeout, self.max_tokens = api_key, model, timeout, max_tokens
        self._post = post or httpx.post
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "AnthropicClient | None":
        key, model = env.get("ANTHROPIC_API_KEY"), env.get("INTERPRETER_MODEL")
        return cls(Secret(key), model) if key and model else None

    def interpret(self, payload: LLMInput) -> dict:
        user = "\n".join([payload.context, *(f"{who}: {text}" for who, text in payload.history),
                          "latest customer message:", payload.message.text])
        body = {"model": self.model, "max_tokens": self.max_tokens, "system": payload.system,
                "messages": [{"role": "user", "content": user}], "tools": [TOOL],
                "tool_choice": {"type": "tool", "name": TOOL["name"]}}
        try:
            r = self._post(URL, json=body, timeout=self.timeout,
                           headers={"x-api-key": self._key.reveal(), "anthropic-version": "2023-06-01",
                                    "content-type": "application/json"})
            r.raise_for_status()
            data = r.json()
        except Exception as e:  # noqa: BLE001 - never let an http error (which may echo headers) travel
            raise ModelError(type(e).__name__) from None
        self.calls += 1
        usage = data.get("usage") or {}
        self.input_tokens += int(usage.get("input_tokens", 0))
        self.output_tokens += int(usage.get("output_tokens", 0))
        for block in data.get("content", []):
            if block.get("type") == "tool_use" and block.get("name") == TOOL["name"]:
                return dict(block.get("input") or {})
        raise ModelError("no_tool_use")
