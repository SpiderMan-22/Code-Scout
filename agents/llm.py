from google import genai
from config import GEMINI_API_KEY, GEMINI_MODEL


def ask(prompt, json_mode=False):
    if not GEMINI_API_KEY:
        raise RuntimeError("No Gemini key found in .env")
    client = genai.Client(api_key=GEMINI_API_KEY)
    config = {"response_mime_type": "application/json"} if json_mode else None
    response = client.models.generate_content(
        model=GEMINI_MODEL, contents=prompt, config=config
    )
    return response.text
