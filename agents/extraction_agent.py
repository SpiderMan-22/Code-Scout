import ast
import re
import requests
from concurrent.futures import ThreadPoolExecutor
from config import GITHUB_TOKEN

STOP = {"the", "and", "for", "with", "that", "this", "from", "code", "function", "python"}


def _headers():
    h = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        h["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return h


def _words(text):
    return {w for w in re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))
            if len(w) > 2 and w not in STOP}


def _list_py_files(repo, wanted):
    url = f"https://api.github.com/repos/{repo['full_name']}/git/trees/{repo['default_branch']}"
    try:
        r = requests.get(url, headers=_headers(), params={"recursive": "1"}, timeout=(5, 12))
    except requests.RequestException:
        return []
    if r.status_code != 200:
        return []
    files = []
    for item in r.json().get("tree", []):
        path = item["path"]
        low = path.lower()
        if item["type"] != "blob" or not low.endswith(".py"):
            continue
        if any(bad in low for bad in ("test", "setup.py", "docs/", "__init__", "conftest")):
            continue
        if item.get("size", 0) > 150000:
            continue
        files.append((len(wanted & _words(path)), path))
    files.sort(reverse=True)
    return [p for _, p in files[:8]]


def _download(repo, path):
    url = f"https://raw.githubusercontent.com/{repo['full_name']}/{repo['default_branch']}/{path}"
    try:
        r = requests.get(url, timeout=(5, 12))
    except requests.RequestException:
        return None
    return r.text if r.status_code == 200 else None


def _best_block(source, wanted):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    lines = source.splitlines()
    defs, imports = {}, []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defs[node.name] = node
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            defs[node.targets[0].id] = node
        elif isinstance(node, (ast.Import, ast.ImportFrom)) and not getattr(node, "level", 0):
            imports.append(node)

    best, best_score = None, 0
    for name, node in defs.items():
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        score = len(wanted & _words(name + " " + (ast.get_docstring(node) or "")))
        if score > best_score:
            best, best_score = name, score
    if not best:
        return None

    needed, queue = set(), [best]
    while queue:
        n = queue.pop()
        if n in needed:
            continue
        needed.add(n)
        for sub in ast.walk(defs[n]):
            if isinstance(sub, ast.Name) and sub.id in defs and sub.id not in needed:
                queue.append(sub.id)

    chosen = sorted((defs[n] for n in needed), key=lambda x: x.lineno)
    used = set()
    for node in chosen:
        used |= {s.id for s in ast.walk(node) if isinstance(s, ast.Name)}

    keep = [i for i in imports if {(a.asname or a.name.split(".")[0]) for a in i.names} & used]

    def seg(node):
        start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
        return "\n".join(lines[start - 1: node.end_lineno])

    code = "\n".join(seg(i) for i in keep) + "\n\n\n" + "\n\n\n".join(seg(n) for n in chosen) + "\n"
    return best, best_score, code


def run(repo, query_info):
    wanted = _words(query_info["task"] + " " + " ".join(query_info["keywords"]))
    best = None
    paths = _list_py_files(repo, wanted)
    with ThreadPoolExecutor(max_workers=max(1, min(8, len(paths)))) as pool:
        sources = pool.map(lambda path: _download(repo, path), paths)
        downloaded = zip(paths, sources)
        for path, source in downloaded:
            if not source:
                continue
            found = _best_block(source, wanted)
            if found and (best is None or found[1] > best["score"]):
                best = {"name": found[0], "score": found[1], "code": found[2], "path": path}
    if not best:
        return None
    try:
        compile(best["code"], "<extracted>", "exec")
    except SyntaxError:
        return None

    license_id = (repo.get("license") or {}).get("spdx_id")
    header = (
        f"# ---- Extracted by CodeScout ----\n"
        f"# Source:  {repo['full_name']} ({repo['html_url']})\n"
        f"# File:    {best['path']}\n"
        f"# Author:  {repo['owner']['login']}\n"
        f"# License: {license_id}\n"
        f"# Please keep this credit and follow the license terms.\n\n"
    )
    # Extracted functions may use names only inside TYPE_CHECKING blocks for
    # annotations. Postponing annotation evaluation keeps those hints from
    # breaking an otherwise runnable snippet at import time.
    best["code"] = header + "from __future__ import annotations\n\n" + best["code"]
    best["repo"] = repo["full_name"]
    best["url"] = repo["html_url"]
    best["license"] = license_id
    best["author"] = repo["owner"]["login"]
    return best
