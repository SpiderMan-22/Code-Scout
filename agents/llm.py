import requests
from config import OPENROUTER_API_KEY, OPENROUTER_MODEL

URL = "https://openrouter.ai/api/v1/chat/completions"


def ask(prompt, json_mode=False, system=None):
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
        body = {"model": OPENROUTER_MODEL, "messages": messages}
        if use_json:
            body["response_format"] = {"type": "json_object"}
        try:
            r = requests.post(URL, headers=headers, json=body, timeout=180)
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