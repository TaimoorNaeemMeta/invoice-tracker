"""PreToolUse hook: block edits to .env and .env.* files (except .env.example).

Claude Code sends the tool call as JSON on stdin. Exit code 2 blocks the
tool call and shows stderr to Claude; exit code 0 lets it through.
"""
import json
import os
import sys


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0  # Not a payload we understand; don't get in the way.

    tool_input = data.get("tool_input") or {}
    path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    name = os.path.basename(path.replace("\\", "/")).lower()

    if name == ".env.example":
        return 0
    if name == ".env" or name.startswith(".env."):
        print(
            f"Blocked: '{path}' is a secrets file. Editing .env or .env.* files "
            "is not allowed (CLAUDE.md: never commit or print secrets). "
            "Edit .env.example instead, and ask the user to change real "
            "values by hand.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
