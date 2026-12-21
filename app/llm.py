"""LLM client wrapper supporting Groq (primary) and xAI Grok with tool calling & JSON output."""

from __future__ import annotations

import json
import re
from typing import Any, Callable, TypeVar

from pydantic import BaseModel

from app.config import settings

T = TypeVar("T", bound=BaseModel)


class LLMConfigurationError(RuntimeError):
    """Raised when no API key is configured for the selected LLM provider."""


def _strip_json_fences(text: str) -> str:
    cleaned = text.strip()
    match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if match:
        return match.group(1).strip()
    return cleaned


class LLMClient:
    """Thin provider-agnostic wrapper around Groq SDK (or OpenAI-compatible xAI Grok)."""

    def __init__(
        self,
        *,
        provider: str | None = None,
        model: str | None = None,
    ) -> None:
        self.provider = (provider or settings.llm_provider).lower()
        if self.provider == "xai":
            self.model = model or settings.xai_model
        else:
            self.provider = "groq"
            self.model = model or settings.groq_model
        self._client = None

    def _get_client(self):
        if self._client is not None:
            return self._client

        if self.provider == "xai":
            if not settings.xai_api_key:
                raise LLMConfigurationError(
                    "XAI_API_KEY is not set. Add it to .env (https://console.x.ai) or switch LLM_PROVIDER=groq."
                )
            from openai import OpenAI

            self._client = OpenAI(api_key=settings.xai_api_key, base_url=settings.xai_base_url)
            return self._client

        if not settings.groq_api_key:
            raise LLMConfigurationError(
                "GROQ_API_KEY is not set. Get a key at https://console.groq.com/keys and add it to .env."
            )
        from groq import Groq

        self._client = Groq(api_key=settings.groq_api_key)
        return self._client

    def run_with_tools(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tools: list[dict[str, Any]],
        tool_executor: Callable[[str, dict[str, Any]], str],
        max_tool_rounds: int = 5,
        temperature: float = 0.2,
    ) -> tuple[str, list[dict[str, Any]]]:
        """Run a multi-turn chat completion loop executing requested tool calls."""
        client = self._get_client()
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        trace: list[dict[str, Any]] = []

        for _ in range(max_tool_rounds):
            kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": messages,
                "temperature": temperature,
            }
            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = "auto"

            response = client.chat.completions.create(**kwargs)
            msg = response.choices[0].message

            if not getattr(msg, "tool_calls", None):
                return (msg.content or "").strip(), trace

            messages.append(
                {
                    "role": "assistant",
                    "content": msg.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in msg.tool_calls
                    ],
                }
            )

            for tc in msg.tool_calls:
                name = tc.function.name
                raw_args = tc.function.arguments or "{}"
                try:
                    parsed_args = json.loads(raw_args)
                except json.JSONDecodeError:
                    parsed_args = {}

                result_text = tool_executor(name, parsed_args)
                trace.append(
                    {
                        "tool": name,
                        "args": parsed_args,
                        "result_preview": result_text[:400],
                    }
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": result_text,
                    }
                )

        # Final synthesis turn without tools if max rounds were exhausted
        final_resp = client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
        )
        return (final_resp.choices[0].message.content or "").strip(), trace

    def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_model: type[T],
        temperature: float = 0.15,
    ) -> T:
        """Request strict JSON matching a Pydantic model, with one repair retry on failure."""
        client = self._get_client()
        schema_json = json.dumps(schema_model.model_json_schema(), indent=2)
        enriched_system = (
            f"{system_prompt}\n\n"
            "Return ONLY a valid JSON object matching this JSON Schema (no markdown fences, no commentary):\n"
            f"{schema_json}"
        )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": enriched_system},
            {"role": "user", "content": user_prompt},
        ]

        last_error = ""
        for attempt in range(2):
            response = client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=temperature,
                response_format={"type": "json_object"},
            )
            raw_text = (response.choices[0].message.content or "").strip()
            cleaned = _strip_json_fences(raw_text)
            try:
                data = json.loads(cleaned)
                return schema_model.model_validate(data)
            except Exception as exc:
                last_error = str(exc)
                if attempt == 0:
                    messages.append({"role": "assistant", "content": raw_text})
                    messages.append(
                        {
                            "role": "user",
                            "content": f"Your JSON failed validation ({last_error}). Return corrected valid JSON only.",
                        }
                    )

        raise ValueError(f"LLM failed to produce valid {schema_model.__name__}: {last_error}")
