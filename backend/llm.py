"""Provider configuration and Gemini structured-output transport."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from time import sleep
from uuid import uuid4

import requests
from dotenv import load_dotenv

OPENAI_MODEL = "gpt-5.4-mini-2026-03-17"
GEMINI_MODEL = "gemini-3.5-flash-lite"
OPENCODE_MODEL = "deepseek-v4.1-flash"
OPENCODE_SESSION = "ses_" + uuid4().hex


@dataclass(frozen=True)
class ModelConfig:
    provider: str
    model: str
    key: str = field(repr=False)
    plan: str = "console"


def model_config(provider: str | None = None) -> ModelConfig:
    load_dotenv()
    provider = (provider or os.environ.get("LLM_PROVIDER", "openai")).strip().lower()
    if provider == "opencode":
        requested = os.environ.get("OPENCODE_MODEL", OPENCODE_MODEL)
        if requested != OPENCODE_MODEL:
            raise ValueError("OpenCode is restricted to DeepSeek V4.1 Flash.")
        plan = os.environ.get("OPENCODE_PLAN", "go")
        if plan not in ("go", "console"):
            raise ValueError("Invalid OpenCode plan.")
        return ModelConfig(
            provider, requested, os.environ.get("OPENCODE_API_KEY", ""), plan
        )
    if provider == "gemini":
        return ModelConfig(
            provider,
            os.environ.get("GEMINI_MODEL", GEMINI_MODEL),
            os.environ.get("GEMINI_API_KEY", ""),
        )
    if provider == "openai":
        return ModelConfig(
            provider,
            os.environ.get("OPENAI_MODEL", OPENAI_MODEL),
            os.environ.get("OPENAI_API_KEY", ""),
        )
    raise ValueError("Unsupported LLM_PROVIDER.")


def provider_configs() -> list[ModelConfig]:
    primary = model_config()
    if primary.provider == "opencode":
        return [primary, model_config("gemini")]
    return [primary]


def safe_failure(exc: Exception) -> str:
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return f"HTTP {exc.response.status_code}"
    return type(exc).__name__


def opencode_json(
    config: ModelConfig,
    instructions: str,
    input_text: str,
    schema: dict,
    max_tokens: int,
    timeout: tuple[int, int],
) -> tuple[dict, dict]:
    if (
        config.provider != "opencode"
        or config.model != OPENCODE_MODEL
        or not config.key
    ):
        raise ValueError(
            "OpenCode is restricted to the configured DeepSeek V4.1 Flash model."
        )
    endpoints = {
        "go": "https://opencode.ai/inference/go/openai/v1/chat/completions",
        "console": "https://opencode.ai/inference/openai/v1/chat/completions",
    }
    if config.plan not in endpoints:
        raise ValueError("Invalid OpenCode plan.")
    headers = {"Authorization": f"Bearer {config.key}"}
    if config.plan == "go":
        headers["x-opencode-session"] = OPENCODE_SESSION
    response = requests.post(
        endpoints[config.plan],
        headers=headers,
        json={
            "model": OPENCODE_MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": instructions
                    + "\nReturn a JSON object matching this schema: "
                    + json.dumps(schema),
                },
                {"role": "user", "content": input_text},
            ],
            "response_format": {"type": "json_object"},
            "reasoning_effort": "none",
            "max_tokens": max_tokens,
            "stream": False,
        },
        timeout=timeout,
        allow_redirects=False,
    )
    response.raise_for_status()
    envelope = response.json()
    returned_model = envelope.get("model")
    if returned_model not in (OPENCODE_MODEL, "deepseek/deepseek-v4.1-flash-1214"):
        raise ValueError("OpenCode did not identify the approved DeepSeek model.")
    choices = envelope.get("choices", [])
    if len(choices) != 1 or choices[0].get("finish_reason") != "stop":
        raise ValueError("OpenCode output incomplete or blocked.")
    value = json.loads(choices[0]["message"]["content"])
    if not isinstance(value, dict):
        raise ValueError("OpenCode response is not a JSON object.")
    usage = envelope.get("usage", {})
    return value, {
        "provider": config.provider,
        "plan": config.plan,
        "model": config.model,
        "model_version": returned_model,
        "usage": {
            name: usage[name]
            for name in ("prompt_tokens", "completion_tokens", "total_tokens")
            if isinstance(usage.get(name), int)
        },
    }


def gemini_json(
    config: ModelConfig,
    instructions: str,
    input_text: str,
    schema: dict,
    max_tokens: int,
    timeout: tuple[int, int],
) -> tuple[dict, dict]:
    if config.provider != "gemini" or not config.key:
        raise ValueError("Gemini credentials are unavailable.")
    if not re.fullmatch(r"gemini-[a-zA-Z0-9.\-]+", config.model):
        raise ValueError("Invalid Gemini model ID.")
    payload = {
        "systemInstruction": {"parts": [{"text": instructions}]},
        "contents": [{"role": "user", "parts": [{"text": input_text}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": schema,
            "maxOutputTokens": max_tokens,
        },
    }
    for attempt in range(3):
        response = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{config.model}:generateContent",
            headers={"x-goog-api-key": config.key},
            json=payload,
            timeout=timeout,
            allow_redirects=False,
        )
        if response.status_code not in (500, 502, 503, 504) or attempt == 2:
            break
        sleep(2 ** (attempt + 1))
    response.raise_for_status()
    envelope = response.json()
    candidates = envelope.get("candidates", [])
    if len(candidates) != 1 or candidates[0].get("finishReason") != "STOP":
        raise ValueError("Gemini output incomplete or blocked.")
    text = "".join(
        part["text"]
        for part in candidates[0]["content"]["parts"]
        if "text" in part and not part.get("thought", False)
    )
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("Gemini response is not a JSON object.")
    usage = envelope.get("usageMetadata", {})
    meta = {
        "provider": config.provider,
        "model": config.model,
        "model_version": envelope.get("modelVersion"),
        "usage": {
            name: usage[name]
            for name in (
                "promptTokenCount",
                "candidatesTokenCount",
                "thoughtsTokenCount",
                "totalTokenCount",
            )
            if isinstance(usage.get(name), int)
        },
    }
    return value, meta
