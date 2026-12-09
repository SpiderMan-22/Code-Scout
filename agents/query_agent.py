import json
import re
from agents import llm

PROMPT = """You are the Query Agent of CodeScout, a tool that finds code on GitHub.
Read the developer's request and return ONLY a JSON object with exactly these keys:
- "language": the programming language (default "python" if not stated)
- "task": a one-sentence summary of what the code must do
- "keywords": a list of 3 short GitHub search phrases (2-4 words each)

Developer's request: """


def _fallback(request):
    words = re.findall(r"[A-Za-z0-9]+", request)
    return {"language": "python", "task": request,
            "keywords": [request, " ".join(words[:4])]}


def run(request):
    try:
        data = json.loads(llm.ask(PROMPT + request, json_mode=True))
        keywords = [str(k) for k in (data.get("keywords") or []) if str(k).strip()]
        return {
            "language": str(data.get("language", "python")).lower(),
            "task": str(data.get("task", request)),
            "keywords": keywords or [request],
        }
    except Exception as error:
        print(f"  (Gemini unavailable, using basic search: {error})")
        return _fallback(request)
