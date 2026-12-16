"""Local LLM adapter for any OpenAI-compatible chat endpoint (Ollama default)."""

from __future__ import annotations

import httpx

from rosalind_rag.application.ports import LLMResult, LLMStatus, LLMUnavailable

__all__ = ["OllamaChatLLM"]


class OllamaChatLLM:
    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "ollama",
        timeout: float = 120.0,
        max_tokens: int = 1024,
        temperature: float = 0.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not base_url:
            raise ValueError("llm base url must not be empty")
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._client = client or httpx.Client(timeout=timeout)

    def generate(self, *, system: str, user: str) -> LLMResult:
        try:
            response = self._client.post(
                f"{self._base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": self._model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "temperature": self._temperature,
                    "max_tokens": self._max_tokens,
                },
            )
        except httpx.HTTPError as exc:
            raise LLMUnavailable("model endpoint is unreachable") from exc

        if response.status_code >= 400:
            raise LLMUnavailable(f"model endpoint returned HTTP {response.status_code}")

        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMUnavailable("model endpoint returned an invalid response") from exc
        if not isinstance(content, str):
            raise LLMUnavailable("model endpoint returned no text")

        usage = payload.get("usage") if isinstance(payload, dict) else None
        usage = usage if isinstance(usage, dict) else {}
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        model = payload.get("model", self._model)
        return LLMResult(
            text=content,
            model=model if isinstance(model, str) else self._model,
            prompt_tokens=prompt_tokens if isinstance(prompt_tokens, int) else None,
            completion_tokens=(
                completion_tokens if isinstance(completion_tokens, int) else None
            ),
        )

    def status(self) -> LLMStatus:
        try:
            response = self._client.get(
                f"{self._base_url}/models",
                headers={"Authorization": f"Bearer {self._api_key}"},
                timeout=5.0,
            )
        except httpx.HTTPError:
            return LLMStatus(
                connected=False,
                model=self._model,
                error_code="unreachable",
            )
        if response.status_code >= 400:
            return LLMStatus(
                connected=False,
                model=self._model,
                error_code="http_error",
            )
        try:
            payload = response.json()
            models = payload.get("data")
            ids = [
                str(item["id"])
                for item in models
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            ]
        except ValueError, AttributeError, TypeError:
            return LLMStatus(
                connected=True,
                model=self._model,
                model_available=False,
                error_code="invalid_response",
            )
        available = any(_model_matches(item, self._model) for item in ids)
        return LLMStatus(
            connected=True,
            model=self._model,
            model_available=available,
            error_code=None if available else "model_missing",
        )

    def close(self) -> None:
        self._client.close()


def _model_matches(available: str, configured: str) -> bool:
    if available == configured:
        return True
    return available.startswith(f"{configured}:") or configured.startswith(
        f"{available}:"
    )
