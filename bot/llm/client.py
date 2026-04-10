"""LLM API client — communicates with OpenAI-compatible API."""

import json
import logging
import re
from typing import Any

import httpx

from bot.config import config

logger = logging.getLogger(__name__)


class LLMClient:
    """Client for OpenAI-compatible LLM API."""

    def __init__(self) -> None:
        self.api_key = config.llm_api_key
        self.base_url = config.llm_base_url.rstrip("/")
        self.model = config.llm_model
        self._http = httpx.AsyncClient(timeout=120.0)

    async def close(self) -> None:
        await self._http.aclose()

    async def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
    ) -> str:
        """Send a chat completion request and return the assistant's reply."""
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
        }

        response = await self._http.post(url, json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()

        return data["choices"][0]["message"]["content"]

    async def solve_math(self, user_message: str) -> dict[str, Any]:
        """Parse a math problem and return structured solution JSON."""
        from bot.llm.prompts import SYSTEM_PROMPT, PARSE_PROMPT

        user_prompt = PARSE_PROMPT.format(user_message=user_message)
        raw = await self.chat(SYSTEM_PROMPT, user_prompt)

        return _parse_json_response(raw)

    async def retry_with_error(
        self,
        user_message: str,
        code: str,
        error: str,
    ) -> dict[str, Any]:
        """Ask LLM to fix code that produced an error."""
        from bot.llm.prompts import SYSTEM_PROMPT, ERROR_RETRY_PROMPT

        user_prompt = ERROR_RETRY_PROMPT.format(
            user_message=user_message,
            code=code,
            error=error,
        )
        raw = await self.chat(SYSTEM_PROMPT, user_prompt)

        return _parse_json_response(raw)


def _parse_json_response(raw: str) -> dict[str, Any]:
    """Extract JSON from the LLM response, handling possible markdown fences."""
    text = raw.strip()

    # Remove ```json ... ``` wrapper if present
    fence_match = re.search(r"```(?:json)?\s*\n?(.*?)```", text, re.DOTALL)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Try to find any JSON object in the text
        brace_match = re.search(r"\{.*\}", text, re.DOTALL)
        if brace_match:
            return json.loads(brace_match.group(0))
        logger.error("Failed to parse LLM response as JSON: %s", text[:500])
        raise ValueError(
            "LLM вернул невалидный JSON. Попробуйте переформулировать задачу."
        )
