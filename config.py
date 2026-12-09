import os
from dotenv import load_dotenv

BASE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE, ".env"))


def _clean(value):
    return (value or "").strip().strip('"').strip("'")


GEMINI_API_KEY = _clean(os.getenv("GEMINI_API_KEY"))
GITHUB_TOKEN = _clean(os.getenv("GITHUB_TOKEN"))
GEMINI_MODEL = "gemini-2.5-flash"

PERMISSIVE_LICENSES = {
    "mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause",
    "isc", "unlicense", "0bsd", "cc0-1.0",
}

MAX_AGE_DAYS = 730
