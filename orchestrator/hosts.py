"""The orchestrator's session hosts (`orchestrator.py` "A run is a session in a session host"), moved out of
`orchestrator.py` one host at a time (OWL-226): for now the plain process host (`ProcessHost`), the session labels that
it reads, and the timeout of its start.

Standard library only, Python 3.11 or newer. It imports nothing from `orchestrator.py`: `orchestrator.py` loads this
file from its own folder only (`sibling`, orchestrator/README.md "The modules").
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time
from pathlib import Path
from typing import Any

GH_TIMEOUT = 60


# The workspaces that the orchestrator labels (`session_label`: `KEY ·` for a key's first start, `KEY · #N` for the Nth: the
# key as Linear shows it, then the orchestrator's mark). A workspace that the owner opened has another label, and
# nothing here closes it. The label holds no time: a run's age comes from its run line (`run_started`).
# The older label (`abc-668-start-20261110T151200`) is read too: a workspace made before an install still closes.
SESSION_LABEL = re.compile(r"^([A-Z][A-Z0-9]{0,9}-[0-9]{1,7}) ·(?: #[0-9]{1,3})?$|^([a-z][a-z0-9]{0,9}-[0-9]{1,7})-start-[0-9]{8}T[0-9]{6}$")


# A decider's session (`decider_label`: `ABC-668 · decide`) has a label of its own, which `own_key` does not read: a wake
# for the key, the busy and idle sessions of a start and a fix, the slots and the stops never see it. `decider_key` reads it.
DECIDER_LABEL = re.compile(r"^([A-Z][A-Z0-9]{0,9}-[0-9]{1,7}) · decide$")


def decider_label(key: str) -> str:
    return f"{key.upper()} · decide"


def decider_key(label: object) -> str | None:
    """The issue key of a decider's session that the orchestrator labelled, else None."""
    found = DECIDER_LABEL.match(str(label or ""))
    return found.group(1) if found else None


def session_label(key: str, start: int = 1) -> str:
    """The label of a key's `start`th start in this process: `ABC-668 ·`, then `ABC-668 · #2`."""
    return f"{key.upper()} ·" if start <= 1 else f"{key.upper()} · #{start}"


def own_key(label: object) -> str | None:
    """The issue key of a workspace that the orchestrator labelled, else None."""
    found = SESSION_LABEL.match(str(label or ""))
    return (found.group(1) or found.group(2)).upper() if found else None


class ProcessHost:
    """A run is a detached process (a new session: a restart of the orchestrator does not end it), its output in a file.
    For a host with no herdr, and for the tests."""

    reports_status = False  # it lists no session, so no slot is told from a list: each issue in In Progress holds one (OWL-134)

    def __init__(self, log_dir: Path) -> None:
        self.log_dir = log_dir
        self.procs: dict[str, subprocess.Popen[bytes]] = {}

    def start(self, label: str, command: str, cwd: str) -> str:
        """The session's id is its log file's name, `KEY-YYYYMMDDTHHMMSS` (`-N` when two starts of a key share a second): the
        label is the same for two starts of a key, so it cannot name a file."""
        self.log_dir.mkdir(parents=True, exist_ok=True)
        name = own_key(label) or (f"{decided}-decide" if (decided := decider_key(label)) else "run")
        base = f"{name}-{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}"
        session, n = base, 1
        while session in self.procs or (self.log_dir / f"{session}.out").exists():
            n += 1
            session = f"{base}-{n}"
        path = self.log_dir / f"{session}.out"
        with path.open("wb") as sink, path.open("rb") as output:
            proc = subprocess.Popen(shlex.split(command), cwd=cwd, stdout=sink, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, start_new_session=True)
            deadline = time.monotonic() + GH_TIMEOUT
            try:
                while True:
                    ended = proc.poll() is not None
                    while line := output.readline():
                        if not line.endswith(b"\n"):
                            output.seek(-len(line), os.SEEK_CUR)
                            break  # the harness has not finished this line yet
                        try:
                            event = json.loads(line)
                        except ValueError:
                            continue
                        if isinstance(event, dict) and (event.get("type"), event.get("subtype")) == ("system", "init"):
                            self.procs[session] = proc
                            return session  # even if the harness already exited after initialization
                    if ended:
                        raise RuntimeError("the harness exited before reporting its session")
                    if time.monotonic() >= deadline:
                        proc.kill()
                        proc.wait()
                        continue  # read any final output before deciding whether the harness started
                    time.sleep(0.05)
            except BaseException:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                raise

    def alive(self, session: str) -> bool:
        proc = self.procs.get(session)
        return proc is not None and proc.poll() is None

    def failed(self, session: str) -> bool:
        """A process's output is no status: never a setup failure."""
        return False

    def tail(self, session: str) -> str:
        out = self.log_dir / f"{session}.out"
        return "\n".join(out.read_text(errors="replace").splitlines()[-60:]) if out.exists() else ""

    def workspaces(self) -> list[dict[str, Any]]:
        """A process has no workspace: its output file stays, and nothing closes."""
        return []

    def wake(self, key: str, text: str) -> bool:
        """A detached process has no input to send to."""
        return False

    def paused(self) -> dict[str | None, tuple[str, str]]:
        """A process's output is no status: never a pause."""
        return {}

    def close(self, workspace: str) -> None:
        raise RuntimeError("the process host has no workspace to close")
