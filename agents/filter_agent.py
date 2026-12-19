import re
from datetime import datetime, timezone
from config import PERMISSIVE_LICENSES, MAX_AGE_DAYS

DENY_PATTERN = re.compile(
    r"(exploit|brute|creeper|phishing|malware|keylogger|ransomware|ddos|pentest|hacking|credential stuffing)",
    re.I,
)


def days_since(date_text):
    pushed = datetime.fromisoformat(date_text.replace("Z", "+00:00"))
    return (datetime.now(timezone.utc) - pushed).days


def run(repos):
    kept, rejected = [], []
    for repo in repos:
        license_id = ((repo.get("license") or {}).get("spdx_id") or "").lower()
        text = " ".join([
            repo["name"].replace("-", " ").replace("_", " "),
            repo.get("description") or "",
            " ".join(repo.get("topics") or []),
        ])

        if repo.get("archived"):
            reason = "archived (no longer maintained)"
        elif repo.get("disabled"):
            reason = "disabled"
        elif DENY_PATTERN.search(text):
            reason = "looks like a security/attack tool (unsafe)"
        elif license_id not in PERMISSIVE_LICENSES:
            reason = f"license not safe/permissive ({license_id or 'none'})"
        else:
            # Age is a ranking hint rather than a hard rejection. Stable, old
            # libraries can still contain the exact implementation requested.
            repo["_codescout_stale"] = days_since(repo["pushed_at"]) > MAX_AGE_DAYS
            kept.append(repo)
            continue
        rejected.append((repo["full_name"], reason))
    return kept, rejected
