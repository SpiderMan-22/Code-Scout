import json
import time

import requests
from config import OPENROUTER_API_KEY, OPENROUTER_MODEL

URL = "https://openrouter.ai/api/v1/chat/completions"


def ask(prompt, json_mode=False, system=None, max_tokens=None, timeout=(8, 40)):
    # Sends one prompt to OpenRouter and returns the reply text.
    if not OPENROUTER_API_KEY:
        raise RuntimeError("No OpenRouter key found in .env (OPENROUTER_API_KEY)")
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    headers = {"Authorization": f"Bearer {OPENROUTER_API_KEY}", "Content-Type": "application/json"}

    attempts = [True, False] if json_mode else [False]
    last_error = ""
    for use_json in attempts:
        body = {
            "model": OPENROUTER_MODEL,
            "messages": messages,
            "provider": {"sort": "latency"},
        }
        if max_tokens:
            body["max_tokens"] = max_tokens
        if use_json:
            body["response_format"] = {"type": "json_object"}
        try:
            r = requests.post(URL, headers=headers, json=body, timeout=timeout)
        except requests.RequestException as error:
            raise RuntimeError(f"Could not reach OpenRouter: {error}")
        if r.status_code == 200:
            try:
                return r.json()["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError, ValueError):
                raise RuntimeError(f"Unexpected OpenRouter reply: {r.text[:200]}")
        last_error = f"OpenRouter error {r.status_code}: {r.text[:200]}"
        if r.status_code != 400:  # only retry without JSON mode if the model rejected it
            break
    raise RuntimeError(last_error)


def stream(prompt, system=None):
    """Stream text tokens from OpenRouter's chat-completions endpoint."""
    if not OPENROUTER_API_KEY:
        raise RuntimeError("No OpenRouter key found in .env (OPENROUTER_API_KEY)")
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    headers = {"Authorization": f"Bearer {OPENROUTER_API_KEY}", "Content-Type": "application/json"}
    body = {
        "model": OPENROUTER_MODEL,
        "messages": messages,
        "stream": True,
        "max_tokens": 160,
        "provider": {"sort": "latency"},
    }

    try:
        response_context = requests.post(URL, headers=headers, json=body, stream=True, timeout=(10, 20))
    except requests.RequestException as error:
        raise RuntimeError(f"Could not reach OpenRouter: {error}") from error

    with response_context as response:
        if response.status_code != 200:
            raise RuntimeError(f"OpenRouter error {response.status_code}: {response.text[:200]}")
        # Avoid requests' default 512-byte buffering so short explanations
        # appear in the browser as soon as the model sends each event.
        started_at = time.monotonic()
        for line in response.iter_lines(decode_unicode=True, chunk_size=1):
            if time.monotonic() - started_at > 30:
                raise TimeoutError("The explanation took too long to start or finish.")
            if not line:
                continue
            if isinstance(line, bytes):
                line = line.decode("utf-8", errors="replace")
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                event = json.loads(payload)
            except ValueError:
                continue
            choices = event.get("choices") or []
            if not choices:
                continue
            content = (choices[0].get("delta") or {}).get("content")
            if isinstance(content, str) and content:
                yield content
