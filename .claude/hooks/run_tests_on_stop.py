"""Stop hook: if Python files changed since the last commit, run the tests.

If any test fails, exit code 2 stops Claude from finishing and shows it the
failures (via stderr), so it keeps working until the tests pass.
"""
import json
import os
import re
import subprocess
import sys

MAX_OUTPUT = 6000  # characters of pytest output to show Claude


def git_lines(project_dir: str, *args: str) -> list[str]:
    result = subprocess.run(
        ["git", *args], cwd=project_dir, capture_output=True, text=True
    )
    if result.returncode != 0:
        return []
    return [line for line in result.stdout.splitlines() if line.strip()]


def changed_python_files(project_dir: str) -> list[str]:
    tracked = git_lines(project_dir, "diff", "--name-only", "HEAD", "--", "*.py")
    untracked = git_lines(
        project_dir, "ls-files", "--others", "--exclude-standard", "--", "*.py"
    )
    return tracked + untracked


def project_python(project_dir: str) -> str:
    # Prefer the project's own virtualenv, so the right packages are used.
    for rel in (".venv/Scripts/python.exe", ".venv/bin/python"):
        candidate = os.path.join(project_dir, rel)
        if os.path.isfile(candidate):
            return candidate
    return sys.executable


def redact(text: str) -> str:
    # Hide passwords in connection strings like postgresql://user:pass@host
    return re.sub(r"(://[^:/@\s]+:)[^@\s]+@", r"\1***@", text)


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        data = {}

    # Already blocked once and Claude is trying to stop again: let it stop,
    # so a problem Claude cannot fix (e.g. Docker down) doesn't loop forever.
    if data.get("stop_hook_active"):
        return 0

    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or "."
    if not changed_python_files(project_dir):
        return 0

    result = subprocess.run(
        [project_python(project_dir), "-m", "pytest", "-q"],
        cwd=project_dir,
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        return 0

    output = redact((result.stdout + result.stderr).strip())
    if len(output) > MAX_OUTPUT:
        output = "...(truncated)...\n" + output[-MAX_OUTPUT:]
    print(
        "Python files changed and `python -m pytest -q` failed. "
        "Fix the failing tests before finishing "
        "(is `docker compose up -d` running?).\n\n" + output,
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
