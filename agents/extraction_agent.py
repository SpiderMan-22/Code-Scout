import ast
import re
import posixpath
import time
import requests
from concurrent.futures import ThreadPoolExecutor
from config import GITHUB_TOKEN

STOP = {"the", "and", "for", "with", "that", "this", "from", "code", "function", "python"}

_SPEECH_TO_TEXT = re.compile(
    r"\b(?:speech\s+to\s+text|audio\s+to\s+text|voice\s+to\s+text|"
    r"speech\s+recognition|asr|stt|transcri\w*|recogniz\w*)\b",
    re.I,
)
_TEXT_TO_SPEECH = re.compile(
    r"\b(?:text\s+to\s+speech|text\s+to\s+audio|speech\s+synthes\w*|"
    r"synthes\w*\s+speech|voice\s+generation|tts)\b",
    re.I,
)
_BEHAVIORAL_REQUEST = re.compile(
    r"\b(?:route[\s-]+handlers?|endpoints?|validation\s+logic)\b", re.I
)
_BEHAVIORAL_SYMBOLS = (
    re.compile(r"@\s*(?:router|app)\s*\."),
    re.compile(r"\bDepends\s*\("),
    re.compile(r"\bHTTPBearer\b"),
    re.compile(r"\bjwt\s*\.\s*decode\s*\("),
)
_BASE_MODEL = re.compile(r"\bclass\s+\w+\s*\([^)]*\bBaseModel\b")
_BEHAVIOR_PATH_CUES = {
    "api", "auth", "controller", "controllers", "endpoint", "endpoints",
    "route", "routes", "router", "routers", "validation", "validator",
}


def _audio_direction(text):
    """Identify explicit speech conversion direction in a request or code path."""
    normalized = re.sub(r"[_\-/]+", " ", text.lower())
    speech_to_text = bool(_SPEECH_TO_TEXT.search(normalized))
    text_to_speech = bool(_TEXT_TO_SPEECH.search(normalized))
    if speech_to_text == text_to_speech:
        return None
    return "speech_to_text" if speech_to_text else "text_to_speech"


def _candidate_audio_direction(path, name, block_source):
    """Require the extracted block itself to perform audio conversion."""
    try:
        tree = ast.parse(block_source)
        identifiers = []
        for item in ast.walk(tree):
            if isinstance(item, ast.Name):
                identifiers.append(item.id)
            elif isinstance(item, ast.Attribute):
                identifiers.append(item.attr)
            elif isinstance(item, ast.arg):
                identifiers.append(item.arg)
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                identifiers.append(item.name)
        block_text = f"{name} {' '.join(identifiers)}".lower()
    except SyntaxError:
        block_text = name.lower()
    context_text = f"{path} {block_text}".lower()
    file_name = posixpath.basename(path.lower())
    normalized_path = re.sub(r"[_\-]+", " ", file_name)
    stt_action = bool(re.search(
        r"\b(?:transcri\w*|asr|stt|recogniz\w*|speech_to_text|audio_to_text)\b",
        block_text,
    ) or re.search(r"\b(?:transcri\w*|asr|stt|speech to text|audio to text)\b", normalized_path))
    tts_action = bool(re.search(
        r"\b(?:tts|synthes\w*|text_to_speech|text_to_audio)\b", block_text
    ) or re.search(r"\b(?:tts|synthes\w*|text to speech|text to audio)\b", normalized_path))
    context_text = re.sub(r"[_\-/]+", " ", context_text)
    has_audio_context = bool(re.search(r"\b(?:audio|speech|voice|transcript)\w*\b", context_text))
    if not has_audio_context or stt_action == tts_action:
        return None
    return "speech_to_text" if stt_action else "text_to_speech"


def _behavior_score(path, source, requested):
    if not requested:
        return 0
    matches = sum(bool(pattern.search(source)) for pattern in _BEHAVIORAL_SYMBOLS)
    score = matches * 3
    if set(path.lower().split("/")) & {"schemas", "models", "types"}:
        score -= 4
    if _only_base_models(source) and matches == 0:
        score -= 4
    return score


def _only_base_models(source):
    if not _BASE_MODEL.search(source):
        return False
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    other_definitions = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        or (isinstance(node, ast.ClassDef) and not _BASE_MODEL.search(
            ast.get_source_segment(source, node) or ""
        ))
    ]
    return bool(classes) and not other_definitions


def _headers():
    h = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        h["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return h


def _words(text):
    return {w for w in re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))
            if len(w) > 2 and w not in STOP}


def _node_words(lines, node):
    """Collect names and useful text from a code block without walking its AST repeatedly."""
    start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
    return _words("\n".join(lines[start - 1:node.end_lineno]))


def _required_concept_groups(request_text):
    """Keep common multi-step requests from matching only half the task."""
    normalized = request_text.lower()
    wants_sort = bool(re.search(r"\b(?:sort|sorting|sorted|order|ordering)\b", normalized))
    wants_sum = bool(re.search(r"\b(?:add|adding|sum|summing|total|addition)\b", normalized))
    if wants_sort and wants_sum:
        return (
            {"sort", "sorting", "sorted", "order", "ordering"},
            {"add", "adding", "sum", "summing", "total", "addition"},
        )
    return ()


def _list_py_files(repo, wanted, prefer_behavior=False):
    url = f"https://api.github.com/repos/{repo['full_name']}/git/trees/{repo['default_branch']}"
    try:
        r = requests.get(url, headers=_headers(), params={"recursive": "1"}, timeout=(3, 7))
    except requests.RequestException:
        return [], []
    if r.status_code != 200:
        return [], []
    files, all_python_files = [], []
    for item in r.json().get("tree", []):
        path = item["path"]
        low = path.lower()
        if item["type"] != "blob" or not low.endswith(".py"):
            continue
        all_python_files.append(path)
        path_parts = set(low.split("/"))
        if (path_parts & {"test", "tests", "docs", "doc", "__pycache__"}
                or low.endswith(("setup.py", "conftest.py", "__init__.py"))):
            continue
        if item.get("size", 0) > 150000:
            continue
        path_score = len(wanted & _words(path))
        if prefer_behavior:
            path_parts = set(low.split("/"))
            path_score += 2 * min(2, len(_words(path) & _BEHAVIOR_PATH_CUES))
            if path_parts & {"schemas", "models", "types"}:
                path_score -= 4
        files.append((path_score, path))
    files.sort(reverse=True)
    return [p for _, p in files[:10]], all_python_files


def _download(repo, path, timeout=(3, 8)):
    url = f"https://raw.githubusercontent.com/{repo['full_name']}/{repo['default_branch']}/{path}"
    try:
        r = requests.get(url, timeout=timeout)
    except requests.RequestException:
        return None
    return r.text if r.status_code == 200 else None


def _best_block(source, wanted, prefer_behavior=False, minimum_score=None,
                file_path="", request_text=""):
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
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            imports.append(node)

    best, best_score = None, 0
    for name, node in defs.items():
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        direct_words = _words(name + " " + (ast.get_docstring(node) or ""))
        body_words = _node_words(lines, node)
        if any(not (group & (direct_words | body_words))
               for group in _required_concept_groups(request_text)):
            continue
        direct_matches = len(wanted & direct_words)
        body_matches = len(wanted & body_words)
        # Names/docstrings are strong evidence; implementation identifiers and
        # literals recover generic functions such as `process(data)` whose body
        # clearly calls `transcribe(audio)` or `sorted(numbers)`.
        score = direct_matches * 3 + min(4, body_matches)
        if direct_matches or body_matches:
            score += min(1, len(wanted & _words(file_path)))
        if prefer_behavior:
            start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
            node_source = "\n".join(lines[start - 1:node.end_lineno])
            behavior_matches = sum(
                bool(pattern.search(node_source)) for pattern in _BEHAVIORAL_SYMBOLS
            )
            if behavior_matches:
                score += 2 + behavior_matches
        if score > best_score:
            best, best_score = name, score
    # Do not accept a code block just because one generic word such as "login"
    # happens to appear in a multi-part request. For a single-concept request,
    # one matching term can still be enough.
    if minimum_score is None:
        minimum_score = min(2, len(wanted))
    if not best or best_score < minimum_score:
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
    best_source = seg(defs[best])
    return best, best_score, code, best_source


def _bound_names(node):
    names = set()
    for alias in node.names:
        if alias.name == "*":
            continue
        names.add(alias.asname or (
            alias.name.split(".")[0] if isinstance(node, ast.Import) else alias.name
        ))
    return names


def _target_names(target):
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        return set().union(*(_target_names(item) for item in target.elts))
    return set()


def _extract_symbols(source, requested_names):
    """Return definitions and their same-file dependencies for imported names."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return "", set(requested_names)

    definitions, imports, imported_bindings = {}, [], {}
    for node in tree.body:
        names = set()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                names |= _target_names(target)
        elif isinstance(node, ast.AnnAssign):
            names |= _target_names(node.target)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            imports.append(node)
            for imported_name in _bound_names(node):
                imported_bindings[imported_name] = node
        for name in names:
            definitions[name] = node

    missing = set(requested_names) - set(definitions) - set(imported_bindings)
    needed, queue = set(), [name for name in requested_names if name in definitions]
    while queue:
        name = queue.pop()
        if name in needed:
            continue
        needed.add(name)
        node = definitions[name]
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                if sub.id in definitions and sub.id not in needed:
                    queue.append(sub.id)

    chosen = sorted((definitions[name] for name in needed), key=lambda item: item.lineno)
    used = {
        sub.id
        for node in chosen
        for sub in ast.walk(node)
        if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load)
    }
    selected_imports = {
        imported_bindings[name] for name in requested_names if name in imported_bindings
    }
    kept_imports = []
    for node in imports:
        if getattr(node, "module", None) == "__future__":
            continue
        if node in selected_imports or _bound_names(node) & used:
            kept_imports.append(node)
    lines = source.splitlines()

    def segment(node):
        start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
        return "\n".join(lines[start - 1:node.end_lineno])

    pieces = [segment(node) for node in kept_imports + chosen]
    return "\n\n".join(pieces), missing


def _module_path(module, level, current_path, all_python_files):
    if not module and not level:
        return None
    if level:
        parents = posixpath.dirname(current_path).split("/")
        parents = [part for part in parents if part]
        remove = level - 1
        if remove > len(parents):
            return None
        parts = parents[:len(parents) - remove]
        if module:
            parts.extend(module.split("."))
    else:
        parts = module.split(".")

    module_base = "/".join(parts)
    targets = {module_base + ".py", module_base + "/__init__.py"}
    if isinstance(all_python_files, dict):
        matches = []
        for target in targets:
            basename = posixpath.basename(target)
            matches.extend(
                path for path in all_python_files.get(basename, [])
                if path == target or path.endswith("/" + target)
            )
    else:
        paths = [path.replace("\\", "/") for path in all_python_files]
        exact = [path for path in paths if path in targets]
        matches = exact or [
            path for path in paths
            if any(path.endswith("/" + target) for target in targets)
        ]
    if not matches:
        return None

    current_parts = posixpath.dirname(current_path).split("/")
    def locality(path):
        path_parts = posixpath.dirname(path).split("/")
        common = 0
        for left, right in zip(current_parts, path_parts):
            if left != right:
                break
            common += 1
        return (-common, len(path))
    return min(matches, key=locality)


def _resolve_local_imports(repo, code, current_path, all_python_files, source_cache,
                           depth=0, deadline=None):
    """Inline resolvable `from ... import NAME` imports from the same repository."""
    if depth >= 4 or (deadline is not None and time.monotonic() >= deadline):
        return code
    for _ in range(2):
        if deadline is not None and time.monotonic() >= deadline:
            return code
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return code
        lines = code.splitlines()
        replacements = {}
        resolved_count = 0
        for node in tree.body:
            if not isinstance(node, ast.ImportFrom) or node.module == "__future__":
                continue
            dependency_path = _module_path(
                node.module, node.level, current_path, all_python_files
            )
            if not dependency_path:
                continue
            dependency_source = source_cache.get(dependency_path)
            if dependency_source is None:
                remaining = (deadline - time.monotonic()) if deadline is not None else 8
                if remaining <= 0.2:
                    continue
                dependency_source = _download(
                    repo, dependency_path,
                    timeout=(min(2, remaining), min(4, remaining)),
                )
                if dependency_source is None:
                    continue
                source_cache[dependency_path] = dependency_source

            requested_names = {alias.name for alias in node.names if alias.name != "*"}
            extracted, missing = _extract_symbols(dependency_source, requested_names)
            if not extracted:
                continue
            resolved_count += 1
            extracted = _resolve_local_imports(
                repo, extracted, dependency_path, all_python_files, source_cache,
                depth + 1, deadline,
            )
            definitions = [f"# Inlined from {dependency_path}\n{extracted}"]
            unresolved = [
                alias for alias in node.names
                if alias.name == "*" or alias.name in missing
            ]
            for alias in node.names:
                if alias.name in requested_names - missing and alias.asname and alias.asname != alias.name:
                    definitions.append(f"{alias.asname} = {alias.name}")
            if unresolved:
                module_name = ("." * node.level) + (node.module or "")
                imported = ", ".join(
                    alias.name + (f" as {alias.asname}" if alias.asname else "")
                    for alias in unresolved
                )
                definitions.append(f"from {module_name} import {imported}")
            replacements[(node.lineno - 1, node.end_lineno)] = "\n\n".join(definitions)
            if resolved_count >= 4:
                break

        if not replacements:
            break
        output, index = [], 0
        while index < len(lines):
            replacement = replacements.get((index, index + 1))
            if replacement is not None:
                output.extend(replacement.splitlines())
                index += 1
                continue
            matched = next((key for key in replacements if key[0] == index), None)
            if matched:
                output.extend(replacements[matched].splitlines())
                index = matched[1]
                continue
            output.append(lines[index])
            index += 1
        code = "\n".join(output)
    return code


def run(repo, query_info):
    deadline = time.monotonic() + 18
    wanted = _words(query_info["task"] + " " + " ".join(query_info["keywords"]))
    request_text = query_info["task"] + " " + " ".join(query_info["keywords"])
    prefer_behavior = bool(_BEHAVIORAL_REQUEST.search(request_text))
    requested_direction = _audio_direction(query_info.get("task", ""))
    if requested_direction is None:
        requested_direction = _audio_direction(" ".join(query_info.get("keywords", [])))
    best = None
    paths, all_python_files = _list_py_files(repo, wanted, prefer_behavior)
    # Index by filename once; resolving each import by scanning a large
    # repository tree repeatedly made some repositories take minutes to inspect.
    module_index = {}
    for file_path in all_python_files:
        normalized = file_path.replace("\\", "/")
        module_index.setdefault(posixpath.basename(normalized), []).append(normalized)
    source_cache = {}
    with ThreadPoolExecutor(max_workers=max(1, min(8, len(paths)))) as pool:
        sources = pool.map(lambda path: _download(repo, path, timeout=(2, 4)), paths)
        downloaded = zip(paths, sources)
        for path, source in downloaded:
            if not source:
                continue
            source_cache[path] = source
            found = _best_block(
                source, wanted, prefer_behavior,
                minimum_score=1 if requested_direction else None,
                file_path=path,
                request_text=request_text,
            )
            if found and requested_direction:
                candidate_direction = _candidate_audio_direction(path, found[0], found[3])
                if candidate_direction != requested_direction:
                    continue
            score = found[1] + _behavior_score(path, source, prefer_behavior) if found else 0
            if found and (best is None or score > best["score"]):
                best = {"name": found[0], "score": score, "code": found[2], "path": path}
    if not best:
        return None
    best["code"] = _resolve_local_imports(
        repo, best["code"], best["path"], module_index, source_cache,
        deadline=deadline,
    )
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
