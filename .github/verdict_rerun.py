#!/usr/bin/env python3
"""The rerun of the gates, for the workflow verdict-rerun.yml (agents/README.md "The guards": its logic
moved here from the workflow, so a change of the rules needs no workflow patch). A rerun of the gates that passes on the head
the reviewer approved gives the check `verdict` back, with no new review and no new round.

    python3 .github/verdict_rerun.py check
        the step "The check verdict from the approve, after a rerun that passed". It finds the open pull request of this repository
        (never a fork's: agents/README.md "Fork pull requests") whose head is HEAD, asks main's verdict.py `rerun` whether the approve covers the head, and writes the check it prints. When the pull request
        changes a code owner's file, or a guarded file whose guard check did not pass, and the owner's label does not stand
        (as `merge` reads it), the check it writes fails and says that the head waits for the label (OWL-168: `verdict` is
        the guard of these files). It reads GITHUB_REPOSITORY, GH_TOKEN (the reviewer app's: it writes the check), HEAD, BRANCH,
        REVIEWER, UPDATER and GITHUB_OUTPUT, and OWNER and RUN_CREATED for the label (the runner's GITHUB_REPOSITORY_OWNER and
        the event's `workflow_run.created_at` when the step has none), and appends `pr=N` there when it wrote the check (`pr=`
        when it did not). Exit 0; gh's code when a read or the write of the check fails
    python3 .github/verdict_rerun.py merge
        the step "Auto-merge, or Owner action for a code owner's file; the issue back to Approved": auto-merge on (or the owner's
        files, and the guarded files whose guard check did not pass, wait in Owner action), and the issue to Approved. It
        reads GITHUB_REPOSITORY, GH_TOKEN (the implementer app's), PR, HEAD, BRANCH, REVIEWER (the reviewer app's login:
        its last verdict gives the guard check; with none, each guarded change waits), LINEAR_API_KEY, OWNER, RUN_CREATED (the creation of the gates run), TRIES (5) and WAIT (seconds
        between two tries, 10), and calls `gh`, verdict.py and linear.py. Exit 0; 1 when GitHub refused auto-merge on every
        try or for a reason that a new try cannot fix (the label `rerun-needed` and the issue in Owner action, as `report` does)

The decision is main's verdict.py `rerun`: same head, the reviewer's last verdict an approve, the last comment that starts
the rounds again the implementer app's FAILED_GATES, the gates' conclusion success. The issue waits in Owner action with the
label `rerun-needed` (implementer.md): the rerun is the owner's answer, so the command `merge` takes each label of ACTION_LABELS off and moves the issue to
Approved. Main's code only: the workflow runs this script from main's checkout, since its steps hold the tokens that write a
check and turn on auto-merge. A code owner's file, and a guarded file whose guard check in the approve did not pass
(main's verdict.py `merges`, the decision of `report` too), get no auto-merge here, unless the owner's label `owner-approved`
stands (as in `report`): GitHub's issue events show that the label's last event is `labeled` by the repository
owner, and newer than the first gates run of this head (a label older than that was put on an older head). A review's or a
comment's text proves nothing: the reviewer app posts the model's words. Else the check `verdict` is not passed,
the issue goes to Owner action and the owner merges, or labels the head `owner-approved`, which alone merges it. Only a rerun (attempt 2 or later) can pass on a head whose gates failed, so a first run starts no job
(the workflow's `if`).

A write that the issue's record needs (a comment, a move, the label) warns (`::warning::`) and goes on, as the shell did.
Standard library only (DECISIONS.md "Tooling").
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
# gh answers these with a failure that a new try can fix: GitHub's "Base branch was modified" and a 5xx
TRANSIENT = ("Base branch was modified", "status code: 502", "status code: 503", "status code: 504", "HTTP 502", "HTTP 503",
             "HTTP 504")
# gh's answer when GitHub could merge the pull request at once: auto-merge is refused, and the next try merges it (OWL-104,
# as `review_report.py` RETRY)
MERGES_NOW = re.compile(r"is in (clean|unstable|has_hooks) status", re.IGNORECASE)
# the states in which gh merges at once (a workflow file then fails for the app's missing permission): CLEAN,
# UNSTABLE (a check that is not required fails or waits; measured) and HAS_HOOKS. UNKNOWN follows a change and does not
IMMEDIATE = {"CLEAN", "UNSTABLE", "HAS_HOOKS"}
WORKFLOWS = ".github/workflows/"
# The state of an action of the owner on a pull request, and the labels of the two actions that this script writes (OWL-239:
# agents/README.md "The issue states"). ACTION_LABELS: each label of an action, and `merge`, the old one that part 3 of OWL-238 removes;
# the owner's rerun answers the wait, so each of them goes off.
OWNER_ACTION = "Owner action"
APPROVAL_LABEL = "owner-approval-needed"
RERUN_LABEL = "rerun-needed"
MERGE_LABEL = "merge-needed"  # an approved workflow change: the owner merges it on GitHub
WORKFLOW_WAIT = -1  # what `turn_on_auto_merge` returns when the pull request waits for the owner's merge of a workflow file: no failure
ACTION_LABELS = ("merge", APPROVAL_LABEL, "merge-needed", "patch-needed", RERUN_LABEL, "review-start-needed")


def run(cmd: list[str], stdin: str | None = None, merge_err: bool = False) -> subprocess.CompletedProcess[str]:
    """One call, with no stdin unless given. `merge_err` puts stderr into stdout, as the shell's `2>&1` does."""
    return subprocess.run(cmd, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT if merge_err else subprocess.PIPE, text=True, check=False)


def gh(*args: str, merge_err: bool = False) -> subprocess.CompletedProcess[str]:
    return run(["gh", *args], merge_err=merge_err)


def script(name: str, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    """One call of main's verdict.py or linear.py, which sit beside this script, from the working folder (verdict.py `owned`
    reads AGENTS.md there)."""
    return run([sys.executable, "-I", str(HERE / name), *args], stdin=stdin)


def say(text: str) -> None:
    print(text, flush=True)


def fail(done: subprocess.CompletedProcess[str]) -> int:
    """The code of a failed read, with gh's message on stderr."""
    print(done.stderr or "", file=sys.stderr, end="")
    return done.returncode


def files_of(text: str) -> list[dict[str, object]]:
    """The files API's objects, one a line (`--jq '.[]'`)."""
    return [item for item in (json.loads(line) for line in text.splitlines() if line.strip()) if isinstance(item, dict)]


def changes_a_workflow(files: list[dict[str, object]]) -> bool:
    """Whether a file of the pull request, or the name that it had before, is under .github/workflows/."""
    return any(str(file.get(key) or "").startswith(WORKFLOWS) for file in files for key in ("filename", "previous_filename"))


def held_by(repo: str, pr: str, reviews: str, env: Mapping[str, str]) -> tuple[dict[str, Any], str]:
    """What the approve waits for (main's verdict.py `merges`, the decision of `report` too) and the pull request's files, as
    the files API gave them. A failed read stops with gh's code."""
    listed = gh("api", f"repos/{repo}/pulls/{pr}/files?per_page=100", "--paginate", "--jq", ".[]")
    if listed.returncode:
        raise SystemExit(fail(listed))
    with tempfile.TemporaryDirectory() as folder:
        reviews_file = Path(folder, "reviews.jsonl")
        reviews_file.write_text(reviews)
        decided = script("verdict.py", "merges", str(HERE / "CODEOWNERS"), str(reviews_file), "--reviewer", env.get("REVIEWER", ""),
                         stdin=listed.stdout)
    if decided.returncode:
        raise SystemExit(fail(decided))
    return json.loads(decided.stdout), listed.stdout


def label_stands(env: Mapping[str, str], repo: str, pr: str) -> bool:
    """The owner's label lifts the guard on GitHub's facts only: see the docstring. OWNER and RUN_CREATED come from the
    `merge` step's environment; the `check` step has none, so it reads the runner's owner and the event's creation time."""
    since = env.get("RUN_CREATED", "")
    if not since and env.get("GITHUB_EVENT_PATH") and Path(env["GITHUB_EVENT_PATH"]).is_file():
        since = str(((json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text()).get("workflow_run")) or {}).get("created_at") or "")
    events = gh("api", f"repos/{repo}/issues/{pr}/events?per_page=100", "--paginate", "--jq", ".[]")
    if events.returncode:
        raise SystemExit(fail(events))
    with tempfile.TemporaryDirectory() as folder:
        events_file = Path(folder, "events.jsonl")
        events_file.write_text(events.stdout)
        labeled = script("verdict.py", "labeled", str(events_file), "--owner", env.get("OWNER") or env.get("GITHUB_REPOSITORY_OWNER", ""),
                         "--since", since)
    print(labeled.stderr, file=sys.stderr, end="")
    return not labeled.returncode and labeled.stdout.strip() == "true"


def check(env: Mapping[str, str]) -> int:
    """The check `verdict` from the approve, when the rerun passed on the head that the approve covers."""
    repo, head, branch = env["GITHUB_REPOSITORY"], env["HEAD"], env["BRANCH"]
    output = Path(env["GITHUB_OUTPUT"])
    with output.open("a") as out:
        out.write("pr=\n")
    found = gh("pr", "list", "-R", repo, "--head", branch, "--state", "open", "--json", "number,headRefOid,isCrossRepository",
               "--jq", f'.[] | select(.headRefOid == "{head}" and (.isCrossRepository | not)) | .number')  # never a fork's
    if found.returncode:
        return fail(found)
    pr = found.stdout.strip()
    if not pr:
        say(f"no open pull request has the head {head}: nothing to do")
        return 0
    reviews = gh("api", f"repos/{repo}/pulls/{pr}/reviews?per_page=100", "--paginate", "--jq", ".[]")
    if reviews.returncode:
        return fail(reviews)
    comments = gh("api", f"repos/{repo}/issues/{pr}/comments?per_page=100", "--paginate", "--jq", ".[]")
    if comments.returncode:
        return fail(comments)
    with tempfile.TemporaryDirectory() as folder:
        reviews_file, comments_file = Path(folder, "reviews.jsonl"), Path(folder, "comments.jsonl")
        reviews_file.write_text(reviews.stdout)
        comments_file.write_text(comments.stdout)
        rerun = script("verdict.py", "rerun", str(reviews_file), str(comments_file), "--reviewer", env["REVIEWER"],
                       "--updater", env["UPDATER"], "--head", head, "--gates", "success")
    print(rerun.stderr, file=sys.stderr, end="")
    if rerun.returncode:
        return rerun.returncode
    if not rerun.stdout.strip():
        say("no passing check from this rerun")
        return 0
    body = json.loads(rerun.stdout)
    decided, _ = held_by(repo, pr, reviews.stdout, env)
    held = [*decided["owned"], *(wait["file"] for wait in decided["waits"])]
    if held and not label_stands(env, repo, pr):  # the approve waits for the owner's label (OWL-168)
        guards = f" Its guard check did not pass for: {decided['text']}." if decided["text"] else ""
        body["conclusion"] = "failure"
        body["output"] = {"title": "Waits for the owner's label",
                          "summary": f"The gates passed on a rerun, but this head changes files that only the owner merges "
                                     f"({', '.join(held)}).{guards} The check passes when the owner adds the label owner-approved."}
    print(json.dumps(body))
    written = run(["gh", "api", f"repos/{repo}/check-runs", "--input", "-"], stdin=json.dumps(body))
    if written.returncode:
        return fail(written)
    with output.open("a") as out:
        out.write(f"pr={pr}\n")
    return 0


class Issue:
    """The issue of the pull request, which `say` comments on and moves. A merged or closed pull request moves no issue: its
    Linear state is Done, or the owner's close."""

    def __init__(self, env: Mapping[str, str], title: str) -> None:
        self.env, self.pr = env, env["PR"]
        found = script("linear.py", "key-from", env["BRANCH"], title)
        self.key = found.stdout.strip() if not found.returncode else ""

    def state(self) -> str:
        done = gh("pr", "view", self.pr, "-R", self.env["GITHUB_REPOSITORY"], "--json", "state", "--jq", ".state")
        return done.stdout.strip() if not done.returncode else ""

    def say(self, text: str, state: str) -> None:
        if not self.key or not self.env.get("LINEAR_API_KEY"):
            return
        ended = script("verdict.py", "ended", self.state(), "--pr", self.pr, "--key", self.key)
        if not ended.returncode:
            print(ended.stdout, end="")
            return
        with tempfile.TemporaryDirectory() as folder:
            body = Path(folder, "say.md")
            body.write_text(text + "\n")
            moved = script("linear.py", "comment", self.key, "--body-file", str(body)).returncode or \
                script("linear.py", "state", self.key, state).returncode
        if moved:
            say(f"::warning::the Linear comment or the move of {self.key} to {state} failed: move it by hand")


def add_label(repo: str, pr: str, name: str) -> None:
    if gh("api", "-X", "POST", f"repos/{repo}/issues/{pr}/labels", "-f", f"labels[]={name}").returncode:
        say(f"::warning::the label {name} could not be added: add it by hand")


def remove_action_labels(repo: str, pr: str) -> None:
    """The rerun is the owner's answer to the wait: each label of ACTION_LABELS goes off (a label that is not there is a 404 that nothing reads)."""
    for name in ACTION_LABELS:
        gh("api", "-X", "DELETE", f"repos/{repo}/issues/{pr}/labels/{name}")


def owners_wait(env: Mapping[str, str], issue: Issue, owned: list[str], waits: str = "") -> int:
    """A pull request that changes a code owner's file, or a guarded file whose guard check did not pass (`waits`, verdict.py
    `merges`' text), gets no auto-merge: the label owner-approval-needed, one comment, and the issue in Owner action. Auto-merge goes off
    first, when it is on."""
    repo, pr, head = env["GITHUB_REPOSITORY"], env["PR"], env["HEAD"]
    if issue.state() == "MERGED":
        say("::notice::the pull request changes a code owner's file and merged already: the issue keeps Linear's Done")
        return 0
    auto = gh("pr", "view", pr, "-R", repo, "--json", "autoMergeRequest", "--jq", ".autoMergeRequest != null")
    if auto.stdout.strip() == "true":
        off = gh("pr", "merge", pr, "-R", repo, "--disable-auto")
        if off.returncode:
            return fail(off)
    remove_action_labels(repo, pr)  # the rerun answered an earlier wait (a failed gate, a refused merge); this is a new one
    add_label(repo, pr, APPROVAL_LABEL)
    files = "\n".join(f"- {name}" for name in owned)
    start = f"The gates passed on a rerun at {head[:7]}, but the check verdict waits for the owner's label owner-approved."
    guards = f"Its guard check did not pass for these files: {waits}." if waits else ""
    if owned:
        text = (f"{start} PR #{pr} changes a file of CODEOWNERS, so it gets no auto-merge before the label: the owner adds the "
                f"label, or merges it on GitHub. Files:\n{files}" + (f"\n\n{guards}" if guards else ""))
    else:
        text = f"{start} {guards} The owner adds the label owner-approved, or merges it."
    issue.say(text, OWNER_ACTION)
    return 0


def workflow_file_waits(env: Mapping[str, str], issue: Issue, files: list[dict[str, object]]) -> bool:
    """A pull request that changes a workflow file and is clean already: gh would merge it at once as the app, and GitHub refuses
    that without the permission `workflows`. One comment says the owner merges it, the label `merge-needed` goes on and the issue
    goes to Owner action. With a check still pending, auto-merge goes on as always: GitHub's own later merge passes. Each try asks
    this first, so a retry never makes the app merge a workflow file."""
    repo, pr = env["GITHUB_REPOSITORY"], env["PR"]
    if not changes_a_workflow(files):
        return False
    status = gh("pr", "view", pr, "-R", repo, "--json", "mergeStateStatus", "--jq", ".mergeStateStatus")
    if status.returncode or status.stdout.strip() not in IMMEDIATE:
        return False
    note = gh("pr", "comment", pr, "-R", repo, "--body",
              "Ready to merge. It changes a workflow file, which the app cannot merge: the owner merges it on GitHub.")
    if note.returncode:
        raise SystemExit(fail(note))
    remove_action_labels(repo, pr)  # the rerun answered the wait that the pull request had; this is a new one
    add_label(repo, pr, MERGE_LABEL)
    issue.say(f"The gates passed on a rerun at {env['HEAD'][:7]}, but PR #{pr} changes a workflow file, which the app cannot merge: "
              "the owner merges it on GitHub, and the issue then goes to Done.", OWNER_ACTION)
    return True


def turn_on_auto_merge(env: Mapping[str, str], issue: Issue, files: list[dict[str, object]], tries: int, wait: float) -> int:
    """Up to `tries` tries: "Base branch was modified", "is in clean (unstable, has_hooks) status" and a 5xx answer try again,
    after a read of the pull request: auto-merge on, or a merge, ends the job with success (a 5xx answer can come after GitHub
    did the work). Any other refusal, and the last failed try: the label rerun-needed and the issue to Owner action with GitHub's
    last answer, and the job fails (OWL-109, as `report` does after OWL-104). The workflow-file test runs before each try."""
    repo, pr, head = env["GITHUB_REPOSITORY"], env["PR"], env["HEAD"]
    attempt = 1
    while True:
        if workflow_file_waits(env, issue, files):
            return WORKFLOW_WAIT
        answer = gh("pr", "merge", pr, "-R", repo, "--auto", "--merge", merge_err=True)
        if not answer.returncode:
            return 0
        text = answer.stdout.rstrip("\n")
        print(text)
        retry = MERGES_NOW.search(text) is not None or any(part in text for part in TRANSIENT)
        if retry:
            read = gh("pr", "view", pr, "-R", repo, "--json", "state,autoMergeRequest", "--jq",
                      'if .state == "MERGED" or .autoMergeRequest != null then "yes" else "no" end')
            if read.stdout.strip() == "yes" and not read.returncode:
                say("::notice::GitHub answered with an error, but the pull request has auto-merge on or merged already")
                return 0
        if retry and attempt < tries:
            attempt += 1
            time.sleep(wait)
            continue
        reason = (text.splitlines() or [""])[-1][:200]
        count = f"{attempt} {'try' if attempt == 1 else 'tries'}"
        say(f"::error::GitHub refused auto-merge after {count} ({reason}): the pull request waits on the owner")
        add_label(repo, pr, RERUN_LABEL)
        issue.say(f"The gates passed on a rerun at {head[:7]} and the check verdict passes again, but GitHub refused to turn "
                  f'on auto-merge after {count}. Its last answer: "{reason}" ("Base branch was modified" means that another pull '
                  'request merged at the same time; "is in clean status" and "is in unstable status" mean that GitHub could '
                  "merge the pull request at once, and the retries did not merge it; a 5xx status is GitHub's own failure; any "
                  "other answer is not tried again). Without auto-merge, nothing updates or merges "
                  f"the pull request. Run the failed job of verdict-rerun again (run {env.get('GITHUB_RUN_ID') or '?'}), "
                  "turn on auto-merge on GitHub, or merge the pull request on GitHub: the issue then goes to Done.", OWNER_ACTION)
        return 1


def merge(env: Mapping[str, str]) -> int:
    """Auto-merge, or Owner action for a code owner's file; the issue back to Approved."""
    repo, pr, head = env["GITHUB_REPOSITORY"], env["PR"], env["HEAD"]
    if not env.get("GH_TOKEN"):
        say("::warning::no implementer app token: turn on auto-merge by hand")
        return 0
    tries, wait = int(env.get("TRIES") or 5), float(env.get("WAIT") or 10)
    title = gh("pr", "view", pr, "-R", repo, "--json", "title", "--jq", ".title")
    issue = Issue(env, title.stdout.strip() if not title.returncode else "")
    reviews = gh("api", f"repos/{repo}/pulls/{pr}/reviews?per_page=100", "--paginate", "--jq", ".[]")
    if reviews.returncode:
        return fail(reviews)
    data, listed = held_by(repo, pr, reviews.stdout, env)  # a failed read stops with gh's code
    files = files_of(listed)
    held = [*data["owned"], *(wait["file"] for wait in data["waits"])]  # the owner's files, and the guard check's waits
    lift = bool(held) and label_stands(env, repo, pr)  # on GitHub's facts only: see the docstring
    if held and lift:
        say(f"::notice::the owner's label owner-approved: auto-merge also for these files ({','.join(held)})")
    if held and not lift:
        return owners_wait(env, issue, data["owned"], data["text"])
    # The issue goes to Approved before auto-merge, as `report` does: a pull request that can merge at once merges
    # within seconds, and Linear's Done must come after the move, never before it. A merged pull request keeps Done.
    if issue.state() != "MERGED":
        issue.say(f"The gates passed on a rerun at {head[:7]}, so the check verdict passes again with the same approve (no new "
                  "review). Auto-merge goes on next.", "Approved")
    code = turn_on_auto_merge(env, issue, files, tries, wait)
    if code == WORKFLOW_WAIT:
        return 0  # the pull request waits for the owner's merge, with its label
    if code:
        return code
    # auto-merge is on (or the pull request merged): the owner's rerun answered the wait, so the labels of the wait go off
    remove_action_labels(repo, pr)
    return 0


def main(argv: list[str]) -> int:
    if argv == ["check"]:
        return check(os.environ)
    if argv == ["merge"]:
        return merge(os.environ)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
