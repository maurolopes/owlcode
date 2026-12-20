#!/usr/bin/env python3
"""The result of a head's last full gates run, copied into the gate job of a label run (agents/README.md "The guards").

    python3 .github/gates_mirror.py JOB SHA WORKFLOW [--repo OWNER/REPO] [--timeout S] [--appear S] [--poll S]
        Exit 0 only when the newest full run of the workflow WORKFLOW (a file name: `gates.yml`) for the head SHA has a job
        named JOB that ended with `success`. Exit 1 for anything else, with one line that says why: the job failed, was
        cancelled or skipped, the run has no such job, no full run exists, or the run did not end within --timeout seconds
        (default 1100: under the 20 minutes of a gate job). With no full run yet, it looks again for --appear seconds (default
        60) before it fails: a pull request that opens with a label starts the full run and the label run in the same second.
        A read of `gh` that fails is tried again at the next poll and fails the job only at --timeout (a transient error is no verdict).
        It reads GITHUB_REPOSITORY (when --repo is not given) and GH_TOKEN, and calls `gh`. Standard library only
        (DECISIONS.md "Tooling"); the runner's python3 is 3.12.

Why (OWL-176): GitHub starts the gates workflow on `labeled` for any label, since its filter has no label name, so each
label (the Area label at the opening, `merge-needed`, `decide`, `owner-approved`) started a full run of the gates on a paid
runner. A run for a label other than `recheck` is not cheaper if it passes with no test result or with a skip: the newest
check run of `python` is the one that GitHub reads, so a pass after a failed full run would show the red gate as green
(OWL-164). So a label run runs each gate job on GitHub's runner and copies the result of the head's last full run: it
passes when that run passed and fails when it did not. Only the label `recheck` starts a full run.

A full run is a run of the workflow for the head, started by a `pull_request` event, that a label other than `recheck` did
not start. GitHub's run data has the event but not its action, so the workflow names a label run (`run-name`, the prefix
LABEL_RUN below), and the name is what this script reads. The label `recheck` and a rerun of a full run are full runs. A
run by hand (`workflow_dispatch`) and a push to main are no full run of a pull request: a pull request does not count them
as its check. The newest run is the one that started last (a rerun starts again, so it is newer than a later run that did
not rerun). A label run that sits over an older full run that failed finds that run, never its own pass.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Mapping
from typing import Any, NamedTuple

# The start of the display name of a label run: the workflow's `run-name` is this prefix and the label's name. A full run
# has GitHub's own name (a pull request's title). A title that starts with the prefix hides a full run, so the job fails
# (no full run): the mistake costs a red check, never a false pass.
LABEL_RUN = "gates label run: "
DONE = "completed"


class Result(NamedTuple):
    code: int
    out: str


def say(line: str) -> None:
    print(line, flush=True)


def gh(*args: str) -> Result:
    done = subprocess.run(["gh", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=None, text=True, check=False)
    return Result(done.returncode, done.stdout or "")


def full_runs(reply: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The runs of a reply of the runs endpoint that a label other than `recheck` did not start, by a pull request."""
    return [run for run in reply.get("workflow_runs") or []
            if run.get("event") == "pull_request" and not str(run.get("display_title") or "").startswith(LABEL_RUN)]


def newest(runs: list[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The run that started last: a rerun starts again with the same id, so the id alone is not the order."""
    return max(runs, key=lambda run: (str(run.get("run_started_at") or run.get("created_at") or ""), int(run.get("id") or 0)),
               default=None)


def job_result(jobs: Mapping[str, Any], name: str) -> str | None:
    """None when the job ended with `success`, else why not."""
    found = [job for job in jobs.get("jobs") or [] if job.get("name") == name]
    if not found:
        return f"the full run has no job {name}"
    bad = [str(job.get("conclusion") or job.get("status")) for job in found if job.get("conclusion") != "success"]
    return f"the job {name} of the full run ended with {bad[0]}" if bad else None


def read_runs(read: Result) -> list[Mapping[str, Any]] | None:
    """The full runs of a read of the runs endpoint (none: an empty list), or None when the read failed or is no JSON."""
    try:
        return full_runs(json.loads(read.out)) if not read.code else None
    except json.JSONDecodeError:
        return None


def read_jobs(read: Result) -> Mapping[str, Any] | None:
    """The reply of a read of the jobs endpoint, or None when the read failed or is no JSON."""
    try:
        return json.loads(read.out) if not read.code else None
    except json.JSONDecodeError:
        return None


def mirror(repo: str, job: str, sha: str, workflow: str, timeout: float, appear: float, poll: float) -> int:
    """0 when the newest full run of the head passed in its job `job`, else 1 (the module's docstring)."""
    start = time.monotonic()
    looking = f"repos/{repo}/actions/workflows/{workflow}/runs?head_sha={sha}&event=pull_request&per_page=100"
    while True:
        read = gh("api", looking)
        runs = read_runs(read)  # None for a read that failed: it is tried again at the next poll, never a verdict
        run = newest(runs) if runs else None
        waited = time.monotonic() - start
        if runs is None and waited >= timeout:
            say(f"::error::the runs of {workflow} for the head {sha} could not be read within {int(timeout)} seconds")
            return 1
        if runs is not None and run is None and waited >= appear:
            say(f"::error::no full run of {workflow} exists for the head {sha}")
            return 1
        if run is not None and run.get("status") == DONE:
            jobs = read_jobs(gh("api", f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100"))
            if jobs is not None:  # a failed read of the jobs, or one that is no JSON, is tried again too
                why = job_result(jobs, job)
                if why:
                    say(f"::error::{why}: {run.get('html_url') or run['id']}")
                    return 1
                say(f"the job {job} of the full run {run['id']} passed for the head {sha}: {run.get('html_url') or ''}")
                return 0
        if run is not None and waited >= timeout:
            say(f"::error::the full run {run['id']} did not end, or its jobs could not be read, within {int(timeout)} seconds: "
                f"{run.get('html_url') or ''}")
            return 1
        time.sleep(poll)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="copy the result of the head's last full gates run")
    parser.add_argument("job")
    parser.add_argument("sha")
    parser.add_argument("workflow")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--timeout", type=float, default=1100)
    parser.add_argument("--appear", type=float, default=60)
    parser.add_argument("--poll", type=float, default=15)
    args = parser.parse_args(argv)
    if not args.repo:
        print("gates_mirror.py: no repository (--repo or GITHUB_REPOSITORY)", file=sys.stderr)
        return 2
    return mirror(args.repo, args.job, args.sha, args.workflow, args.timeout, args.appear, args.poll)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
