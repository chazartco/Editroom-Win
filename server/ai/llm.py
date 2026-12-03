"""The language model Magic talks to:
  ollama     Ollama's own API (on this PC, a DGX Spark…)
  openai     any OpenAI-compatible server: ChatGPT, Grok (xAI), MiniMax, or local ones (LM Studio, vLLM, llama.cpp, Jan…)
  anthropic  Claude, through Anthropic's SDK
Pick one in Settings (or point at the Spark on your network)."""
from __future__ import annotations

import base64
import json
import re

import httpx

from ..config import settings


class LLMError(Exception):
    pass


def _cfg() -> dict:
    from . import setup

    return setup.effective()


def _headers() -> dict:
    key = _cfg().get("api_key")
    return {"Authorization": f"Bearer {key}"} if key else {}


def _claude(c: dict, timeout: float = 60):
    import anthropic

    if not c.get("api_key"):
        raise LLMError("Claude needs an Anthropic API key: paste it in Settings.")
    base = (c.get("url") or "").rstrip("/")
    kw = {"base_url": base} if base and "api.anthropic.com" not in base else {}
    return anthropic.Anthropic(api_key=c["api_key"], timeout=timeout, max_retries=2, **kw)


def models(c: dict | None = None) -> list[str]:
    """The models the configured server offers (empty if it doesn't say)."""
    c = c or _cfg()
    url = c["url"].rstrip("/")
    if c["provider"] == "ollama":
        return [m["name"] for m in httpx.get(f"{url}/api/tags", timeout=4).json().get("models", [])]
    if c["provider"] == "anthropic":
        return [m.id for m in _claude(c, 10).models.list(limit=100)]
    r = httpx.get(f"{url}/v1/models", headers=_headers(), timeout=6)
    r.raise_for_status()
    return [m["id"] for m in r.json().get("data", [])]


def status() -> dict:
    c = _cfg()
    url = c["url"].rstrip("/")
    try:
        found = models(c)
        from .setup import has as installed

        def has(m: str) -> bool:
            if not m:
                return False
            return installed(found, m) is not None if c["provider"] == "ollama" else (not found or m in found)

        return {"ok": True, "url": url, "provider": c["provider"], "service": c.get("service"), "models": found, "model": c["model"],
                "model_found": has(c["model"]), "auto": settings["llm"].get("url") in (None, "", "auto"),
                "vision_model": c.get("vision_model"), "vision_found": has(c.get("vision_model") or "")}
    except Exception as e:
        return {"ok": False, "url": url, "provider": c["provider"], "service": c.get("service"), "error": str(e)[:200]}


def _strip_think(s: str) -> str:
    # Reasoning models (qwen3, deepseek-r1, MiniMax) may put their thinking first.
    return re.sub(r"<think>.*?</think>", "", s, flags=re.S).strip()


def _chat_claude(c: dict, system: str, user: str, schema: dict | None, images: list[bytes] | None, model: str, timeout: float) -> str:
    import anthropic

    content: list = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(b).decode()}}
                     for b in images or []]
    content.append({"type": "text", "text": user})
    out_cfg: dict = {"effort": "low"}  # reading a request into settings doesn't need deep thought
    if schema:
        out_cfg["format"] = {"type": "json_schema", "schema": schema}
    req = {"model": model, "max_tokens": 4096, "system": system, "messages": [{"role": "user", "content": content}],
           "output_config": out_cfg}
    client = _claude(c, timeout)
    try:
        try:
            # Server-side fallbacks: if a safety check declines, another model finishes the same request.
            r = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **req)
        except anthropic.BadRequestError:
            # A model without fallbacks or effort (an older Claude): the plain request.
            req.pop("output_config")
            if schema:
                req["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
            r = client.messages.create(**req)
    except anthropic.AuthenticationError:
        raise LLMError("Claude refused the API key (check it in Settings).")
    except anthropic.NotFoundError:
        raise LLMError(f"Claude has no model named {model} (pick one in Settings).")
    except anthropic.RateLimitError:
        raise LLMError("Claude is rate limiting this key; try again in a moment.")
    except anthropic.APIStatusError as e:
        raise LLMError(f"Claude didn't answer: {e.message}")
    except anthropic.APIConnectionError as e:
        raise LLMError(f"Couldn't reach Claude: {e}")
    if r.stop_reason == "refusal":
        raise LLMError("Claude declined that request.")
    return "".join(b.text for b in r.content if b.type == "text").strip()


def chat(system: str, user: str, schema: dict | None = None, images: list[bytes] | None = None,
         model: str | None = None, temperature: float = 0.1) -> str:
    c = _cfg()
    url = c["url"].rstrip("/")
    model = model or c["model"]
    timeout = float(c.get("timeout", 120))
    if c["provider"] == "anthropic":
        return _strip_think(_chat_claude(c, system, user, schema, images, model, timeout))
    try:
        if c["provider"] == "ollama":
            msg: dict = {"role": "user", "content": user}
            if images:
                msg["images"] = [base64.b64encode(b).decode() for b in images]
            body = {"model": model, "stream": False, "messages": [{"role": "system", "content": system}, msg],
                    "options": {"temperature": temperature}, "think": False}
            if schema:
                body["format"] = schema
            r = httpx.post(f"{url}/api/chat", json=body, timeout=timeout)
            if r.status_code == 400 and "think" in r.text:
                body.pop("think")  # older Ollama, or a model without thinking
                r = httpx.post(f"{url}/api/chat", json=body, timeout=timeout)
            r.raise_for_status()
            return _strip_think(r.json()["message"]["content"])
        content: list | str = user
        if images:
            content = [{"type": "text", "text": user}] + [
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b).decode()}} for b in images]
        body = {"model": model, "temperature": temperature,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "out", "schema": schema, "strict": True}}
        # OpenAI-compatible servers differ: some reject a temperature (newer OpenAI models) or a strict schema (some local
        # servers, MiniMax). Each refusal drops what it named and tries again; the instructions still ask for JSON only.
        for _ in range(4):
            r = httpx.post(f"{url}/v1/chat/completions", json=body, headers=_headers(), timeout=timeout)
            if r.status_code not in (400, 422):
                break
            text = r.text.lower()
            if "temperature" in text and "temperature" in body:
                body.pop("temperature")
            elif "response_format" in body and any(w in text for w in ("response_format", "json_schema", "schema", "strict")):
                body["response_format"] = {"type": "json_object"} if body["response_format"].get("type") == "json_schema" else None
                if body["response_format"] is None:
                    body.pop("response_format")
            else:
                break
        r.raise_for_status()
        return _strip_think(r.json()["choices"][0]["message"]["content"] or "")
    except httpx.HTTPStatusError as e:
        detail = e.response.text[:200]
        raise LLMError(f"The model server at {url} said {e.response.status_code}: {detail}") from e
    except httpx.HTTPError as e:
        raise LLMError(f"The model at {url} didn't answer: {e}") from e


def chat_json(system: str, user: str, schema: dict, **kw) -> dict:
    text = chat(system, user, schema=schema, **kw)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            return json.loads(m.group(0))
        raise LLMError(f"The model's answer wasn't the settings asked for: {text[:200]}")


def keywords(jpeg: bytes) -> list[str] | None:
    """Up to a dozen search keywords for a frame, from the vision model (as SceneTags.describe)."""
    vm = _cfg().get("vision_model")
    if not vm:
        return None
    try:
        reply = chat("You label video frames for search. Reply with one line: up to 12 short comma-separated keywords "
                     "for the place, vehicles, objects, activity and people's expressions. Plain words, no sentences.",
                     "Keywords for this frame:", images=[jpeg], model=vm, temperature=0.2)
    except LLMError:
        return None
    words = []
    for w in reply.lower().replace("\n", ",").split(","):
        w = w.strip().strip(".;:!?\"'*-")
        if w and len(w) <= 30 and len(w.split()) <= 3:
            words.append(w)
    return words[:12] or None
