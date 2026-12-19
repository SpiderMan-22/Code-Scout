import math
import re
from agents.filter_agent import days_since

STOP = {"the", "and", "for", "with", "that", "this", "from", "code", "function", "python"}


def _words(text):
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in STOP}


def run(repos, query_info):
    wanted = _words(query_info["task"] + " " + " ".join(query_info["keywords"]))

    for repo in repos:
        age = days_since(repo["pushed_at"])
        if age <= 90:
            activity = 1.5
        elif age <= 365:
            activity = 1.0
        elif age <= 730:
            activity = 0.5
        else:
            activity = 0.0
        if repo.get("_codescout_stale"):
            activity -= 0.75

        popularity = min(1.0, math.log10(repo["stargazers_count"] + 1) / 4)

        license_id = ((repo.get("license") or {}).get("spdx_id") or "").lower()
        license_score = 1.0 if license_id in {"mit", "apache-2.0", "bsd-3-clause", "bsd-2-clause"} else 0.7

        repo_text = " ".join([
            repo["name"].replace("-", " ").replace("_", " "),
            repo.get("description") or "",
            " ".join(repo.get("topics") or []),
        ])
        overlap = len(wanted & _words(repo_text)) / max(1, len(wanted))
        relevance = min(1.0, overlap * 2) * 1.5

        repo["score"] = round(activity + popularity + license_score + relevance, 1)

    return sorted(repos, key=lambda r: r["score"], reverse=True)
