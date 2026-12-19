import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from config import BASE, MAX_FIX_ROUNDS
from agents import (query_agent, search_agent, filter_agent, rating_agent,
                    extraction_agent, sandbox_agent, llm)


def _summary(repo):
    return {
        "name": repo["full_name"], "url": repo["html_url"], "score": repo["score"],
        "stars": repo["stargazers_count"],
        "license": (repo.get("license") or {}).get("spdx_id"),
        "description": repo.get("description") or "",
    }


def find_code(request, log=print):
    log("[1] Query Agent: understanding your request")
    q = query_agent.run(request)
    if q["language"] != "python":
        log(f"    identified language: {q['language']}")
        if q["language"] == "html/css":
            error = (
                "This sounds like a web page or interface request, but CodeScout "
                "currently extracts Python code only. Try describing the Python backend "
                "behavior you need, such as a Flask route that checks login credentials."
            )
        else:
            error = (
                f"This request targets {q['language']}, but CodeScout currently "
                "extracts Python code only. Try a Python request instead."
            )
        return {
            "ok": False,
            "error": error,
        }
    log("    keywords: " + ", ".join(q["keywords"]))

    log("[2] Search Agent: searching GitHub")
    repos = search_agent.run(q)
    log(f"    found {len(repos)} repos")
    if not repos:
        return {"ok": False, "error": "No repositories found. Try different words."}

    log("[3] Filter Agent: removing unsafe and unlicensed repos")
    kept, rejected = filter_agent.run(repos)
    stale_count = sum(bool(repo.get("_codescout_stale")) for repo in kept)
    log(f"    kept {len(kept)} safe, licensed repos ({stale_count} older repos ranked lower), rejected {len(rejected)}")
    for name, reason in rejected[:6]:
        log(f"      rejected {name}: {reason}")
    if not kept:
        return {"ok": False, "error": "All repositories were filtered out. Try a more specific request."}

    log("[4] Rating Agent: scoring")
    ranked = rating_agent.run(kept, q)
    top = [_summary(r) for r in ranked[:5]]

    fallback, fallback_score = None, float("-inf")
    # Repository metadata can be a poor guide to which file contains the exact
    # feature. Inspect more candidates before declaring that extraction failed.
    candidates = ranked[:15]
    # GitHub tree and raw-file calls are independent. Check small batches in
    # parallel so one slow repository does not make the whole search crawl.
    for start in range(0, len(candidates), 4):
        batch = candidates[start:start + 4]
        def safe_extract(repo):
            try:
                return extraction_agent.run(repo, q)
            except Exception as error:
                return {"_error": str(error)}

        with ThreadPoolExecutor(max_workers=len(batch)) as pool:
            extracted = list(pool.map(safe_extract, batch))
        for repo, res in zip(batch, extracted):
            log(f"[5] Extraction Agent: trying {repo['full_name']}")
            if res and res.get("_error"):
                log("    repository scan failed: " + res["_error"][:180])
                continue
            if not res:
                log("    no relevant Python block found")
                continue
            res["sources"] = [{
                "repo": res["repo"], "url": res["url"], "license": res["license"],
                "author": res["author"], "path": res["path"],
            }]
            if repo.get("_codescout_stale"):
                res["source_notice"] = "This source repository has not been updated in over two years."
            log("[6] Sandbox Agent: testing the extracted code")
            try:
                res["test"] = sandbox_agent.run(res["code"], res["name"], q["task"])
            except Exception as error:
                res["test"] = {"passed": False, "summary": f"sandbox could not run: {error}"}
            log("    " + res["test"]["summary"])
            if res["test"]["passed"]:
                return {"ok": True, "result": res, "ranked": top,
                        "warning": res.get("source_notice", "")}
            relevance_score = res.get("score", 0)
            if relevance_score > fallback_score:
                fallback, fallback_score = res, relevance_score

    if fallback:
        warning = "No result fully passed testing. This is the best matching snippet we found; review it before using."
        if fallback.get("source_notice"):
            warning += " " + fallback["source_notice"]
        return {"ok": True, "result": fallback, "ranked": top,
                "warning": warning}
    return {"ok": False, "error": (
        "GitHub returned repositories, but CodeScout could not verify a matching Python snippet "
        "in the checked files. Try naming what the code should do and its inputs or output."
    )}


SPLIT_PROMPT = """Split this coding request into 2 or 3 small, independent Python sub-tasks,
each one a short plain-English request for a single function.
Return ONLY a JSON object like {"parts": ["first sub-task", "second sub-task"]}.

Request: """

INTEGRATE_PROMPT = """You are the Integration Agent of CodeScout. You receive Python code pieces that were
extracted from different open-source projects. Your job is to merge them into ONE working Python module
that solves the developer's request. Do NOT just paste the pieces one after another.

Rules:
- Read each piece and work out what it does and how the pieces can feed into each other.
- Write glue code so the pieces really work together. Rename things if names clash, remove duplicate
  imports and duplicate helpers, and fix incompatibilities (argument types, return formats, Python versions).
- Keep the original logic of the pieces. Keep any credit comments you see in the pieces.
- No top-level code that runs when the file runs, except definitions and imports. Do not use input(),
  do not start servers, do not read files or the network at import time.
- Prefer the standard library. Only list a pip package if the code really needs it.
- Also write 4 to 8 simple `assert` statements that check the MERGED system end to end. They run after
  the module code in the same file, so do not import the module.

Reply in EXACTLY this format, with no markdown fences and no other text:
===DEPENDENCIES===
one pip package name per line, or the word none
===CODE===
the complete merged Python module
===TESTS===
the assert statements
===NOTES===
two or three plain sentences: how the pieces were combined and what you changed

Developer's request: {request}

PIECES:
{pieces}
"""

FIX_PROMPT = """You are the Integration Agent of CodeScout. The merged module below failed when it was run
together with its tests. Find the cause and fix it. You may change the code, the tests (only if the tests
are wrong) and the dependency list. Keep the same rules as before: no top-level code that runs on import,
no input(), no servers, prefer the standard library.

Reply in EXACTLY this format, with no markdown fences and no other text:
===DEPENDENCIES===
one pip package name per line, or the word none
===CODE===
the complete fixed Python module
===TESTS===
the assert statements
===NOTES===
one or two plain sentences: what was wrong and what you changed

CURRENT CODE:
{code}

CURRENT TESTS:
{tests}

ERROR OUTPUT:
{error}
"""


def _strip_fences(text):
    text = re.sub(r"^\s*```[a-zA-Z]*[ \t]*\n", "", text)
    return re.sub(r"\n?```\s*$", "", text).strip()


def _parse_reply(text):
    # Reads the Integration Agent's sectioned reply. Returns (dependencies, code, tests, notes).
    def section(name):
        m = re.search(rf"==={name}===[ \t]*\n(.*?)(?=\n===[A-Z]+===|\Z)", text, re.S)
        return _strip_fences(m.group(1)) if m else ""
    deps = [d.strip().strip("-* ").strip() for d in section("DEPENDENCIES").splitlines()]
    deps = [d for d in deps if d and d.lower() != "none"]
    return deps, section("CODE"), section("TESTS"), section("NOTES")


def _pieces_text(results):
    blocks = []
    for i, r in enumerate(results, 1):
        blocks.append(f"--- PIECE {i} (from {r['sources'][0]['repo']}) ---\n{r['code'][:6000]}")
    return "\n\n".join(blocks)


def _credit_header(results):
    lines = ["# ---- Combined by CodeScout (BETA) ----",
             "# Built from these open-source projects. Please keep this credit and follow each license:"]
    for r in results:
        for s in r["sources"]:
            lines.append(f"#   - {s['repo']} by {s['author']} ({s['license']}) {s['url']}")
    return "\n".join(lines) + "\n\n"


def _run_combined(code, tests, python):
    source = code
    if tests:
        source += "\n\n# ---- tests ----\n" + tests + "\nprint('TESTS_OK')"
    ok, message = sandbox_agent.smoke_test(source, timeout=30, python=python, tail=1500)
    if ok and tests and "TESTS_OK" not in message:
        ok, message = False, "The code stopped before the tests finished (did it call exit()?)"
    return ok, message


def combine_code(request, log=print):
    log("[Beta] Splitting your request into parts")
    try:
        data = json.loads(llm.ask(SPLIT_PROMPT + request, json_mode=True))
        parts = data.get("parts", []) if isinstance(data, dict) else data
        parts = [str(p) for p in parts][:3]
    except Exception as error:
        return {"ok": False, "error": f"Combine mode (beta) needs the AI (OpenRouter) working: {error}"}
    if len(parts) < 2:
        return {"ok": False, "error": "Could not split the request. Try describing 2 or 3 separate pieces."}

    results = []
    for part in parts:
        log(f"--- Sub-task: {part}")
        found = find_code(part, log)
        if found["ok"]:
            results.append(found["result"])
    if len(results) < 2:
        return {"ok": False, "error": "Could not find code for enough parts. Try normal mode."}

    log("[7] Integration Agent: merging the pieces into one system")
    try:
        reply = llm.ask(INTEGRATE_PROMPT.format(request=request, pieces=_pieces_text(results)))
    except Exception as error:
        return {"ok": False, "error": f"Integration Agent failed: {error}"}
    deps, code, tests, notes = _parse_reply(reply)
    if not code:
        return {"ok": False, "error": "The Integration Agent did not return any code. Try again."}

    env_folder, python, installed = None, None, []
    passed, message, rounds_used = False, "", 0
    try:
        for attempt in range(MAX_FIX_ROUNDS + 1):
            packages = sandbox_agent.clean_packages(deps)
            if packages and packages != installed:
                log("[8] Sandbox Agent: installing dependencies in a throwaway environment: "
                    + ", ".join(packages))
                sandbox_agent.drop_env(env_folder)
                env_folder, python, install_error = sandbox_agent.make_env(packages)
                installed = packages if python else []
                if not python:
                    passed, message = False, f"Could not install {', '.join(packages)}: {install_error}"
            if not packages or python:
                log("[9] Sandbox Agent: testing the merged system")
                passed, message = _run_combined(code, tests, python)
            if passed:
                break
            log("    failed: " + message[-200:].replace("\n", " "))
            if attempt == MAX_FIX_ROUNDS:
                break
            rounds_used = attempt + 1
            log(f"[10] Integration Agent: fixing the errors (attempt {rounds_used} of {MAX_FIX_ROUNDS})")
            try:
                fixed = llm.ask(FIX_PROMPT.format(code=code, tests=tests, error=message))
            except Exception as error:
                message += f" (the AI could not be reached to fix it: {error})"
                break
            new_deps, new_code, new_tests, new_notes = _parse_reply(fixed)
            if not new_code:
                break
            code, tests = new_code, new_tests
            deps = list(dict.fromkeys(deps + new_deps))
            notes = new_notes or notes
    finally:
        sandbox_agent.drop_env(env_folder)

    if passed:
        summary = "Merged system runs and the AI-written tests passed"
        if rounds_used:
            summary += f" (after {rounds_used} automatic fix{'es' if rounds_used > 1 else ''})"
    else:
        summary = f"Still failing after {MAX_FIX_ROUNDS} fix attempts: {message[-150:]}"
    log("    " + summary)

    sources = [s for r in results for s in r["sources"]]
    warning = "Beta: AI-merged code from several projects. Review it before using."
    if notes:
        warning += " " + notes
    if installed:
        warning += " To run it you need: pip install " + " ".join(installed)
    if not passed:
        warning += " It did NOT pass testing, so treat it as a draft."
    combined = {"name": "combined", "code": _credit_header(results) + code + "\n",
                "sources": sources, "test": {"passed": passed, "summary": summary}}
    return {"ok": True, "result": combined, "ranked": [], "warning": warning}


def save_output(res):
    folder = os.path.join(BASE, "output")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "result.py"), "w", encoding="utf-8") as f:
        f.write(res["code"])
    lines = ["# Credits", "", "This code was extracted by CodeScout from these open-source projects:", ""]
    for s in res["sources"]:
        lines.append(f"- {s['repo']} by {s['author']} - {s['url']} - License: {s['license']} (file: {s['path']})")
    lines += ["", "Please keep these credits and follow each license."]
    with open(os.path.join(folder, "CREDITS.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
