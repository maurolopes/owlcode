#!/usr/bin/env python3
"""agy's adapter of the agents' guards (PreToolUse: write_file, edit_file and run_command; .agents/hooks.json).

It turns agy's tool call (JSON on stdin) into an action of the guards' contract (.agents/guards/guard.py), and a refusal
into agy's: `{"decision": "deny", "reason": MESSAGE}` on stdout. write_file and edit_file are an `edit` of their `Path`;
run_command is a `shell` action of its `CommandLine`. Every other call, and an input that is not a tool call, prints
`{"decision": "allow"}`. A crash of the adapter refuses nothing: it prints `allow` (as Claude Code's adapter,
.claude/hooks/adapter.py). Standard library only, and Python 3.9 (hooks.json runs `python3` from
PATH, which can be macOS's own).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import guard  # after the line above: the entry point (.agents/guards/guard.py), a file of this folder

EDITS = {"write_file", "edit_file"}


def action(event: object) -> dict[str, object] | None:
    """The guards' action for one agy tool call, or None when no guard reads it."""
    if not isinstance(event, dict):
        return None
    call = event.get("toolCall")
    call = call if isinstance(call, dict) else {}
    args = call.get("args")
    args = args if isinstance(args, dict) else {}
    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) else ""
    if call.get("name") in EDITS:
        path = args.get("Path")
        return {"action": "edit", "path": os.path.expanduser(path) if isinstance(path, str) else path, "cwd": cwd}
    if call.get("name") == "run_command":
        return {"action": "shell", "command": args.get("CommandLine"), "cwd": cwd}
    return None


def main() -> int:
    try:
        answer = guard.decide(action(json.load(sys.stdin)))
    except Exception:  # a guard that crashes refuses nothing, and an input that is no JSON passes
        answer = {"allow": True}
    if answer["allow"]:
        print(json.dumps({"decision": "allow"}))
    else:
        print(json.dumps({"decision": "deny", "reason": answer["message"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
