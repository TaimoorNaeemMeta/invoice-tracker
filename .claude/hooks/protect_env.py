"""PreToolUse hook: keep Claude away from .env and .env.* files (except .env.example).

Blocks two things:
- file edits (Edit, Write, MultiEdit, NotebookEdit) whose target is a secrets file;
- shell commands (Bash, PowerShell) that mention a secrets file at all, since a
  command that names the file can read, print, copy or change it.

Claude Code sends the tool call as JSON on stdin. Exit code 2 blocks the
tool call and shows stderr to Claude; exit code 0 lets it through.
"""
import json
import os
import re
import sys

# ".env" or ".env.<suffix>" as its own path piece: not part of a longer word
# (".envrc", "process.env", "os.environ" do not match).
ENV_FILE_RE = re.compile(r"(?<![\w.-])\.env(?:\.[\w.-]+)?(?![\w-])", re.IGNORECASE)
ALLOWED = {".env.example"}

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SHELL_TOOLS = {"Bash", "PowerShell"}


def is_secrets_name(name: str) -> bool:
    name = name.lower()
    if name in ALLOWED:
        return False
    return name == ".env" or name.startswith(".env.")


def blocked_in_command(command: str) -> str | None:
    """Return the first secrets-file name the command mentions, if any."""
    for match in ENV_FILE_RE.finditer(command):
        if match.group(0).lower() not in ALLOWED:
            return match.group(0)
    return None


def block(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0  # Not a payload we understand; don't get in the way.

    tool = data.get("tool_name") or ""
    tool_input = data.get("tool_input") or {}

    if tool in SHELL_TOOLS:
        hit = blocked_in_command(tool_input.get("command") or "")
        if hit:
            return block(
                f"Blocked: this command mentions '{hit}', a secrets file. Shell "
                "commands may not read, print, copy or change .env or .env.* "
                "files (CLAUDE.md: never print or commit secrets). Use "
                ".env.example instead, and ask the user to handle real values "
                "by hand."
            )
        return 0

    path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    name = os.path.basename(path.replace("\\", "/"))
    if is_secrets_name(name):
        return block(
            f"Blocked: '{path}' is a secrets file. Editing .env or .env.* files "
            "is not allowed (CLAUDE.md: never commit or print secrets). "
            "Edit .env.example instead, and ask the user to change real "
            "values by hand."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
