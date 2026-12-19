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
Requests for a visual page or interface (for example, a login page, landing page,
or frontend) are HTML/CSS requests unless the user clearly asks for Python backend code.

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
    ("python", re.compile(r"\b(?:flask|django|fastapi|starlette|bottle|tornado)\b", re.I)),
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
    ("html/css", re.compile(
        r"\b(?:html|css|login\s+page|sign[ -]?in\s+page|sign[ -]?up\s+page|"
        r"registration\s+page|landing\s+page|front[ -]?end|user\s+interface|web\s+form)\b",
        re.I,
    )),
)

_KEYWORD_FILLER = {
    "a", "an", "and", "are", "do", "does", "for", "from", "in", "into",
    "is", "of", "on", "please", "the", "to", "using", "with",
}
_STT_REQUEST = re.compile(
    r"\b(?:speech[\s-]+(?:to|into)[\s-]+text|audio[\s-]+to[\s-]+text|voice[\s-]+to[\s-]+text|"
    r"speech\s+recognition|transcri\w*|stt|asr)\b",
    re.I,
)
_TTS_REQUEST = re.compile(
    r"\b(?:text[\s-]+to[\s-]+(?:speech|audio)|speech\s+synthes\w*|"
    r"synthes\w*\s+speech|voice\s+generation|tts)\b",
    re.I,
)


def _clean_keyword_phrase(phrase):
    words = re.findall(r"[a-z0-9]+", str(phrase).lower())
    words = [word for word in words if word not in _KEYWORD_FILLER]
    return " ".join(words[:4])


def _search_keywords(request, task, model_keywords):
    """Clean the model's search phrases and add stable phrases for common tasks."""
    combined = f"{request} {task}".lower()
    wants_stt = bool(_STT_REQUEST.search(combined))
    wants_tts = bool(_TTS_REQUEST.search(combined))
    if wants_stt and not wants_tts:
        return ["speech recognition", "audio transcription", "speech to text"]
    if wants_tts and not wants_stt:
        return ["text to speech", "speech synthesis", "audio generation"]

    if re.search(r"\bcalculat(?:or|ion)\b", combined):
        return ["python calculator", "arithmetic operations", "add two numbers"]

    has_numbers = bool(re.search(r"\b(?:numbers?|integers?|numeric values?)\b", combined))
    wants_sort = bool(re.search(r"\b(?:sort|sorting|sorted|order|ordered|ascending|descending)\b", combined))
    wants_sum = bool(re.search(r"\b(?:add|adding|sum|summing|total|addition)\b", combined))
    if has_numbers and wants_sort and wants_sum:
        return ["sort numbers python", "sum list python", "add sorted numbers"]
    if has_numbers and wants_sort:
        return ["sort numbers python", "sort list python", "ascending numbers python"]
    if has_numbers and wants_sum:
        return ["sum numbers python", "sum list python", "add two numbers python"]

    if isinstance(model_keywords, str):
        model_keywords = [model_keywords]
    cleaned = []
    for keyword in model_keywords or []:
        phrase = _clean_keyword_phrase(keyword)
        if len(phrase.split()) >= 2 and phrase not in cleaned:
            cleaned.append(phrase)
    if len(cleaned) >= 3:
        return cleaned[:3]

    core = _clean_keyword_phrase(task) or _clean_keyword_phrase(request)
    words = core.split()
    variants = [
        core,
        " ".join(words[:3] + ["python"]),
        " ".join(words[-2:] + ["python"]),
        " ".join(words[:1] + ["python", "function"]),
        " ".join(["python"] + words[:3]),
    ]
    for variant in variants:
        phrase = _clean_keyword_phrase(variant)
        if phrase and phrase not in cleaned:
            cleaned.append(phrase)
        if len(cleaned) == 3:
            break
    return cleaned or [_clean_keyword_phrase(request)]


def _explicit_language(request):
    """Return a clear language or framework clue before asking the language model."""
    # A direct request for Python code wins over incidental mentions of another
    # language (for example, a Python script that parses JavaScript).
    if _PYTHON_INTENT.search(request):
        return None
    for language, pattern in _LANGUAGE_CUES:
        if language == "python" and pattern.search(request):
            return "python"
    for language, pattern in _LANGUAGE_CUES:
        if language != "python" and pattern.search(request):
            return language
    return None


def _fallback(request):
    return {"language": _explicit_language(request) or "python", "task": request,
            "keywords": _search_keywords(request, request, [])}


def run(request):
    explicit_language = _explicit_language(request)
    if explicit_language and explicit_language != "python":
        return {"language": explicit_language, "task": request, "keywords": []}

    # These common intents have stable search vocabulary. Avoid spending an
    # extra model round trip just to recreate it.
    if (_STT_REQUEST.search(request) or _TTS_REQUEST.search(request)
            or re.search(r"\bcalculat(?:or|ion)\b", request, re.I)
            or (re.search(r"\b(?:numbers?|integers?|numeric values?)\b", request, re.I)
                and re.search(r"\b(?:sort|sorting|sorted|order|ordered|ascending|descending)\b", request, re.I))):
        return {
            "language": explicit_language or "python",
            "task": request,
            "keywords": _search_keywords(request, request, []),
        }

    try:
        data = json.loads(llm.ask(
            PROMPT + request, json_mode=True, max_tokens=160, timeout=(4, 16)
        ))
        task = str(data.get("task", request)).strip() or request
        keywords = _search_keywords(request, task, data.get("keywords"))
        return {
            "language": explicit_language or str(data.get("language", "python")).lower(),
            "task": task,
            "keywords": keywords,
        }
    except Exception as error:
        print(f"  (AI unavailable, using basic search: {error})")
        return _fallback(request)
