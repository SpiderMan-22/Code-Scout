from concurrent.futures import ThreadPoolExecutor

import requests
from config import GITHUB_TOKEN

API_URL = "https://api.github.com/search/repositories"


def run(query_info, per_keyword=15):
    headers = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"

    def search_keyword(keyword):
        # Requiring a star count hid small but useful utility repositories and
        # example projects. Let relevance and the later safety checks rank them.
        search = f'{keyword} language:{query_info["language"]} archived:false'
        try:
            response = requests.get(
                API_URL, headers=headers,
                params={"q": search, "per_page": per_keyword}, timeout=(5, 12),
            )
        except requests.RequestException as error:
            return keyword, [], f"GitHub connection problem: {error}"
        if response.status_code != 200:
            try:
                message = response.json().get("message")
            except ValueError:
                message = response.text[:100]
            return keyword, [], f"GitHub search problem {response.status_code}: {message}"
        try:
            return keyword, response.json().get("items", []), None
        except ValueError:
            return keyword, [], "GitHub returned an unreadable search response"

    found = {}
    keywords = query_info["keywords"][:3]
    with ThreadPoolExecutor(max_workers=max(1, len(keywords))) as pool:
        results = pool.map(search_keyword, keywords)
        for keyword, repos, error in results:
            if error:
                print(f"  ({error})")
                continue
            for repo in repos:
                found[repo["full_name"]] = repo
    return list(found.values())
