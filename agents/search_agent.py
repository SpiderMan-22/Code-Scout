import requests
from config import GITHUB_TOKEN

API_URL = "https://api.github.com/search/repositories"


def run(query_info, per_keyword=10):
    headers = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"

    found = {}
    for keyword in query_info["keywords"][:3]:
        search = f'{keyword} language:{query_info["language"]} archived:false stars:>=3'
        try:
            response = requests.get(
                API_URL, headers=headers,
                params={"q": search, "per_page": per_keyword}, timeout=20,
            )
        except requests.RequestException as error:
            print(f"  (GitHub connection problem: {error})")
            continue
        if response.status_code != 200:
            try:
                message = response.json().get("message")
            except ValueError:
                message = response.text[:100]
            print(f"  (GitHub search problem {response.status_code}: {message})")
            continue
        for repo in response.json().get("items", []):
            found[repo["full_name"]] = repo
    return list(found.values())
