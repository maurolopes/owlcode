#!/usr/bin/env python3
"""The branch update, for the workflow branch-update.yml (agents/README.md "The loop" step 5): after each merge,
the next approved pull request that conflicts with main is found, and goes back to a person.

    python3 .github/branch_update.py query
        the GraphQL query that reads the open pull requests into main (for `gh api graphql -f query=...`)
    python3 .github/branch_update.py choose PULLS [--skip N ...] [--owner LOGIN]
        what to do, from the query's reply in the file PULLS: `update N SHA` (ask GitHub to merge main into pull request N,
        whose head is SHA, which GitHub refuses with a conflict: the workflow then reports it), `update N SHA escalated`
        when it waits for the owner's merge (the same request, and the word says that there is no auto-merge to turn off;
        the refusal takes the same path as any other), `update N SHA lost` for a ready pull request with no check
        `verdict` (see below: the same, and no label to remove either), `update N SHA answered` for a pull request that the owner
        answered (the label `decide` goes off), `pending N ...` (no pull request to update, but GitHub has
        not computed `mergeable` yet for the pull requests N of the queue: the workflow reads them again after a wait), or
        nothing
    python3 .github/branch_update.py refusal < REPLY
        what GitHub's refusal of an update says: `conflict` (main does not merge cleanly), `moved` (the head is no longer
        SHA: a push came first, and its own checks decide), or `other`
    python3 .github/branch_update.py update
        the job `update` (its logic moved here from the workflow, so a change of the rules needs no workflow
        patch): read the pull requests, pick one, ask GitHub to merge main into it and report a conflict. It reads
        GITHUB_REPOSITORY, GH_TOKEN, LINEAR_API_KEY, READS (reads of the pull requests at most, 6) and WAIT (seconds
        between two reads, 10), and calls `gh` and linear.py. Exit 0; gh's code when the read of the pull requests
        fails; 1 when GitHub refuses the update for a reason that this job does not know

Since the owner's call of 2026-11-02 the ruleset `main` does not need a branch that is up to date: pull requests
merge in parallel, and a pull request that is only behind main is left alone (an update would run the gates again and make
the merges serial). What still needs a person is a merge conflict: GitHub's auto-merge waits for ever on a conflicting
branch and nobody sees it. A pull request in the queue has its head in this repository (a fork's is left out: agents/README.md "Fork pull requests"),
is ready for review (not a draft), has auto-merge on (an approve that
is not a code owner's file: the review workflow's `report`), has no failed check (a failed check is the implementer's fix
round first), and its head has a successful check `verdict`. It is picked only when GitHub says its `mergeable`
is CONFLICTING. GitHub computes `mergeable` lazily after main moves, so a read a few seconds after a merge gives UNKNOWN:
with nothing to update, a queue pull request that reads UNKNOWN makes the choice `pending`, and the workflow reads the pull
requests again after a wait, up to a fixed number of reads (a run 4 s after a merge once read UNKNOWN as no conflict,
and the next run came only at the next merge, so a conflict waited with no sign). The oldest auto-merge goes first. After it, an approved pull request
that waits for the owner's action (a label of ACTION_LABELS, no auto-merge, a `verdict` that passed or failed only to wait for the owner's label, since it changes a
code owner's file) is checked the same way, the oldest first. Last comes a ready pull request whose head has no check
`verdict` at all (OWL-160; its gates never ran, so failed checks do not matter): GitHub runs no `pull_request` workflow for a pull request that conflicts with its base, so a
ready mark that came after a conflict gets no gates and no review, and nothing else sends it back. It is picked in
the order of its number, when `mergeable` is CONFLICTING; a pull request with the label `decide` waits on the owner and is left
out, unless the owner answered it: `owner-approved` newer than `decide` (OWL-235; GitHub starts no review while it
conflicts, so the label is never read). It is picked after the owner's merges and before the lost ones, and `decide` comes
off with the comment, as an action label does; the comment says that the owner adds `owner-approved` again after the merge of main,
since the label must be newer than the new head. The review watchdog starts this workflow for the case that no merge starts (`review_watchdog.py`). The pick is a request for GitHub's merge of main, which GitHub
refuses with a conflict: the workflow reports that refusal. A conflict takes the same path on either kind of pull request
(the owner's call, 2026-11-23): back to its session. The pick's word `escalated` is what tells the workflow that
the pull request has no auto-merge, so it removes the label instead. Standard
library only (DECISIONS.md "Tooling").

The workflow runs `update` from main's checkout, since the step holds the implementer app's token. The job warns
(`::warning::`) and goes on when a write fails, as it did as shell: a failed comment changes nothing else, so the next run
meets the conflict again and writes it. Failed gates on an approved head are no part of this workflow: gates_failed.py
reports them (OWL-30).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any, NamedTuple

QUERY = """query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: OPEN, baseRefName: "main", first: 100) {
      nodes {
        number
        isDraft
        isCrossRepository
        headRefOid
        comments(last: 100) { nodes { body } }
        mergeable
        labels(first: 20) { nodes { name } }
        timelineItems(last: 50, itemTypes: [LABELED_EVENT, UNLABELED_EVENT]) {
          nodes {
            ... on LabeledEvent { __typename createdAt label { name } actor { login } }
            ... on UnlabeledEvent { __typename createdAt label { name } actor { login } }
          }
        }
        autoMergeRequest { enabledAt }
        headRef { name }
        commits(last: 1) {
          nodes {
            commit {
              statusCheckRollup {
                contexts(first: 100) {
                  nodes {
                    ... on CheckRun { databaseId name status conclusion title checkSuite { databaseId app { slug } } }
                    ... on StatusContext { context state }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}"""

# what the head's checks say (checks): one still runs, or one failed
RUNNING = {"PENDING", "EXPECTED"}
FAILED = {"FAILURE", "ERROR"}
# the conclusions of a completed check run (GraphQL CheckConclusionState) that GitHub's rollup counts as a failure
FAILED_RUN = {"FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"}
# the conclusions of an older run of a check that a newer skipped run replaces (newest): they gave no result
REPLACEABLE = {"SKIPPED", "CANCELLED"}


def conflicting(pull: dict[str, Any]) -> bool:
    """Whether GitHub says that main does not merge cleanly into the pull request's branch (UNKNOWN: not computed yet)."""
    return pull.get("mergeable") == "CONFLICTING"


def contexts(pull: dict[str, Any]) -> list[dict[str, Any]]:
    """The head's check runs and commit statuses, as the query reads them."""
    nodes = (pull.get("commits") or {}).get("nodes") or []
    rollup = (nodes[-1].get("commit") or {}).get("statusCheckRollup") if nodes else None
    return [c for c in ((rollup or {}).get("contexts") or {}).get("nodes") or [] if c]


def app(run: dict[str, Any]) -> str | None:
    return ((run.get("checkSuite") or {}).get("app") or {}).get("slug")


def run_order(run: dict[str, Any]) -> tuple[int, int]:
    """The id of the run's check suite, then the run's own id (the same order as gates_failed.py and review_watchdog.py,
    OWL-258): a rerun keeps its old suite, so it does not hide a red label run of a newer suite. A run with no suite id
    orders by its run id alone."""
    suite = run.get("checkSuite")
    return (int(suite.get("databaseId") or 0) if isinstance(suite, dict) else 0, int(run.get("databaseId") or 0))


def newest(pull: dict[str, Any]) -> dict[tuple[str | None, str], dict[str, Any]]:
    """The newest run of each check of the head, by its app and its name. A workflow whose concurrency group
    cancels an older run leaves that run on the head beside the newer one: only the newer one counts. The newest run is the
    one in the newest check suite, then with the highest id (`run_order`): a rerun keeps its old suite; a queued run has no start time. A
    skipped run never replaces a run that ran: a workflow that runs on several events skips a job on the events it does not
    act on (the review workflow's `review` on a review event, measured), and that must not hide a failure. It
    replaces a cancelled run only: a cancelled run gave no result, and the gates' `python` and `web` on a docs-only
    pull request are a cancelled run, then a skipped one, when a reopen cancels the first run in their concurrency group."""
    runs: dict[tuple[str | None, str], dict[str, Any]] = {}
    for run in sorted((c for c in contexts(pull) if "name" in c), key=run_order):
        key = (app(run), run["name"])
        if key not in runs or run.get("conclusion") != "SKIPPED" or runs[key].get("conclusion") in REPLACEABLE:
            runs[key] = run
    return runs


def checks(pull: dict[str, Any]) -> str | None:
    """What the head's checks say: "FAILURE" when the newest run of a check failed or a commit status failed, "PENDING"
    when none failed and one still runs, "SUCCESS", or None when no check reported yet. Not the rollup's `state`: it counts
    every run, so a cancelled run that a newer one replaced made it FAILURE and held an approved pull request."""
    states = [s["state"] for s in contexts(pull) if "context" in s and s.get("state")]
    for run in newest(pull).values():
        if run.get("status") != "COMPLETED":
            states.append("PENDING")
        elif run.get("conclusion") in FAILED_RUN and not (run["name"] == "verdict" and held(run)):
            states.append("FAILURE")
        else:
            states.append("SUCCESS")
    if not states:
        return None
    if any(s in FAILED for s in states):
        return "FAILURE"
    if any(s in RUNNING for s in states):
        return "PENDING"
    return "SUCCESS"


# the title of the failed check `verdict` of an approve that waits for the owner's label (review_report.py `HELD_TITLE`, OWL-168)
HELD_TITLE = "Waits for the owner's label"


def held(run: dict[str, Any]) -> bool:
    """Whether a check run is the failed `verdict` of an approve that waits for the owner's label: the review approved the head."""
    return run.get("conclusion") == "FAILURE" and run.get("title") == HELD_TITLE


def approved(pull: dict[str, Any]) -> bool:
    """Whether the newest check `verdict` of the head passed, or failed only to wait for the owner's label (the review approved
    it: such a head waits in Owner action and a conflict on it goes back to its session). GraphQL hides a private app's name (the reviewer app's check
    reads `app: null`, measured 2026-10-28), so only GitHub Actions' checks are left out: a workflow job named `verdict`
    would write one, and the ruleset would not count it."""
    return any(name == "verdict" and slug != "github-actions" and (run.get("conclusion") == "SUCCESS" or held(run))
               for (slug, name), run in newest(pull).items())


def has_verdict(pull: dict[str, Any]) -> bool:
    """Whether the head has a check `verdict` in any state: a review ran, or runs. A workflow job's check of that name is
    no review's (see `approved`)."""
    return any(name == "verdict" and slug != "github-actions" for (slug, name) in newest(pull))


def conflict_words(head: str) -> str:
    """The first words of the conflict comment for one head (verdict.py's CONFLICT, then the head): one comment per head."""
    return f"The branch update found a merge conflict with main. Its head is {head}."


def reported(pull: dict[str, Any]) -> bool:
    """Whether a comment of the pull request holds the conflict words of its current head."""
    words = conflict_words(str(pull.get("headRefOid")))
    return any(words in str(c.get("body") or "") for c in ((pull.get("comments") or {}).get("nodes") or []) if c)


def labelled(pull: dict[str, Any], name: str) -> bool:
    return any(label.get("name") == name for label in ((pull.get("labels") or {}).get("nodes") or []))


# The six labels of an action of the owner on a pull request (DECISIONS.md "Two states wait on the owner"). A pull request with
# one of them waits for the owner.
ACTION_LABELS = ("owner-approval-needed", "merge-needed", "patch-needed", "rerun-needed", "review-start-needed", "move-issue-to-todo")


def escalated(pull: dict[str, Any]) -> bool:
    """Whether the pull request carries a label of ACTION_LABELS: it waits for the owner's action, so it has no
    auto-merge. A conflict on it goes back to its session as on any other pull request."""
    return any(labelled(pull, name) for name in ACTION_LABELS)


def answered(pull: dict[str, Any], owner: str = "") -> bool:
    """Whether the owner answered a pull request with the label `decide`: it has `owner-approved` too, and the last event of
    `owner-approved` is a `labeled` that is newer than the last `labeled` of `decide` (GitHub's timeline, as `verdict-rerun`
    reads the issue events). The newest `owner-approved` event must be the repository `owner`'s (as `verdict.py` `owner_label_stands`); an empty owner gives False.
    Such a pull request waits for the owner's merge, not for an answer (OWL-235). ISO times
    of one format compare as text."""
    if not (labelled(pull, "decide") and labelled(pull, "owner-approved")):
        return False
    last: dict[str, tuple[str, str, str]] = {}  # the label's newest event: (time, type, actor)
    for item in ((pull.get("timelineItems") or {}).get("nodes") or []):
        name = ((item or {}).get("label") or {}).get("name")
        if name in ("decide", "owner-approved") and (item.get("createdAt") or "") >= last.get(name, ("", "", ""))[0]:
            last[name] = (item.get("createdAt") or "", item.get("__typename") or "", str((item.get("actor") or {}).get("login") or ""))
    mine, theirs = last.get("owner-approved"), last.get("decide")
    return bool(owner) and mine is not None and mine[1] == "LabeledEvent" and mine[2].casefold() == owner.casefold() and (theirs is None or mine[0] > theirs[0])


def unknown(pull: dict[str, Any]) -> bool:
    """Whether GitHub has not computed `mergeable` yet (it does so lazily after the base moves)."""
    return pull.get("mergeable") == "UNKNOWN"


def choose(reply: dict[str, Any], skip: Collection[int] = (), owner: str = "") -> str:
    """`update N SHA`, `update N SHA escalated`, `update N SHA lost [auto|escalated]`, `update N SHA answered`, `pending N ...` or "" for the query's reply; `skip` holds
    the pull requests this run tried already. No word: auto-merge goes off. `escalated`: the label goes off
    (no auto-merge). `lost`: the pull request has no verdict; then `auto` or `escalated` say what goes off, none says nothing does.
    `answered`: the owner answered a `decide` with `owner-approved`: the label `decide` goes off, no auto-merge to turn off.
    A lost pull request that has its conflict comment and nothing to turn off is left out: one send-back per head."""
    pulls = [p for p in reply["data"]["repository"]["pullRequests"]["nodes"] if not p.get("isCrossRepository")]  # never a fork's

    def ready(p: dict[str, Any]) -> bool:
        return not p["isDraft"] and bool(p.get("headRef")) and checks(p) not in FAILED and approved(p) and p["number"] not in skip

    queue = [p for p in pulls if ready(p) and p.get("autoMergeRequest")]
    # the owner's actions: a label of ACTION_LABELS (a needs-decision or a round past the third carries `decide`, and has no
    # successful `verdict`)
    owners = [p for p in pulls if ready(p) and not p.get("autoMergeRequest") and escalated(p)]
    # the owner's answer to a `decide` (the label `owner-approved`, newer than `decide`): it waits for the owner's merge, so a
    # conflict sends it back too (OWL-235). GitHub starts no review for it while it conflicts, so the label is never read
    replied = [p for p in pulls if not p["isDraft"] and bool(p.get("headRef")) and p["number"] not in skip
               and not p.get("autoMergeRequest") and answered(p, owner)]
    # a ready pull request whose conflict came before its review: GitHub runs no workflow for it, so it has no gates, no
    # review and no check `verdict` (OWL-160). It waits for no merge, so a conflict sends it back too. `decide` waits on the owner
    lost = [p for p in pulls if not p["isDraft"] and bool(p.get("headRef")) and p["number"] not in skip and not has_verdict(p)
            and not labelled(p, "decide") and not (reported(p) and not p.get("autoMergeRequest") and not escalated(p))]
    stale = [p for p in queue if conflicting(p)]
    if stale:
        first = min(stale, key=lambda p: (p["autoMergeRequest"]["enabledAt"], p["number"]))
        return f"update {first['number']} {first['headRefOid']}"
    if mine := [p for p in owners if conflicting(p)]:
        first = min(mine, key=lambda p: p["number"])
        return f"update {first['number']} {first['headRefOid']} escalated"
    if mine := [p for p in replied if conflicting(p)]:
        first = min(mine, key=lambda p: p["number"])
        return f"update {first['number']} {first['headRefOid']} answered"
    if mine := [p for p in lost if conflicting(p)]:
        first = min(mine, key=lambda p: p["number"])
        off = "auto" if first.get("autoMergeRequest") else "escalated" if escalated(first) else ""  # what there is to turn off
        return f"update {first['number']} {first['headRefOid']} lost {off}".rstrip()
    if waiting := sorted(p["number"] for p in queue + owners + replied + lost if unknown(p)):
        return "pending " + " ".join(map(str, waiting))
    return ""


def refusal(reply: str) -> str:
    """The kind of a refused update, from gh's output (the error body and gh's own line). The texts measured 2026-10-28:
    "merge conflict between base and head" and "expected head sha didn’t match current head ref." (both HTTP 422)."""
    text = reply.lower()
    if "merge conflict" in text:
        return "conflict"
    if "expected head sha" in text:
        return "moved"
    return "other"


class Result(NamedTuple):
    code: int
    out: str
    err: str


def run(command: list[str]) -> Result:
    """Run a command and keep its stdout. Its stderr goes to the job's log at once, as it did in the shell (a failed write
    shows gh's or linear.py's own reason there); `Result.err` keeps a copy for the one reader that parses it (`refusal`)."""
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.stderr:
        print(done.stderr, file=sys.stderr, end="", flush=True)
    return Result(done.returncode, done.stdout, done.stderr)


def gh(*args: str) -> Result:
    """One call of the GitHub CLI, with the token of the environment."""
    return run(["gh", *args])


def linear(*args: str) -> Result:
    """One call of linear.py, which sits beside this script."""
    return run([sys.executable, "-I", str(Path(__file__).with_name("linear.py")), *args])


def say(text: str) -> None:
    print(text, flush=True)


def move_to_in_progress(branch: str, title: str, env: Mapping[str, str]) -> None:
    """The pull request's issue goes to In Progress, so an implementer takes it. A failed move only warns."""
    key = linear("key-from", branch, title).out.strip()
    if key and env.get("LINEAR_API_KEY"):
        if linear("state", key, "In Progress").code:
            say(f"::warning::the move of {key} to In Progress failed: move it by hand")


def view(repo: str, pr: str, field: str) -> str:
    """A field of a pull request, or "" when gh fails."""
    done = gh("pr", "view", pr, "-R", repo, "--json", field, "--jq", f".{field}")
    return done.out.strip() if not done.code else ""


def conflict(repo: str, pr: str, head: str, kind: Collection[str], env: Mapping[str, str]) -> bool:
    """A conflict goes back to the pull request's session, also when it waited for the owner's merge. The first
    words are verdict.py's CONFLICT, which the orchestrator reads as the conflict that sends the issue back to its session:
    the review counts its rounds again from them. One comment per head, matched on these words: the earlier
    comment of a pull request that waited for the owner's merge names the head too, and it must not hold the words that the
    orchestrator reads. A failed comment changes nothing else: the pull request keeps its label,
    or its auto-merge, and the issue its state, so the next run meets the conflict again and writes the comment. Returns
    whether the pull request has the comment: when it has not, the caller leaves it for the next run."""
    words = conflict_words(head)
    # `kind`: the pick's words after the head. A pull request of the queue has none; `lost` has no verdict yet
    lost, auto = "lost" in kind, "auto" in kind or not kind
    again = (" After the merge of main, the owner removes the label `owner-approved` and adds it again: it must be newer "
             "than the new head." if "answered" in kind else "")
    note = " Auto-merge is off until the next approve." if auto else ""
    # a lost pull request has no verdict: the rounds count from the earlier reviews, so no round is named
    after = ("the review runs as the rules of its rounds say" if lost or "answered" in kind else "the review runs again as round 1")
    comments = gh("api", f"repos/{repo}/issues/{pr}/comments?per_page=100", "--paginate", "--jq", ".[].body")
    if not comments.code and words in comments.out:
        say(f"::notice::PR #{pr}: the conflict on {head} has its comment already")
    else:
        body = (f"{words}{note} An implementer merges main into the branch, resolves the conflict, and marks the pull request "
                f'ready again: {after} (agents/implementer.md "When a review asks for changes").{again}')
        if gh("pr", "comment", pr, "-R", repo, "--body", body).code:
            say(f"::warning::PR #{pr}: the comment on the conflict failed")
            say(f"::notice::PR #{pr}: left as it is, for the next run to write the comment")
            return False
    # a failure from here on only warns: the next pull request still gets its update
    if "answered" in kind:
        # the label `decide` is the owner's wait: the pull request waits on its session now. The label `owner-approved` stays:
        # the owner adds it again after the merge of main, and it must be newer than the new head
        if gh("api", "-X", "DELETE", f"repos/{repo}/issues/{pr}/labels/decide").code:
            say(f"::warning::PR #{pr}: the label decide could not be removed: remove it by hand")
    elif "escalated" in kind:
        # the orchestrator reads the label as a wait on the owner, and the pull request waits on its session now: each label of
        # ACTION_LABELS that the pull request has goes off (each of them when the read of the labels fails: a label that is not
        # there is a 404 that only warns when the read worked)
        read = gh("api", f"repos/{repo}/issues/{pr}/labels?per_page=100", "--jq", ".[].name")
        found = [n for n in ACTION_LABELS if n in read.out.split()] if not read.code else list(ACTION_LABELS)
        for name in found:
            if gh("api", "-X", "DELETE", f"repos/{repo}/issues/{pr}/labels/{name}").code and not read.code:
                say(f"::warning::PR #{pr}: the label {name} could not be removed: remove it by hand")
    elif auto and gh("pr", "merge", pr, "-R", repo, "--disable-auto").code:
        say(f"::warning::PR #{pr}: auto-merge could not be turned off")
    move_to_in_progress(view(repo, pr, "headRefName"), view(repo, pr, "title"), env)
    return True


def update(env: Mapping[str, str]) -> int:
    """Pick the next pull request that conflicts with main, one per run, and report the conflict. GitHub computes
    `mergeable` lazily after main moves (UNKNOWN until then): a pick `pending` reads the pull requests again, WAIT seconds
    apart, READS times at most."""
    repo = env["GITHUB_REPOSITORY"]
    owner, name = repo.split("/", 1)  # the owner of the repository is the one whose label answers a `decide`
    limit, wait = int(env.get("READS") or 6), float(env.get("WAIT") or 10)
    skip: list[int] = []
    reads = 1
    while True:
        read = gh("api", "graphql", "-F", f"owner={owner}", "-F", f"name={name}", "-f", f"query={QUERY}")
        if read.code:
            return read.code
        pick = choose(json.loads(read.out), skip, owner)
        if pick.startswith("pending"):
            waiting = pick.removeprefix("pending ")
            if reads >= limit:
                say(f"::warning::GitHub has not computed mergeable after {reads} reads (pull requests {waiting}): the next run reads it again")
                return 0
            say(f"GitHub has not computed mergeable yet (pull requests {waiting}): read again in {env.get('WAIT') or 10} s")
            reads += 1
            sleep(wait)
            continue
        say(pick or "no pull request conflicts with main")
        if not pick:
            return 0
        _, pr, head, *rest = pick.split(" ")  # the words after the head: see `choose`
        done = gh("api", "-X", "PUT", f"repos/{repo}/pulls/{pr}/update-branch", "-f", f"expected_head_sha={head}")
        if not done.code:
            say(f"::notice::PR #{pr}: GitHub merges main into the branch")
            return 0
        reply = done.out + done.err
        print(done.out, end="")
        kind = refusal(reply)
        if kind == "conflict":
            if not conflict(repo, pr, head, rest, env):
                skip.append(int(pr))  # nothing else changed, so the pull request stays in the queue for the next run
                continue
        elif kind == "moved":
            say(f"::notice::PR #{pr}: a push came first; its own checks decide")
        else:
            say(f"::error::PR #{pr}: GitHub refused the branch update for a reason this job does not know (above)")
            return 1
        skip.append(int(pr))


def sleep(seconds: float) -> None:
    time.sleep(seconds)


def main(argv: list[str]) -> int:
    if argv[:1] == ["query"]:
        print(QUERY)
        return 0
    if argv == ["update"]:
        return update(os.environ)
    if argv[:1] == ["refusal"]:
        print(refusal(sys.stdin.read()))
        return 0
    if len(argv) >= 2 and argv[0] == "choose":
        rest = argv[2:]
        if len(rest) % 2 or any(flag not in ("--skip", "--owner") for flag in rest[::2]):
            print("usage: branch_update.py choose PULLS [--skip N ...] [--owner LOGIN]", file=sys.stderr)
            return 2
        owners = [v for f, v in zip(rest[::2], rest[1::2], strict=True) if f == "--owner"]
        print(choose(json.loads(Path(argv[1]).read_text()), {int(v) for f, v in zip(rest[::2], rest[1::2], strict=True) if f == "--skip"},
                     owners[-1] if owners else ""))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
