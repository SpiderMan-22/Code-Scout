import os
from dotenv import load_dotenv

BASE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE, ".env"))


def _clean(value):
    return (value or "").strip().strip('"').strip("'")


OPENROUTER_API_KEY = _clean(os.getenv("OPENROUTER_API_KEY"))
# Any model name from openrouter.ai/models. Change it in .env with OPENROUTER_MODEL=...
OPENROUTER_MODEL = _clean(os.getenv("OPENROUTER_MODEL")) or "google/gemini-2.5-flash"
GITHUB_TOKEN = _clean(os.getenv("GITHUB_TOKEN"))
RENDER_API_KEY = _clean(os.getenv("RENDER_API_KEY"))
RENDER_WORKSPACE_ID = _clean(os.getenv("RENDER_WORKSPACE_ID"))

PERMISSIVE_LICENSES = {
    "mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause",
    "isc", "unlicense", "0bsd", "cc0-1.0",
}

MAX_AGE_DAYS = 730

# Beta combine mode: how many times the AI may try to fix errors before giving up.
MAX_FIX_ROUNDS = 3
