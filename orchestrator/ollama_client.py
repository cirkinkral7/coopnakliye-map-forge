"""Minimal Ollama chat client with model fallback, timeout, and cooldown."""

from __future__ import annotations

import json
import time
from typing import Any

import requests

from tools.settings import ForgeSettings


class OllamaClient:
    def __init__(self, settings: ForgeSettings) -> None:
        self.settings = settings
        self._last_request_at = 0.0
        self.active_model = settings.ollama_model

    def available_models(self) -> list[str]:
        try:
            response = requests.get(
                f"{self.settings.ollama_host}/api/tags",
                timeout=min(10, self.settings.ollama_timeout_sec),
            )
            response.raise_for_status()
            models = response.json().get("models", [])
            names: list[str] = []
            for item in models:
                name = str(item.get("name") or item.get("model") or "")
                if name:
                    names.append(name)
            return names
        except requests.RequestException:
            return []

    def is_available(self) -> bool:
        return bool(self.available_models())

    def resolve_model(self) -> str | None:
        names = self.available_models()
        if not names:
            return None
        preferred = [self.settings.ollama_model, self.settings.ollama_fallback_model, "qwen2.5-coder:7b"]
        for candidate in preferred:
            for name in names:
                if name == candidate or name.startswith(candidate):
                    self.active_model = name
                    return name
        self.active_model = names[0]
        return names[0]

    def _cooldown(self) -> None:
        elapsed = time.time() - self._last_request_at
        wait_for = self.settings.cooldown_sec - elapsed
        if wait_for > 0:
            time.sleep(wait_for)

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        format_schema: dict[str, Any] | None = None,
        seed: int | None = None,
    ) -> dict[str, Any]:
        model = self.resolve_model()
        if model is None:
            raise RuntimeError("Ollama is not reachable")
        self._cooldown()
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": self.settings.ollama_temperature,
                "seed": seed if seed is not None else self.settings.default_seed,
            },
        }
        if tools:
            payload["tools"] = tools
        if format_schema is not None:
            payload["format"] = format_schema
        response = requests.post(
            f"{self.settings.ollama_host}/api/chat",
            json=payload,
            timeout=self.settings.ollama_timeout_sec,
        )
        self._last_request_at = time.time()
        response.raise_for_status()
        return response.json()

    def parse_json_content(self, chat_response: dict[str, Any]) -> dict[str, Any]:
        message = chat_response.get("message") or {}
        content = message.get("content") or ""
        if isinstance(content, dict):
            return content
        text = str(content).strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.startswith("json"):
                text = text[4:]
        return json.loads(text)
