import json
import re
from agents import llm

PROMPT = """You are the Query Agent of CodeScout, a tool that finds code on GitHub.
Read the developer's request and return ONLY a JSON object with exactly these keys:
- "language": the requested programming language (use "python" only when the request does not name another language or framework)
- "task": a one-sentence summary of what the code must do
- "keywords": a list of 3 short GitHub search phrases (2-4 words each)

Frameworks imply their usual language: Next.js, React, Node.js, Vue, Angular, Svelte,
and Tailwind CSS are JavaScript/TypeScript web requests. Do not label them Python.

Developer's request: """


# These checks run before the language model so a clear framework request cannot
# accidentally fall through to the product's Python default.
_PYTHON_INTENT = re.compile(
    r"\b(?:python\s+(?:script|code|function|program|class|module|implementation)|"
    r"(?:script|code|function|program|class|module|implementation)\s+in\s+python|"
    r"written\s+in\s+python|using\s+python|python-based)\b",
    re.IGNORECASE,
)

_LANGUAGE_CUES = (
    ("javascript", re.compile(r"\b(?:next\s*\.\s*js|nextjs|react(?:\.js)?|node(?:\.js)?|vue(?:\.js)?|angular|svelte|nuxt(?:\.js)?|nestjs|express(?:\.js)?|astro|remix|solid(?:\.js)?|gatsby|deno|bun|tailwind\s+css|javascript|jsx|tsx)\b", re.I)),
    ("typescript", re.compile(r"\btypescript\b", re.I)),
    ("java", re.compile(r"\bjava\b", re.I)),
    ("c++", re.compile(r"\b(?:c\+\+|cpp)\b", re.I)),
    ("c#", re.compile(r"(?:\bc\s*#|\bcsharp\b)", re.I)),
    ("go", re.compile(r"\b(?:golang|in\s+go\b|go\s+(?:language|program|code))", re.I)),
    ("rust", re.compile(r"\brust\b", re.I)),
    ("ruby", re.compile(r"\bruby\b", re.I)),
    ("php", re.compile(r"\bphp\b", re.I)),
    ("swift", re.compile(r"\bswift\b", re.I)),
    ("kotlin", re.compile(r"\bkotlin\b", re.I)),
    ("sql", re.compile(r"\bsql\b", re.I)),
    ("html/css", re.compile(r"\b(?:html|css)\b", re.I)),
)


def _explicit_language(request):
    """Return a clearly requested non-Python language, if present."""
    # A direct request for Python code wins over incidental mentions of another
    # language (for example, a Python script that parses JavaScript).
    if _PYTHON_INTENT.search(request):
        return None
    for language, pattern in _LANGUAGE_CUES:
        if pattern.search(request):
            return language
    return None


def _fallback(request):
    words = re.findall(r"[A-Za-z0-9]+", request)
    return {"language": _explicit_language(request) or "python", "task": request,
            "keywords": [request, " ".join(words[:4])]}


def run(request):
    explicit_language = _explicit_language(request)
    if explicit_language:
        return {"language": explicit_language, "task": request, "keywords": []}

    try:
        data = json.loads(llm.ask(PROMPT + request, json_mode=True, max_tokens=160))
        keywords = [str(k) for k in (data.get("keywords") or []) if str(k).strip()]
        return {
            "language": str(data.get("language", "python")).lower(),
            "task": str(data.get("task", request)),
            "keywords": keywords or [request],
        }
    except Exception as error:
        print(f"  (AI unavailable, using basic search: {error})")
        return _fallback(request)
