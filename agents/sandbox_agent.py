import os
import re
import shutil
import subprocess
import sys
import tempfile
from agents import llm


def smoke_test(source, timeout=15, python=None, tail=400):
    # Run a snippet in a short-lived, isolated Python process. The audit hook
    # blocks network/process access and limits file writes to this temp folder.
    # This is a lightweight local sandbox, not an operating-system container.
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "snippet.py")
        runner = os.path.join(tmp, "runner.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(source)
        runner_source = r'''import os
import sys

root = os.path.realpath(os.path.dirname(__file__))
snippet_path = os.path.join(root, "snippet.py")
with open(snippet_path, encoding="utf-8") as source_file:
    snippet = source_file.read()

read_roots = {root, os.path.realpath(sys.prefix), os.path.realpath(sys.base_prefix)}
write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND

def within_root(path):
    if not isinstance(path, (str, bytes, os.PathLike)):
        return True
    try:
        resolved = os.path.realpath(os.fsdecode(path))
        return any(os.path.commonpath((resolved, allowed)) == allowed for allowed in read_roots)
    except (OSError, ValueError):
        return False

def audit(event, args):
    if event.startswith(("socket.", "subprocess.", "os.system", "os.exec", "os.fork",
                         "os.spawn", "pty.", "ctypes.dlopen", "winreg.")):
        raise PermissionError("sandbox blocked network or process access")
    if event == "open" and args:
        path = args[0]
        mode = args[1] if len(args) > 1 else None
        flags = args[2] if len(args) > 2 else 0
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+"))
        writing = writing or (isinstance(flags, int) and bool(flags & write_flags))
        if writing and not within_root(path):
            raise PermissionError("sandbox blocked a write outside its temporary folder")
        if not writing and not within_root(path):
            raise PermissionError("sandbox blocked a read outside its temporary folder and Python installation")
    if event in {"os.mkdir", "os.remove", "os.rmdir", "os.chmod", "os.chown",
                 "os.symlink", "os.link"} and args and not within_root(args[0]):
        raise PermissionError("sandbox blocked a filesystem change outside its temporary folder")
    if event in {"os.rename", "os.replace"} and len(args) >= 2:
        if not within_root(args[0]) or not within_root(args[1]):
            raise PermissionError("sandbox blocked a filesystem change outside its temporary folder")
    if event == "shutil.copyfile" and len(args) >= 2 and not within_root(args[1]):
        raise PermissionError("sandbox blocked a write outside its temporary folder")

sys.addaudithook(audit)
scope = {"__name__": "__main__", "__file__": snippet_path}
exec(compile(snippet, snippet_path, "exec"), scope, scope)
'''
        with open(runner, "w", encoding="utf-8") as f:
            f.write(runner_source)
        env = {k: v for k, v in os.environ.items()
               if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT"}}
        env.update({
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "HOME": tmp,
            "USERPROFILE": tmp,
            "TEMP": tmp,
            "TMP": tmp,
            "TMPDIR": tmp,
            "XDG_CACHE_HOME": tmp,
        })
        try:
            p = subprocess.run(
                [python or sys.executable, "-I", "-B", runner], cwd=tmp, env=env, capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return False, "timed out"
        return p.returncode == 0, ((p.stderr or "") + (p.stdout or "")).strip()[-tail:]


PKG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(==[A-Za-z0-9.]+)?$")
STDLIB = getattr(sys, "stdlib_module_names", set())


def clean_packages(names, limit=6):
    # Keeps only safe-looking pip package names (no options, URLs or standard-library modules).
    out = []
    for name in names:
        name = str(name).strip()
        base = name.split("==")[0].replace("-", "_").lower()
        if PKG_RE.match(name) and base not in STDLIB and name not in out:
            out.append(name)
    return out[:limit]


def make_env(packages):
    # Builds a throwaway virtual environment with the packages installed.
    # Returns (folder, python_path or None, error_message). Delete the folder with drop_env().
    folder = tempfile.mkdtemp(prefix="codescout_env_")
    safe_env = {k: v for k, v in os.environ.items()
                if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT"}}
    safe_env.update({"HOME": folder, "USERPROFILE": folder, "TEMP": folder,
                     "TMP": folder, "TMPDIR": folder, "PYTHONIOENCODING": "utf-8"})
    try:
        subprocess.run([sys.executable, "-m", "venv", folder], check=True,
                       capture_output=True, timeout=180, env=safe_env)
        sub, exe = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
        python = os.path.join(folder, sub, exe)
        p = subprocess.run(
            [python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *packages],
            capture_output=True, text=True, timeout=300, env=safe_env)
        if p.returncode != 0:
            return folder, None, (p.stderr or p.stdout).strip()[-300:]
        return folder, python, ""
    except Exception as error:
        return folder, None, str(error)[-300:]


def drop_env(folder):
    if folder:
        shutil.rmtree(folder, ignore_errors=True)


def _gen_tests(code, func_name, task):
    prompt = (
        f"Write 3 to 5 simple Python assert statements that call `{func_name}` and check the requested behavior.\n"
        f"User request: {task}\n"
        "Rules: output ONLY raw Python assert statements (no markdown or explanation). The code is already "
        "defined above the tests, so do not import it. Use only the standard library and small in-memory "
        "inputs. If the code does not appear to implement the request, write an assertion that exposes "
        "the mismatch rather than testing unrelated behavior.\n\nCODE:\n" + code
    )
    text = llm.ask(prompt, max_tokens=220, timeout=(4, 12)).strip()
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
        return {"passed": True, "summary": "Runs without errors (AI tests skipped: AI unavailable)"}

    ok2, message2 = smoke_test(code + "\n\n# ---- tests ----\n" + tests + "\nprint('TESTS_OK')")
    if ok2:
        return {"passed": True, "summary": "Runs without errors and AI-written tests passed"}
    return {"passed": False, "summary": f"AI-written tests failed: {message2[-150:]}"}
