import os
import re
import subprocess
import sys
import tempfile
from agents import llm


def smoke_test(source, timeout=15):
    # Runs the code in a separate process with a time limit. Returns (ok, message).
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "snippet.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(source)
        env = {k: v for k, v in os.environ.items()
               if "KEY" not in k.upper() and "TOKEN" not in k.upper()}
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            p = subprocess.run(
                [sys.executable, path], cwd=tmp, env=env, capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return False, "timed out"
        return p.returncode == 0, ((p.stderr or "") + (p.stdout or "")).strip()[-400:]


def _gen_tests(code, func_name, task):
    prompt = (
        f"Write 4 to 6 simple Python assert statements that test `{func_name}` from the code below. "
        f"Task: {task}\n"
        "Rules: output ONLY raw Python code (no markdown, no explanation). The code below is already "
        "defined above your tests, so do not import it. Use only the standard library. "
        "Only test behaviour that is clearly implied by the code.\n\nCODE:\n" + code
    )
    text = llm.ask(prompt).strip()
    text = re.sub(r"^```(?:python)?|```$", "", text, flags=re.M).strip()
    return text


def run(code, func_name, task):
    ok, message = smoke_test(code)
    if not ok:
        missing = re.search(r"No module named '([^']+)'", message)
        if missing:
            summary = f"needs an extra package: pip install {missing.group(1).split('.')[0]}"
        else:
            summary = f"failed to run: {message[-150:]}"
        return {"passed": False, "summary": summary}

    try:
        tests = _gen_tests(code, func_name, task)
    except Exception:
        return {"passed": True, "summary": "Runs without errors (AI tests skipped: Gemini unavailable)"}

    ok2, message2 = smoke_test(code + "\n\n# ---- tests ----\n" + tests + "\nprint('TESTS_OK')")
    if ok2:
        return {"passed": True, "summary": "Runs without errors and AI-written tests passed"}
    return {"passed": False, "summary": f"AI-written tests failed: {message2[-150:]}"}
