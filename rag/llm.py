"""LLM gateway: one interface over OpenAI, DeepSeek, Anthropic and Ollama (cloud or local).

Set in .env:
  BLOFIN_LLM_PROVIDER = openai | deepseek | anthropic | ollama | extractive
  BLOFIN_LLM_MODEL    = e.g. gpt-5-mini | deepseek-chat | claude-opus-5-5 | gpt-oss:120b
  OPENAI_API_KEY / DEEPSEEK_API_KEY / ANTHROPIC_API_KEY / OLLAMA_API_KEY (+ OLLAMA_HOST)

`extractive` makes no model call: it returns the permitted sources verbatim. It is used for
offline tests and as the automatic fallback when the configured provider fails.
"""
from __future__ import annotations

import os
from collections.abc import Iterator

DEFAULT_MODELS = {"openai": "gpt-5-mini", "deepseek": "deepseek-chat", "anthropic": "claude-opus-5-5",
                  "ollama": "gpt-oss:120b"}
TIMEOUT_S = 60


class ExtractiveLLM:
    name = "extractive"

    def stream(self, system: str, prompt: str) -> Iterator[str]:
        sources = prompt.split("<sources>")[1].split("</sources>")[0].strip() if "<sources>" in prompt else ""
        yield "Here is what the documents you have access to say:\n\n" + sources if sources else \
            "I don't have information on that in the documents available to you."


class OpenAICompatibleLLM:
    """OpenAI and DeepSeek (DeepSeek exposes an OpenAI-compatible API)."""

    def __init__(self, provider: str, model: str):
        from openai import OpenAI

        self.name = provider
        key = os.getenv("DEEPSEEK_API_KEY" if provider == "deepseek" else "OPENAI_API_KEY", "")
        if not key:
            raise RuntimeError(f"Set {'DEEPSEEK_API_KEY' if provider == 'deepseek' else 'OPENAI_API_KEY'} in .env")
        base = "https://api.deepseek.com" if provider == "deepseek" else None
        self.client = OpenAI(api_key=key, base_url=base, timeout=TIMEOUT_S, max_retries=2)
        self.model = model

    def stream(self, system: str, prompt: str) -> Iterator[str]:
        resp = self.client.chat.completions.create(
            model=self.model, stream=True,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}])
        for ch in resp:
            if ch.choices and (t := ch.choices[0].delta.content):
                yield t


class AnthropicLLM:
    name = "anthropic"

    def __init__(self, model: str):
        import anthropic

        self.client = anthropic.Anthropic(timeout=TIMEOUT_S, max_retries=2)  # ANTHROPIC_API_KEY or `ant auth login`
        self.model = model

    def stream(self, system: str, prompt: str) -> Iterator[str]:
        with self.client.messages.stream(model=self.model, max_tokens=16000, system=system,
                                         messages=[{"role": "user", "content": prompt}]) as s:
            yield from s.text_stream


class OllamaLLM:
    name = "ollama"

    def __init__(self, model: str):
        from ollama import Client

        host = os.getenv("OLLAMA_HOST", "https://ollama.com")
        key = os.getenv("OLLAMA_API_KEY", "")
        if "ollama.com" in host and not key:
            raise RuntimeError("Set OLLAMA_API_KEY in .env (or OLLAMA_HOST=http://localhost:11434 for local models)")
        self.client = Client(host=host, headers={"Authorization": f"Bearer {key}"} if key else None, timeout=TIMEOUT_S)
        self.model = model

    def stream(self, system: str, prompt: str) -> Iterator[str]:
        for ch in self.client.chat(model=self.model, stream=True,
                                   messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}]):
            if t := ch["message"]["content"]:
                yield t


def make_llm(provider: str | None = None, model: str | None = None):
    provider = (provider or os.getenv("BLOFIN_LLM_PROVIDER", "extractive")).lower()
    model = model or os.getenv("BLOFIN_LLM_MODEL") or DEFAULT_MODELS.get(provider, "")
    if provider in ("openai", "deepseek"):
        return OpenAICompatibleLLM(provider, model)
    if provider == "anthropic":
        return AnthropicLLM(model)
    if provider == "ollama":
        return OllamaLLM(model)
    if provider == "extractive":
        return ExtractiveLLM()
    raise ValueError(f"Unknown provider {provider}")
