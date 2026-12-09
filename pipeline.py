import json
import os
from config import BASE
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
    log("    keywords: " + ", ".join(q["keywords"]))
    if q["language"] != "python":
        return {"ok": False, "error": f"CodeScout supports Python only for now (you asked for {q['language']})."}

    log("[2] Search Agent: searching GitHub")
    repos = search_agent.run(q)
    log(f"    found {len(repos)} repos")
    if not repos:
        return {"ok": False, "error": "No repositories found. Try different words."}

    log("[3] Filter Agent: removing unsafe, unlicensed and outdated repos")
    kept, rejected = filter_agent.run(repos)
    log(f"    kept {len(kept)}, rejected {len(rejected)}")
    for name, reason in rejected[:6]:
        log(f"      rejected {name}: {reason}")
    if not kept:
        return {"ok": False, "error": "All repositories were filtered out. Try a more specific request."}

    log("[4] Rating Agent: scoring")
    ranked = rating_agent.run(kept, q)
    top = [_summary(r) for r in ranked[:5]]

    fallback = None
    for repo in ranked[:5]:
        log(f"[5] Extraction Agent: trying {repo['full_name']}")
        res = extraction_agent.run(repo, q)
        if not res:
            log("    nothing usable here")
            continue
        res["sources"] = [{
            "repo": res["repo"], "url": res["url"], "license": res["license"],
            "author": res["author"], "path": res["path"],
        }]
        log("[6] Sandbox Agent: testing the extracted code")
        res["test"] = sandbox_agent.run(res["code"], res["name"], q["task"])
        log("    " + res["test"]["summary"])
        if res["test"]["passed"]:
            return {"ok": True, "result": res, "ranked": top}
        if fallback is None:
            fallback = res

    if fallback:
        return {"ok": True, "result": fallback, "ranked": top,
                "warning": "No result fully passed testing. This is the best match; check it before using."}
    return {"ok": False, "error": "Could not extract usable code. Try a more specific request."}


SPLIT_PROMPT = """Split this coding request into 2 or 3 small, independent Python sub-tasks,
each one a short plain-English request for a single function. Return ONLY a JSON list of strings.

Request: """


def combine_code(request, log=print):
    log("[Beta] Splitting your request into parts")
    try:
        parts = json.loads(llm.ask(SPLIT_PROMPT + request, json_mode=True))
        parts = [str(p) for p in parts][:3]
    except Exception as error:
        return {"ok": False, "error": f"Combine mode (beta) needs Gemini working: {error}"}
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

    code = "# ---- Combined by CodeScout (BETA) ----\n\n" + "\n\n\n".join(r["code"] for r in results)
    log("[6] Sandbox Agent: testing the combined code")
    ok, message = sandbox_agent.smoke_test(code)
    test = {"passed": ok, "summary": "Combined code runs without errors" if ok
            else f"Combined code failed: {message[-150:]}"}
    log("    " + test["summary"])
    sources = [s for r in results for s in r["sources"]]
    combined = {"name": "combined", "code": code, "sources": sources, "test": test}
    return {"ok": True, "result": combined, "ranked": [],
            "warning": "Beta: combined code from several projects. Review it before using."}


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
