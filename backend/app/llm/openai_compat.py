from __future__ import annotations

import json
from typing import AsyncIterator, Dict, List

import httpx

from .base import BaseAdapter

_client: httpx.AsyncClient | None = None


def _http_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20)
        )
    return _client


async def close_http_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def _parse_json_content(content: str) -> dict:
    """容错解析：剥离 ```json 围栏。"""
    text = (content or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    return json.loads(text)


class OpenAICompatAdapter(BaseAdapter):
    """OpenAI 兼容协议适配器：zeus 中继 / DeepSeek / 豆包 Ark 均适用。"""

    name = "openai_compat"

    def _url(self) -> str:
        return self.cfg.base_url.rstrip("/") + "/chat/completions"

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.cfg.api_key}", "Content-Type": "application/json"}

    def _payload(
        self, messages: List[Dict[str, str]], temperature: float, stream: bool = False,
        response_format: dict | None = None,
    ) -> dict:
        payload = {
            "model": self.cfg.model,
            "messages": messages,
            "temperature": temperature,
            "stream": stream,
        }
        if response_format is not None:
            payload["response_format"] = response_format
        return payload

    async def chat_json(self, messages: List[Dict[str, str]], *, temperature: float = 0.7) -> dict:
        resp = await _http_client().post(
            self._url(), headers=self._headers(), json=self._payload(messages, temperature), timeout=90
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return _parse_json_content(content)

    async def chat_json_schema(self, messages: List[Dict[str, str]], schema: dict, *, temperature: float = 0.4) -> dict:
        response_format = {
            "type": "json_schema",
            "json_schema": {"name": "code_patch", "strict": True, "schema": schema},
        }
        resp = await _http_client().post(
            self._url(), headers=self._headers(),
            json=self._payload(messages, temperature, response_format=response_format), timeout=120,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return _parse_json_content(content)

    async def chat_text(self, messages: List[Dict[str, str]], *, temperature: float = 0.8) -> str:
        resp = await _http_client().post(
            self._url(), headers=self._headers(), json=self._payload(messages, temperature), timeout=90
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"] or ""

    async def chat_stream(self, messages: List[Dict[str, str]], *, temperature: float = 0.8) -> AsyncIterator[str]:
        async with _http_client().stream(
            "POST", self._url(), headers=self._headers(),
            json=self._payload(messages, temperature, stream=True), timeout=180,
        ) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                delta = chunk.get("choices", [{}])[0].get("delta", {}).get("content")
                if delta:
                    yield delta


class DeepSeekAdapter(OpenAICompatAdapter):
    name = "deepseek"


class DoubaoAdapter(OpenAICompatAdapter):
    """豆包 Ark（OpenAI 兼容端点）。"""

    name = "doubao"
