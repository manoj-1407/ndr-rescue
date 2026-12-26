"""Free-tier LLM clients (Google Gemini & Groq) over httpx, matching the LLMClient protocol.

Both return the exact same Interpretation dict as AnthropicClient:
  {"intent", "language", "confidence", "address_line1_span", "landmark_span"}
and sit behind app.llm_input.build_llm_input (PII guard) + FallbackInterpreter.
"""
from __future__ import annotations

import json
import os
from typing import Callable, Mapping

import httpx

from .crypto import Secret
from .llm_anthropic import INTENTS
from .llm_input import LLMInput

_SCHEMA_HINT = (
    f"Return ONLY a JSON object with keys: "
    f"intent (one of {INTENTS}), "
    f"language (one of ['en','hi','hinglish','ta','other']), "
    f"confidence (number 0..1), "
    f"optional address_line1_span ([start, end) char offsets in latest customer message), "
    f"optional landmark_span ([start, end) char offsets in latest customer message)."
)


def _format_user(payload: LLMInput) -> str:
    return "\n".join([
        payload.context,
        *(f"{who}: {text}" for who, text in payload.history),
        "latest customer message:",
        payload.message.text,
    ])


class GeminiClient:
    """Google AI Studio Gemini client (free tier at aistudio.google.com/apikey)."""

    def __init__(
        self,
        api_key: Secret,
        model: str = "gemini-2.0-flash",
        timeout: float = 15.0,
        post: Callable[..., httpx.Response] | None = None,
    ):
        self._key, self.model, self.timeout = api_key, model, timeout
        self._post = post or httpx.post
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "GeminiClient | None":
        key = env.get("GEMINI_API_KEY")
        if not key:
            return None
        return cls(Secret(key), env.get("INTERPRETER_MODEL") or "gemini-2.0-flash")

    def interpret(self, payload: LLMInput) -> dict:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body = {
            "systemInstruction": {"parts": [{"text": payload.system + "\n" + _SCHEMA_HINT}]},
            "contents": [{"role": "user", "parts": [{"text": _format_user(payload)}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 300},
        }
        try:
            r = self._post(
                url,
                params={"key": self._key.reveal()},
                json=body,
                timeout=self.timeout,
                headers={"content-type": "application/json"},
            )
            r.raise_for_status()
            data = r.json()
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(type(e).__name__) from None
        self.calls += 1
        usage = data.get("usageMetadata") or {}
        self.input_tokens += int(usage.get("promptTokenCount", 0))
        self.output_tokens += int(usage.get("candidatesTokenCount", 0))
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)


class GroqClient:
    """Groq OpenAI-compatible client (free tier at console.groq.com)."""

    URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(
        self,
        api_key: Secret,
        model: str = "llama-3.3-70b-versatile",
        timeout: float = 15.0,
        post: Callable[..., httpx.Response] | None = None,
    ):
        self._key, self.model, self.timeout = api_key, model, timeout
        self._post = post or httpx.post
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "GroqClient | None":
        key = env.get("GROQ_API_KEY")
        if not key:
            return None
        return cls(Secret(key), env.get("INTERPRETER_MODEL") or "llama-3.3-70b-versatile")

    def interpret(self, payload: LLMInput) -> dict:
        body = {
            "model": self.model,
            "temperature": 0.0,
            "max_tokens": 300,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": payload.system + "\n" + _SCHEMA_HINT},
                {"role": "user", "content": _format_user(payload)},
            ],
        }
        try:
            r = self._post(
                self.URL,
                json=body,
                timeout=self.timeout,
                headers={"Authorization": f"Bearer {self._key.reveal()}", "content-type": "application/json"},
            )
            r.raise_for_status()
            data = r.json()
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(type(e).__name__) from None
        self.calls += 1
        usage = data.get("usage") or {}
        self.input_tokens += int(usage.get("prompt_tokens", 0))
        self.output_tokens += int(usage.get("completion_tokens", 0))
        return json.loads(data["choices"][0]["message"]["content"])
