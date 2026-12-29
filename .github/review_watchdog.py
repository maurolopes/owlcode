#!/usr/bin/env python3
"""The review watchdog, for the workflow review-watchdog.yml (agents/README.md "The guards"): a pull request that is
ready for review, but whose head got no check `verdict`, waits for ever, since only the review workflow writes that check
and the ruleset `main` requires it. On its cron and on the end of each run of the gates and of the review, the watchdog finds such a pull request and starts its review again, or
says what it waits for.

    python3 .github/review_watchdog.py query
        the GraphQL query that reads the open pull requests into main (for `gh api graphql -f query=...`)
    python3 .github/review_watchdog.py failed-reviews PULLS RUNS
        the id of each review run whose jobs `choose` reads, one a line: the latest run of each open pull request, when it
        failed in attempt 1 (see "A report that failed" below), or in any attempt when the head has a failed check `verdict` and
        no passed one (see "A review that failed"); also a run that passed, when that check says that the model ended its turn with no review (OWL-191, OWL-192)
    python3 .github/review_watchdog.py choose PULLS RUNS --now TIME --owner LOGIN --bot LOGIN [--jobs JOBS]
        what to do, one JSON object a line, from the query's reply in the file PULLS and the review workflow's latest runs
        in RUNS (the runs API's reply): {"pr": N, "head": SHA, "action": ACTION, "marker": TEXT, "run": ID}, ACTION one of
        `approve-note`, `conflict`, `dispatch`, `second-miss`, `rerun-report`, `report-miss`, `redispatch`, `review-miss` (`run`: the
        review run, for `rerun-report` only; `try` and `comment`: the count of this try and the id of the comment to edit, 0
        for none, for `redispatch` only). JOBS maps the id of each run that `failed-reviews` printed to the jobs API's reply for it.
        MARKER goes into the comment, so the next run repeats nothing
    python3 .github/review_watchdog.py stalled-gates PULLS GATES --now TIME
        the id of each `gates` run to check for a failure at startup, one a line, from the query's reply in PULLS and the
        gates workflow's latest `pull_request` runs in GATES (the runs API's reply): see "Gates that never started" below
    python3 .github/review_watchdog.py watch
        the step "Start a lost review again, or say what the pull request waits for" of the workflow (its logic
        moved here from the workflow, so a change of the rules needs no workflow patch): read the pull requests and the
        review runs, `choose`, then comment and start each review or rerun each report. It reads GITHUB_REPOSITORY,
        GH_TOKEN (the reviewer app's: the comments and the pull requests), DISPATCH (GitHub Actions' token: the runs, the
        jobs, the dispatch and the rerun), OWNER, MAIN (the default branch), REVIEWER and, optional, GATES_WORKFLOW and GATES_CHECKS, and writes pulls.json in the
        working folder for `rerun-gates`. After these it makes the pass "A missing required check" below (it also reads the
        ruleset and the runs of `gates` and `leak`, with DISPATCH, and may put the label `recheck` on a pull request with
        GH_TOKEN) and the pass "Auto-merge that did not fire" (it reads the ruleset with DISPATCH and a pull request's files with
        GH_TOKEN, and runs `gh pr merge` with MERGER, the implementer app's token, optional). Exit 0; gh's code when a read of the
        pull requests or of the runs fails
    python3 .github/review_watchdog.py rerun-gates
        the step "Rerun the gates that GitHub failed at startup": `stalled-gates` on pulls.json, then the rerun of each
        run that has no job. It reads GITHUB_REPOSITORY, GH_TOKEN (GitHub Actions' token) and GATES_WORKFLOW (optional: the
        gates' workflow file, default `gates.yml`). Exit 0; gh's code when a
        read of the runs fails

A pull request is a candidate when its head is in this repository (a fork's pull request is never read: agents/README.md
"Fork pull requests"), it is not a draft, its head has no check `verdict` (the review's `start` writes one,
"Under review", as soon as it runs), no run of "Claude Code Review" for it is queued or running, and its last ready mark,
or the push of its head, is 15 minutes old or more (WAIT). Then, in this order:

0. The pull request conflicts with main (`mergeable` is CONFLICTING): GitHub runs no workflow for it, so no review can
   start. One comment, once per head (`conflict`), and the workflow `branch-update` starts by `workflow_dispatch`: its
   `choose` picks a ready pull request with a conflict and no check `verdict` and sends it back to its session
   (OWL-160). A ready mark that comes after main's last merge starts no `branch-update` run, so only this pass sees the
   pull request. No `approve-note`, no `dispatch`, and nothing for the label `decide` (it waits on the owner).
1. The repository owner approved the head on GitHub, and the label `owner-approved` is not there: GitHub's Approve is not
   the owner's Approved here (the owner's answer, 2026-11-04: the label stays the one signal). One
   comment, once per head (`approve-note`). The watchdog never adds the label.
2. The label `decide` and no such approve: nothing. The pull request waits on the owner, as it should (a round past the
   third gets `decide` and no review: DECISIONS.md "Two states wait on the owner"). A label of an action of the owner does not stop
   step 3 (OWL-163): a ready pull request with no check `verdict` waits for a review that never started (a second ready
   mark that started none, a workflow patch applied on a head with no run), and a workflow patch waits in draft.
3. Else the review is started again by `workflow_dispatch` with `pr`, as the review workflow's `carry` does, at most once
   per head (`dispatch`). When that run left no check either, WAIT after its comment, one comment for the owner
   (`second-miss`), once per head, and no more dispatches.

A second pass. A pass that starts on the end of a run (`GITHUB_EVENT_NAME` is `workflow_run`) comes before the waits
for that head pass, and the cron comes hours later in a quiet repository (OWL-148: the owner's call, 2026-12-06).
So after its own pass, `watch` asks `choose` the same question for each later minute, up to WAIT (up to RETRY_EVERY for a
`redispatch`, the next try of a review that failed: OWL-155, the owner's call, 2026-12-07), and takes the first minute that
brings an action that is new (`review_wait`). When there is one, it sleeps that long and makes one more
pass: it reads everything again, so what the first pass wrote is in its state. A normal head has its check "Under
review" or its verdict, so most passes sleep 0. `rerun-gates` does the same for a `gates` run that failed less than
RETRY_WAIT ago and has no job (`gates_wait`). The cron passes never sleep. The workflow's `timeout-minutes` covers both
sleeps (RETRY_EVERY at most, then RETRY_WAIT). The pass for missing checks never sleeps and is no part of `review_wait`. The concurrency group keeps one pass at a time: a start during a sleep waits as the one pending run, and
that run reads every pull request.

A report that failed. The review can post its approve or its request for changes and then fail in its job
`report`, which completes the check: on 2026-11-16 that job of a review failed in its checkout,
the head kept the check "Under review" in progress, and the pull request waited 4.7 hours with nobody told. So before the
steps above: when the reviewer app (BOT) approved or requested changes on the head REPORT_WAIT or more ago, the head has
no completed check `verdict`, and no review run for the pull request is queued or running, the watchdog reads the
pull request's latest review run. When that run failed in attempt 1 and its job `report` failed, the failed jobs of that
run are run again (`rerun-report`), once per head, only when no other job failed: `gh run rerun --failed` reruns every
failed job, and a second job `review` would be a second review and a new round. Otherwise (attempt 2 or more, no such run
in RUNS, a run in which another job failed too, or a rerun that still did not start REPORT_WAIT after its comment), one
comment for the owner (`report-miss`), once per head. Without the jobs of such a run (their read failed), the watchdog waits for the next pass.

Each head's state is in the comments the watchdog wrote (BOT's: the reviewer app's, with a MARKER for the head): no other
store. A run of the
review workflow that names no pull request (a run by hand before the workflow had a run-name) holds every dispatch of this run:
it may be one of these pull requests' reviews, and a second review would count a round.

A review that failed. The review can fail in its job `review` with no verdict, as at the model's usage limit: on 2026-12-06
two reviews did, the job `report` wrote a failed check `verdict`, and the pull request waited, since a rerun of the failed
jobs does not run `report` and the steps above need a head with no check. So a head that has a failed check `verdict` (and
no passed one) and no review of BOT with a verdict, whose latest review run failed with the job `review` not passed
(failed, skipped because the job `start` failed, or absent after a startup failure), in any attempt, is a candidate when
the pull request is ready, has no label of OWNER_WAITS and no review runs for it.
The review is started again by `workflow_dispatch` with `pr` (`redispatch`), at most once in RETRY_EVERY (30 minutes) and
at most MAX_TRIES (10) times per head: 5 hours, one usage-limit window. The count does not change the review's round: no
verdict was posted. The tries have one comment, which the watchdog edits at each try: its marker holds the head, the count
and the time of the last try. After the 10th try that failed too, one comment for the owner (`review-miss`), once per head,
and no more starts. Without the jobs of the latest run (their read failed), the watchdog waits for the next pass.
The same holds for a review that ended with no review (OWL-191): on 2026-12-09 the run and its job `review` passed, the
model posted nothing, and the job `report` wrote a failed check `verdict` with the title "No verdict". A head whose latest
review run completed, with the conclusion `success` too, and whose failed check has that title and the summary of a model that ended its turn (not the summary of a round past the third,
which GitHub skips), is a failed try: the job
`review` passing does not matter. The limits stay (RETRY_EVERY, MAX_TRIES, the one `review-miss`, no new round).

Gates that never started. GitHub can fail a run at startup: conclusion `failure`, zero jobs. The workflow
gates-retry reruns such a run, but on 2026-11-09 it failed at startup in the same second, and the pull request waited two
hours. So each pass also takes the latest full `gates` run of each open pull request's head (a label run, titled with LABEL_RUN, never counts: it has jobs): when it completed as a failure in
attempt 1, RETRY_WAIT or more ago (gates-retry had its turn), its id is printed. `rerun-gates` reads that run's jobs and
reruns the whole run only when it has none: a run with a failed gate keeps its jobs and stays red. A rerun is attempt 2,
so it happens once. Only a current head counts: the rerun of an outdated head would cancel the gates of the new one, which
share its concurrency group. A run is left out when a newer full `gates` run of the same pull request exists (a head pushed during a
sleep), and `watch` removes pulls.json before its second read, so a failed read leaves no old heads.

A missing required check (OWL-164). A GitHub Actions outage (2026-12-07) left an approved pull request with auto-merge on
blocked for about 5 hours: the check `python` came only from a `workflow_dispatch` run, which the pull request does not
count, a run of `leak` stayed queued, and a failed run could not be rerun. So `watch` makes one more pass, for each pull
request that is not a draft, whose head has a passed check `verdict` and auto-merge on, that has no label of OWNER_WAITS, and that GitHub holds BLOCKED for RECHECK_WAIT (30 minutes) or more after the later of the verdict and the turn on
of auto-merge. It reads the required checks of the default branch (the rules API) and takes those that the pull request's
own check rollup lacks, or has not done (not completed, cancelled or stale), and that a workflow of RECHECK_WORKFLOWS
writes (`leak`: `leak.yml`; `python` and each check of GATES_CHECKS, default `python web`: GATES_WORKFLOW, default `gates.yml`; a red check is no miss: `gates-failed` has it). A pull request that no
check misses gets nothing, and so does one whose `leak`, `python` or another check of GATES_CHECKS ended red (the newest check run of that name: the
label would run the red gate again, and a rerun is the owner's: agents/README.md "Review rounds"), and so does one whose gate check has a rerun in progress after a red
run, whatever its age, and one whose missing check has a run in progress that began less than RECHECK_WAIT ago, or that is a rerun
(`run_attempt` above 1), whatever its age (a rerun by the owner or by `gates-retry`: the label's run would cancel it; a rerun
stuck in the queue gets no label and no comment, and the owner sees it in the Actions tab). A skipped run (all its jobs skipped) is no newest run: it holds no check. Else, in the order of the tries (at most RECHECK_TRIES per head, one comment that the watchdog
edits, as `redispatch` does, with the count and the time in its marker):

1. When the newest `pull_request` run of each missing check's workflow for the head failed in attempt 1 (`failure` or
   `startup_failure`), GitHub Actions' token reruns those runs.
2. Else, or when GitHub refused a rerun, the reviewer app's token puts the label `recheck` on the pull request and takes it
   off at once: `gates.yml` and `leak.yml` start on `pull_request` type `labeled`. A product's gates
   run in full for `recheck` only: a run for another label copies the head's last full result with `gates_mirror.py` (OWL-176;
   the loop's own `gates.yml` does the same since OWL-177), and a gate job never skips as a whole. So a label of an
   agent can rerun a gate (`recheck`): `gates_failed.py` turns off the auto-merge of an
   approved head whose gate failed, and only the owner's rerun merges it (the owner's call, 2026-12-08). An app's label
   starts workflows where GitHub Actions' own token does not. The watchdog adds this label only (it never adds
   `owner-approved`). The review workflow starts nothing for it (`start` runs for the label `owner-approved` only).
3. RECHECK_WAIT later, a head that still misses a check gets the second try, and RECHECK_WAIT after that, one comment for the
   owner (`recheck-miss`), once per head, and no more tries.

Auto-merge that did not fire (OWL-180). On 2026-12-09 an approved pull request with auto-merge on did not merge for an hour:
its check `verdict` and its last required check had passed, GitHub reported no incident, and the owner merged it by hand.
The pass above needs a missing or a not done check, and here none was. So `watch` makes one more pass, for each pull request
that is not a draft, has no label of OWNER_WAITS, whose head has a passed check `verdict` and auto-merge on, whose
required checks (the rules API, as the pass above reads them) all passed, and that is not merged STUCK_WAIT (30 minutes) or more
after the latest of the verdict, the turn on of auto-merge and the last required check. A pull request that changes a workflow
file is left out: gh cannot merge it as the app (`review_report.py` writes its comment). For each such pull request the log
holds one line with its number, its head and its `mergeStateStatus`. Then, once per head:

1. In a state of MERGES_AT_ONCE (CLEAN, UNSTABLE, HAS_HOOKS), MERGER runs `gh pr merge --auto --merge` again: gh merges at once in
   these states (`review_report.py`). The comment that records the try (`merge-try`) comes after it. A refusal that MERGE_RETRY
   lists (`review_report.py` RETRY) is counted in one comment per head, and the next pass tries again: a head gets at most
   MERGE_RETRY_TRIES (3) tries in all; after the third refusal, or after any other refusal, the next pass writes the comment for the owner (`merge-miss`).
2. Else (BLOCKED, BEHIND, DIRTY, UNKNOWN), or when the head was tried already and is still open WAIT (15 minutes) after the try's
   comment, one comment for the owner (`merge-miss`) with the state, and no more. The same comment says that no token was there
   when MERGER is not set (the pass then tries no merge).

The pass writes no label, makes no merge of main and no commit, and never sleeps: it is no part of `review_wait`. It reads the
pull request's state in the same GraphQL answer as the other passes.

No merge of main and no empty commit: both change the rules of an approve (AGENTS.md "An approve is final"). Standard
library only (DECISIONS.md "Tooling").
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

QUERY = """query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: OPEN, baseRefName: "main", first: 100) {
      nodes {
        number
        isDraft
        isCrossRepository
        createdAt
        headRefOid
        mergeable
        mergeStateStatus
        autoMergeRequest { enabledAt }
        labels(first: 20) { nodes { name } }
        reviews(last: 50) { nodes { author { login } state submittedAt commit { oid } } }
        comments(last: 100) { nodes { databaseId author { login } body createdAt } }
        timelineItems(last: 20, itemTypes: [READY_FOR_REVIEW_EVENT]) { nodes { ... on ReadyForReviewEvent { createdAt } } }
        headRef {
          target {
            ... on Commit {
              oid
              committedDate
              checkSuites(first: 50) {
                nodes { createdAt checkRuns(first: 10, filterBy: {checkName: "verdict"}) { nodes { name status conclusion title summary completedAt } } }
              }
            }
          }
        }
        commits(last: 1) {
          nodes {
            commit {
              oid
              statusCheckRollup {
                contexts(first: 100) { nodes { ... on CheckRun { databaseId checkSuite { databaseId } name status conclusion completedAt } ... on StatusContext { context state createdAt } } }
              }
            }
          }
        }
      }
    }
  }
}"""

WAIT = timedelta(minutes=15)
REPORT_WAIT = timedelta(minutes=10)  # the job `report` ends within a few minutes of the review's verdict
LABEL_RUN = "gates label run: "  # gates_mirror.py's LABEL_RUN (a test holds them equal): the title of a label run
RETRY_WAIT = timedelta(minutes=5)  # gates-retry starts within a minute of the failure
FAILED = {"failure", "startup_failure"}
PASSED = {"success", "skipped"}  # the other jobs of a review run whose failed `report` alone may run again
OWNER_LABEL = "owner-approved"
# the labels of the states Owner action (the six labels of an action) and Decide: the pull request waits on the owner
OWNER_WAITS = ("owner-approval-needed", "merge-needed", "patch-needed", "rerun-needed", "review-start-needed", "move-issue-to-todo", "decide")
VERDICTS = {"APPROVED", "CHANGES_REQUESTED"}  # the reviewer app's reviews that carry a verdict (it also comments)
DONE = "completed"
# a run by hand names its pull request in its title (the review workflow's run-name)
TITLE_PR = re.compile(r"\bPR #(\d+),")
MARKER = "<!-- review-watchdog:{action}:{head} -->"
# the one comment that counts the tries of a head's `redispatch`: the marker holds the count and the time of the last try
REDISPATCH = "<!-- review-watchdog:redispatch:{head}:{count}:{time} -->"
REDISPATCH_FIND = r"<!-- review-watchdog:redispatch:{head}:(\d+):(\S+) -->"
RETRY_EVERY = timedelta(minutes=30)  # between two tries for one head
MAX_TRIES = 10  # 5 hours: one usage-limit window
# a missing required check (OWL-164): the label that starts `gates` and `leak` on a pull request event, and the check each runs
RECHECK = "recheck"
RECHECK_WORKFLOWS = {"python": "gates.yml", "leak": "leak.yml"}
GATES_DEFAULT = "python web"  # the default of GATES_CHECKS, as `gates_failed.py` reads it
RECHECK_WAIT = timedelta(minutes=30)  # a blocked head waits this long before a try, and between two tries
RECHECK_TRIES = 2
RECHECK_PASSED = {"success", "neutral", "skipped"}  # the conclusions of a check that passed
UNCOUNTED = {"cancelled", "stale"}  # conclusions of a check that is neither a pass nor a failure: GitHub waits for another run
STATUS_DONE = {"SUCCESS", "FAILURE", "ERROR"}  # a commit status that is no longer pending
# one comment per head, edited at each try: its marker holds the count and the time of the last try, as REDISPATCH does
RECHECK_MARKER = "<!-- review-watchdog:recheck:{head}:{count}:{time} -->"
RECHECK_FIND = r"<!-- review-watchdog:recheck:{head}:(\d+):(\S+) -->"
# auto-merge that did not fire (OWL-180): an approved head whose required checks all passed waits this long for GitHub's merge
STUCK_WAIT = timedelta(minutes=30)
MERGES_AT_ONCE = ("CLEAN", "UNSTABLE", "HAS_HOOKS")  # the states in which `gh pr merge --auto` merges at once (review_report.py)
# gh's refusals that a new try can fix (review_report.py RETRY): the next pass tries again, and the refusal is counted per head (MERGE_RETRY_MARKER, MERGE_RETRY_TRIES)
MERGE_RETRY = re.compile(r"Base branch was modified|is in (clean|unstable|has_hooks) status|status code: 50[234]|HTTP 50[234]",
                         re.IGNORECASE)
# one comment per head, edited at each retried refusal: its marker holds the count and the time of the last one, as RECHECK_MARKER does
MERGE_RETRY_MARKER = "<!-- review-watchdog:merge-retry:{head}:{count}:{time} -->"
MERGE_RETRY_FIND = r"<!-- review-watchdog:merge-retry:{head}:(\d+):(\S+) -->"
MERGE_RETRY_TRIES = 3  # retried refusals of one head before the comment for the owner (`merge-miss`)
WORKFLOWS = ".github/workflows/"  # gh cannot merge a pull request that changes a file here as the implementer app


def when(text: object) -> datetime | None:
    """An ISO 8601 time of the API, or None."""
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def nodes(value: object) -> list[dict[str, Any]]:
    """The `nodes` of a GraphQL connection, or []."""
    found = value.get("nodes") if isinstance(value, Mapping) else None
    return [n for n in found if isinstance(n, dict)] if isinstance(found, list) else []


def head_commit(pull: Mapping[str, Any]) -> dict[str, Any]:
    """The head branch's commit, read from the branch itself (a review finding: the last of a pull request's commits by
    date need not be its head). {} when the branch is gone or has moved past `headRefOid` since: the next run reads it."""
    ref = pull.get("headRef")
    commit = ref.get("target") if isinstance(ref, Mapping) else None
    if not isinstance(commit, dict) or commit.get("oid") != pull.get("headRefOid"):
        return {}
    return commit


def has_verdict(pull: Mapping[str, Any]) -> bool:
    """Whether the head has a check `verdict`, whatever its state: a review ran, or runs."""
    return any(nodes(suite.get("checkRuns")) for suite in nodes(head_commit(pull).get("checkSuites")))


def verdict_done(pull: Mapping[str, Any]) -> bool:
    """Whether the head has a completed check `verdict`: the job `report` wrote it (an "Under review" stays in progress)."""
    return any(str(run.get("status")).upper() == "COMPLETED"
               for suite in nodes(head_commit(pull).get("checkSuites")) for run in nodes(suite.get("checkRuns")))


def verdict_conclusions(pull: Mapping[str, Any]) -> set[str]:
    """The conclusions of the head's completed checks `verdict`, in lower case."""
    return {str(run.get("conclusion")).lower() for suite in nodes(head_commit(pull).get("checkSuites"))
            for run in nodes(suite.get("checkRuns")) if str(run.get("status")).upper() == "COMPLETED"}


NO_VERDICT_TITLE = "No verdict"  # the title that `verdict.py check_body` gives a check when the review posted no review
# The start of the summary that `verdict.py` gives that check when the model step ran and ended with no review
# (`NO_VERDICT["success"]`). The title is the same for a skipped model step (a round past the third), which is no try.
NO_VERDICT_MODEL_ENDED = "The model ended its turn with no review."


def ended_without_verdict(pull: Mapping[str, Any]) -> bool:
    """Whether a completed check `verdict` of the head has the title "No verdict" and the summary of a model that ended its
    turn with no review. A skipped model step (a round past the third) has the same title and another summary: it is no try."""
    return any(str(run.get("status")).upper() == "COMPLETED" and run.get("title") == NO_VERDICT_TITLE
               and str(run.get("summary") or "").startswith(NO_VERDICT_MODEL_ENDED)
               for suite in nodes(head_commit(pull).get("checkSuites")) for run in nodes(suite.get("checkRuns")))


def started(pull: Mapping[str, Any]) -> datetime | None:
    """The latest of the pull request's last ready mark (its opening when it opened ready) and the push of its head (the
    first check suite of the head, else the commit's own date)."""
    commit = head_commit(pull)
    pushed = [t for suite in nodes(commit.get("checkSuites")) if (t := when(suite.get("createdAt")))]
    marks = [t for item in nodes(pull.get("timelineItems")) if (t := when(item.get("createdAt")))]
    times = [min(pushed) if pushed else when(commit.get("committedDate")), max(marks) if marks else when(pull.get("createdAt"))]
    known = [t for t in times if t is not None]
    return max(known) if known else None


def run_numbers(run: Mapping[str, Any]) -> set[int]:
    """The pull requests that a review run is for: GitHub's list, or the number in the run's title (a run by hand)."""
    found = {int(p["number"]) for p in run.get("pull_requests") or [] if isinstance(p, Mapping) and "number" in p}
    if (title := TITLE_PR.search(str(run.get("display_title") or ""))) is not None:
        found.add(int(title.group(1)))
    return found


def latest_run(number: int, runs: Iterable[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The newest review run for the pull request, or None."""
    mine = [run for run in runs if number in run_numbers(run)]
    return max(mine, key=lambda run: int(run.get("id") or 0)) if mine else None


def failed_first(run: Mapping[str, Any] | None) -> bool:
    """Whether a review run completed as a failure in its first attempt: its failed jobs may run again once."""
    return (run is not None and run.get("status") == DONE and run.get("conclusion") in FAILED
            and int(run.get("run_attempt") or 0) == 1)


def reviewing(runs: Iterable[Mapping[str, Any]]) -> tuple[set[int], bool]:
    """The pull requests that a queued or running review is for, and whether a running one names none."""
    numbers: set[int] = set()
    unknown = False
    for run in runs:
        if run.get("status") == DONE:
            continue
        found = run_numbers(run)
        numbers |= found
        unknown = unknown or not found
    return numbers, unknown


def bare(login: object) -> str:
    """A login without the `[bot]` that REST adds to an app's login and GraphQL leaves out."""
    return str(login or "").removesuffix("[bot]")


def marked(pull: Mapping[str, Any], bot: str, action: str, head: str) -> datetime | None:
    """The time of the bot's comment with the marker of `action` for `head`, or None."""
    marker = MARKER.format(action=action, head=head)
    for comment in nodes(pull.get("comments")):
        if bare((comment.get("author") or {}).get("login")) == bare(bot) and marker in str(comment.get("body") or ""):
            return when(comment.get("createdAt")) or datetime.min.replace(tzinfo=UTC)
    return None


def report_action(pull: Mapping[str, Any], run: Mapping[str, Any] | None, jobs: Mapping[str, Any], now: datetime,
                  bot: str) -> str | None:
    """`rerun-report`, `report-miss` or None for a head whose review gave its verdict but whose job `report` did not write
    the check ("A report that failed" in the module's docstring). The caller checked that no review run is busy."""
    head = str(pull.get("headRefOid") or "")
    reviewed = [t for r in nodes(pull.get("reviews"))
                if bare((r.get("author") or {}).get("login")) == bare(bot) and r.get("state") in VERDICTS
                and (r.get("commit") or {}).get("oid") == head and (t := when(r.get("submittedAt")))]
    if not reviewed or verdict_done(pull) or now - max(reviewed) < REPORT_WAIT:
        return None
    if run is not None and failed_first(run):
        found = jobs.get(str(run.get("id")))
        if not isinstance(found, Mapping):
            return None  # its jobs were not read: the next pass decides
        ended = {str(job.get("name")): job.get("conclusion") for job in found.get("jobs") or [] if isinstance(job, Mapping)}
        # only `report` failed: `gh run rerun --failed` reruns every failed job, and a second `review` is a second review
        if ended.get("report") in FAILED and all(c in PASSED for name, c in ended.items() if name != "report"):
            rerun = marked(pull, bot, "rerun-report", head)
            if rerun is None:
                return "rerun-report"
            if now - rerun < REPORT_WAIT:
                return None  # the rerun may still start
            # the rerun never started (its call failed): the run is still a failed attempt 1, so the owner is told
    return "report-miss" if marked(pull, bot, "report-miss", head) is None else None


def retries(pull: Mapping[str, Any], bot: str, head: str, pattern: str = REDISPATCH_FIND) -> tuple[int, datetime, int]:
    """The tries of `redispatch` (or of `recheck`, with its `pattern`) for `head`: their count, the time of the last one and
    the id of the comment that holds them (0 when there is none)."""
    find = re.compile(pattern.format(head=re.escape(head)))
    for comment in nodes(pull.get("comments")):
        if bare((comment.get("author") or {}).get("login")) == bare(bot) and (m := find.search(str(comment.get("body") or ""))):
            return int(m.group(1)), when(m.group(2)) or datetime.min.replace(tzinfo=UTC), int(comment.get("databaseId") or 0)
    return 0, datetime.min.replace(tzinfo=UTC), 0


def retry_action(pull: Mapping[str, Any], run: Mapping[str, Any] | None, jobs: Mapping[str, Any], now: datetime, bot: str,
                 unknown: bool) -> str | None:
    """`redispatch`, `review-miss` or None for a head whose latest review run failed with its job `review` not passed, or ended with
    the check "No verdict" of a model that ended its turn (OWL-192), and no verdict ("A review that failed" in the module's docstring). The caller checked that the pull request is ready and no review run is busy."""
    head = str(pull.get("headRefOid") or "")
    done = verdict_conclusions(pull)
    labels = {str(n.get("name")) for n in nodes(pull.get("labels"))}
    # a run that passed is a try too when its check says "No verdict" and that the model ended its turn (OWL-191, OWL-192): the model ended with no review
    silent = ended_without_verdict(pull)
    if (unknown or "failure" not in done or "success" in done or labels & set(OWNER_WAITS) or run is None
            or run.get("status") != DONE or (run.get("conclusion") not in FAILED and not (silent and run.get("conclusion") == "success"))):
        return None
    if any(bare((r.get("author") or {}).get("login")) == bare(bot) and r.get("state") in VERDICTS
           and (r.get("commit") or {}).get("oid") == head for r in nodes(pull.get("reviews"))):
        return None  # the review gave its verdict: "A report that failed" covers the rest
    found = jobs.get(str(run.get("id")))
    if not isinstance(found, Mapping):
        return None  # its jobs were not read: the next pass decides
    # a failed run whose job `review` did not pass is a failed try: also when `start` failed (`review` skipped) or GitHub
    # failed the run at startup (no job)
    if not silent and next((j.get("conclusion") for j in found.get("jobs") or [] if isinstance(j, Mapping)
                            and j.get("name") == "review"), None) == "success":
        return None
    count, last, _ = retries(pull, bot, head)
    if count >= MAX_TRIES:
        return "review-miss" if marked(pull, bot, "review-miss", head) is None else None
    return "redispatch" if now - last >= RETRY_EVERY else None


def action_for(pull: Mapping[str, Any], busy: set[int], unknown: bool, now: datetime, owner: str, bot: str,
               runs: Iterable[Mapping[str, Any]] = (), jobs: Mapping[str, Any] | None = None) -> str | None:
    """What the watchdog does for one pull request, or None (the module's docstring)."""
    number, head = int(pull.get("number") or 0), str(pull.get("headRefOid") or "")
    if not pull.get("isDraft") and head and head_commit(pull) and number not in busy:
        report = report_action(pull, latest_run(number, runs), jobs or {}, now, bot)
        if report is not None:
            return report
        retry = retry_action(pull, latest_run(number, runs), jobs or {}, now, bot, unknown)
        if retry is not None:
            return retry
    begun = started(pull)
    if (pull.get("isDraft") or not head or not head_commit(pull) or has_verdict(pull) or number in busy or begun is None
            or now - begun < WAIT):
        return None
    labels = {str(n.get("name")) for n in nodes(pull.get("labels"))}
    if pull.get("mergeable") == "CONFLICTING":
        # GitHub runs no workflow for a pull request that conflicts with main: no review can start, and an Approve
        # on it is no news. The branch update sends it back to its session (OWL-160); `decide` waits on the owner
        return None if "decide" in labels or marked(pull, bot, "conflict", head) is not None else "conflict"
    approved = any(bare((r.get("author") or {}).get("login")) == bare(owner) and r.get("state") == "APPROVED"
                   and (r.get("commit") or {}).get("oid") == head for r in nodes(pull.get("reviews")))
    if approved and OWNER_LABEL not in labels:
        return "approve-note" if marked(pull, bot, "approve-note", head) is None else None
    if "decide" in labels:
        return None  # a round past the third, or a choice: it waits on the owner. A ready one with a label of an action of the owner and no check
        # `verdict` gets its review (OWL-163): a workflow patch waits in draft, and a ready mark that started no review is
        # the case that this pass is for
    dispatched = marked(pull, bot, "dispatch", head)
    if dispatched is None:
        return None if unknown else "dispatch"  # a review that names no pull request may be this one's
    if now - dispatched >= WAIT and marked(pull, bot, "second-miss", head) is None:
        return "second-miss"
    return None


def choose(pulls: Iterable[Mapping[str, Any]], runs: Iterable[Mapping[str, Any]], now: datetime, owner: str,
           bot: str, jobs: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """What the watchdog does, for each pull request that needs it."""
    runs = list(runs)
    busy, unknown = reviewing(runs)
    actions: list[dict[str, Any]] = []
    for pull in pulls:
        action = action_for(pull, busy, unknown, now, owner, bot, runs, jobs)
        if action is not None:
            number, head = int(pull.get("number") or 0), str(pull.get("headRefOid"))
            found = latest_run(number, runs) if action == "rerun-report" else None
            count, _, comment = retries(pull, bot, head) if action == "redispatch" else (0, now, 0)
            marker = (REDISPATCH.format(head=head, count=count + 1, time=now.isoformat()) if action == "redispatch"
                      else MARKER.format(action=action, head=head))
            actions.append({"pr": number, "head": head, "action": action, "marker": marker,
                            "run": int(found.get("id") or 0) if found else 0,
                            "try": count + 1 if action == "redispatch" else 0, "comment": comment})
    return actions


def failed_reviews(pulls: Iterable[Mapping[str, Any]], runs: Iterable[Mapping[str, Any]]) -> list[int]:
    """The ids of the review runs whose jobs `choose` reads: each open, ready pull request's latest run, when it failed in
    attempt 1, or in any attempt when the head has a failed check `verdict` and no passed one; also a run that passed, when that
    check says that the model ended its turn with no review (OWL-191, OWL-192)."""
    runs = list(runs)
    found: set[int] = set()
    for pull in pulls:
        run = None if pull.get("isDraft") else latest_run(int(pull.get("number") or 0), runs)
        failed_check = "failure" in verdict_conclusions(pull) and "success" not in verdict_conclusions(pull)
        ended = run is not None and run.get("status") == DONE and (
            run.get("conclusion") in FAILED or (run.get("conclusion") == "success" and ended_without_verdict(pull)))
        if run is not None and (failed_first(run) or (failed_check and ended)):
            found.add(int(run.get("id") or 0))
    return sorted(found)


def stalled_gates(pulls: Iterable[Mapping[str, Any]], runs: Iterable[Mapping[str, Any]], now: datetime) -> list[int]:
    """The ids of the `gates` runs to check for a failure at startup ("Gates that never started" in the docstring)."""
    heads = {str(p.get("headRefOid")) for p in pulls if p.get("headRefOid")}
    # a skipped run holds no check; a label run (OWL-176) has jobs, so `rerun-gates` skips it, and its newer id would hide a
    # full run that failed at startup: only full runs count here
    runs = [r for r in runs if r.get("event") == "pull_request" and r.get("conclusion") != "skipped"
            and not str(r.get("display_title") or "").startswith(LABEL_RUN)]

    def numbers(run: Mapping[str, Any]) -> set[int]:  # the run's own list: its display_title is the pull request's title
        return {int(p["number"]) for p in run.get("pull_requests") or [] if isinstance(p, Mapping) and "number" in p}

    # a pull request's newest gates run, of any head, also one that `pulls` (read before a sleep) does not know: a head
    # pushed since has its own run, and a rerun of an older head's run would cancel it (the same concurrency group)
    newest: dict[int, int] = {}
    for run in runs:
        for number in numbers(run):
            newest[number] = max(newest.get(number, 0), int(run.get("id") or 0))
    latest: dict[str, Mapping[str, Any]] = {}
    for run in runs:
        head = str(run.get("head_sha") or "")
        if head in heads and int(run.get("id") or 0) > int(latest.get(head, {}).get("id") or 0):
            latest[head] = run
    found = []
    for run in latest.values():
        if any(newest[number] > int(run.get("id") or 0) for number in numbers(run)):
            continue
        ended = when(run.get("updated_at"))
        if (run.get("status") == DONE and run.get("conclusion") in FAILED and run.get("run_attempt") == 1
                and ended is not None and now - ended >= RETRY_WAIT):
            found.append(int(run["id"]))
    return sorted(found)


def run_order(context: Mapping[str, Any]) -> tuple[int, int]:
    """The order of the check runs of one name: the id of the check suite, then the run's own id. A rerun of a run stays in its
    old suite with a new, higher run id, so a red label run (a newer suite) stays newest after a passed rerun of the full run
    (OWL-258; inferred from OWL-257's measurement and the rollup's shape, not read from GitHub's merge rule). A context with no
    suite id orders by its run id alone."""
    suite = context.get("checkSuite")
    return (int(suite.get("databaseId") or 0) if isinstance(suite, Mapping) else 0, int(context.get("databaseId") or 0))


def counted_checks(pull: Mapping[str, Any]) -> set[str] | None:
    """The names of the checks of the head's check rollup (the pull request's own) that are done and count: a check run whose
    newest run (the highest `run_order`, as `red_checks` and `gates_failed.py` read it: the newest check suite is the inferred
    order of GitHub's merge rule: see `run_order`) is completed and not cancelled or stale, or a commit status that is not pending. A newer run that waits hides an
    older pass. None when the rollup is not the head's (the head moved since the read: the next pass decides)."""
    for item in nodes(pull.get("commits")):
        commit = item.get("commit")
        if not isinstance(commit, Mapping) or commit.get("oid") != pull.get("headRefOid"):
            continue
        rollup = commit.get("statusCheckRollup")
        newest: dict[str, tuple[tuple[int, int], bool]] = {}
        found: set[str] = set()
        for context in nodes(rollup.get("contexts")) if isinstance(rollup, Mapping) else []:
            if "name" in context:
                counts = str(context.get("status")).upper() == "COMPLETED" and str(context.get("conclusion")).lower() not in UNCOUNTED
                order = run_order(context)
                if str(context["name"]) not in newest or order >= newest[str(context["name"])][0]:
                    newest[str(context["name"])] = (order, counts)
            elif str(context.get("state")).upper() in STATUS_DONE:
                found.add(str(context.get("context")))
        return found | {name for name, (_, counts) in newest.items() if counts}
    return None


def red_checks(pull: Mapping[str, Any]) -> set[str]:
    """The names of the head's checks whose newest check run (the highest `run_order`, as `gates_failed.py` reads it) ended
    red: a completed run whose conclusion is no pass (success, neutral, skipped) and not cancelled or stale. A commit status in
    failure or error counts too. A newer pass hides an older red run."""
    newest: dict[str, tuple[tuple[int, int], bool]] = {}
    for item in nodes(pull.get("commits")):
        commit = item.get("commit")
        if not isinstance(commit, Mapping) or commit.get("oid") != pull.get("headRefOid"):
            continue
        rollup = commit.get("statusCheckRollup")
        for context in nodes(rollup.get("contexts")) if isinstance(rollup, Mapping) else []:
            if "name" in context:
                conclusion = str(context.get("conclusion")).lower()
                red = (str(context.get("status")).upper() == "COMPLETED" and conclusion not in UNCOUNTED
                       and conclusion not in RECHECK_PASSED)
                order = run_order(context)
                if str(context["name"]) not in newest or order >= newest[str(context["name"])][0]:
                    newest[str(context["name"])] = (order, red)
            elif str(context.get("state")).upper() in {"FAILURE", "ERROR"}:
                newest[str(context.get("context"))] = ((1 << 62, 0), True)
    return {name for name, (_, red) in newest.items() if red}


def rerun_checks(pull: Mapping[str, Any]) -> set[str]:
    """The names of the head's checks that an older check run ended red and whose newest check run is not completed: a rerun
    in progress (the owner's, or `gates-retry`'s), whatever its age."""
    runs: dict[str, list[tuple[tuple[int, int], bool, bool]]] = {}
    for item in nodes(pull.get("commits")):
        commit = item.get("commit")
        if not isinstance(commit, Mapping) or commit.get("oid") != pull.get("headRefOid"):
            continue
        rollup = commit.get("statusCheckRollup")
        for context in nodes(rollup.get("contexts")) if isinstance(rollup, Mapping) else []:
            if "name" in context:
                conclusion = str(context.get("conclusion")).lower()
                done = str(context.get("status")).upper() == "COMPLETED"
                red = done and conclusion not in UNCOUNTED and conclusion not in RECHECK_PASSED
                runs.setdefault(str(context["name"]), []).append((run_order(context), done, red))
    found = set()
    for name, items in runs.items():
        items.sort()
        if not items[-1][1] and any(red for _, _, red in items[:-1]):
            found.add(name)
    return found


def blocked_since(pull: Mapping[str, Any]) -> datetime | None:
    """When the head could have merged but for a missing check: the later of its passed check `verdict` and the turn on of
    auto-merge. None when either time is not known."""
    passed = [t for suite in nodes(head_commit(pull).get("checkSuites")) for run in nodes(suite.get("checkRuns"))
              if str(run.get("conclusion")).lower() == "success" and (t := when(run.get("completedAt")))]
    auto = pull.get("autoMergeRequest")
    enabled = when(auto.get("enabledAt")) if isinstance(auto, Mapping) else None
    return max(*passed, enabled) if passed and enabled else None


def recheck_eligible(pull: Mapping[str, Any], now: datetime) -> bool:
    """Whether a pull request is one that "A missing required check" in the docstring reads: ready, its head has a passed
    check `verdict`, auto-merge is on, GitHub says BLOCKED for RECHECK_WAIT or more, and it waits on nobody."""
    labels = {str(n.get("name")) for n in nodes(pull.get("labels"))}
    since = blocked_since(pull)
    return (not pull.get("isDraft") and bool(pull.get("headRefOid")) and bool(head_commit(pull))
            and pull.get("mergeStateStatus") == "BLOCKED" and "success" in verdict_conclusions(pull)
            and not labels & set(OWNER_WAITS) and since is not None and now - since >= RECHECK_WAIT)


def recheck_missing(pull: Mapping[str, Any], required: Iterable[str], workflows: Mapping[str, str], now: datetime) -> list[str]:
    """The required checks of an eligible pull request that its head's rollup misses, and that a workflow in `workflows` (the
    check's name to the workflow's file) can write: sorted; [] for any other pull request."""
    counted = counted_checks(pull) if recheck_eligible(pull, now) else None
    return [] if counted is None else sorted(c for c in set(required) if c in workflows and c not in counted)


def newest_run(runs: Iterable[Mapping[str, Any]], head: str) -> Mapping[str, Any] | None:
    """The newest `pull_request` run of the head: the only event whose checks count for a pull request. A skipped run (all
    its jobs skipped) is left out: it holds no check, and the real run may be older."""
    mine = [r for r in runs if r.get("event") == "pull_request" and r.get("head_sha") == head and r.get("conclusion") != "skipped"]
    return max(mine, key=lambda r: int(r.get("id") or 0)) if mine else None


def young_run(run: Mapping[str, Any], now: datetime) -> bool:
    """Whether a run that is not completed began less than RECHECK_WAIT ago (`run_started_at`, which a rerun sets again, else
    `created_at`). A run with no time counts as old: the pass then acts as it did before the check."""
    began = when(run.get("run_started_at")) or when(run.get("created_at"))
    return run.get("status") != DONE and began is not None and now - began < RECHECK_WAIT


def rerun_in_progress(run: Mapping[str, Any]) -> bool:
    """Whether a run is not completed and is a rerun (`run_attempt` above 1), whatever its age (OWL-182): the rollup may no longer
    list the red run that it replaced, so `rerun_checks` cannot see it. The label's run would cancel it. A rerun that stays in
    the queue gets nothing from the watchdog, no label and no comment: the owner sees it in the Actions tab."""
    return run.get("status") != DONE and int(run.get("run_attempt") or 0) > 1


def recheck_actions(pulls: Iterable[Mapping[str, Any]], required: Iterable[str], runs: Mapping[str, Mapping[str, Iterable[Mapping[str, Any]]]],
                    now: datetime, bot: str, workflows: Mapping[str, str] = RECHECK_WORKFLOWS) -> list[dict[str, Any]]:
    """The `recheck` and `recheck-miss` actions ("A missing required check" in the docstring). `runs` maps a head to the runs
    of each workflow for it (the workflow's file to its runs API reply's list): a head with no entry is left for the next
    pass. A `recheck` action holds the missing `checks` and the `runs` to rerun, which is empty when the label is to go on."""
    required = list(required)
    actions: list[dict[str, Any]] = []
    for pull in pulls:
        number, head = int(pull.get("number") or 0), str(pull.get("headRefOid") or "")
        missing = recheck_missing(pull, required, workflows, now)
        if not missing or head not in runs:
            continue
        if (red_checks(pull) | rerun_checks(pull)) & set(workflows) & set(required):
            continue  # a red gate is the owner's to rerun, and a rerun of it that runs is not to cancel (`gates-failed` has the pull request)
        # one run for each distinct workflow: checks of one workflow (`python` and `web`) share its run
        latest = [newest_run(runs[head].get(file, ()), head) for file in list(dict.fromkeys(workflows[check] for check in missing))]
        if any(r is not None and (young_run(r, now) or rerun_in_progress(r)) for r in latest):
            continue  # a run in progress that began lately, or any rerun (attempt 2 or later: the owner's, gates-retry): the label's run would cancel it
        count, last, comment = retries(pull, bot, head, RECHECK_FIND)
        base = {"pr": number, "head": head, "run": 0, "try": 0, "comment": 0, "checks": missing, "runs": [], "stale": False}
        if count >= RECHECK_TRIES:
            if now - last >= RECHECK_WAIT and marked(pull, bot, "recheck-miss", head) is None:
                actions.append({**base, "action": "recheck-miss", "marker": MARKER.format(action="recheck-miss", head=head)})
            continue
        if count and now - last < RECHECK_WAIT:
            continue
        # a failed run of attempt 1 is rerun, when each missing check has one: else one label starts them all
        rerun = [int(r["id"]) for r in latest if r is not None and failed_first(r)] if all(latest) else []
        labels = {str(n.get("name")) for n in nodes(pull.get("labels"))}
        actions.append({**base, "action": "recheck", "marker": RECHECK_MARKER.format(head=head, count=count + 1, time=now.isoformat()),
                        "try": count + 1, "comment": comment, "runs": rerun if len(rerun) == len(latest) else [],
                        "stale": RECHECK in labels})
    return actions


def passed_checks(pull: Mapping[str, Any]) -> dict[str, datetime | None]:
    """The checks of the head's rollup that passed, with the time of the pass (None when the API gave none): a check whose newest
    run (the highest `run_order`) is completed with a passing conclusion, or a commit status in success. A newer run that waits
    or failed hides an older pass. {} when the rollup is not the head's."""
    newest: dict[str, tuple[tuple[int, int], bool, datetime | None]] = {}
    found: dict[str, datetime | None] = {}
    for item in nodes(pull.get("commits")):
        commit = item.get("commit")
        if not isinstance(commit, Mapping) or commit.get("oid") != pull.get("headRefOid"):
            continue
        rollup = commit.get("statusCheckRollup")
        for context in nodes(rollup.get("contexts")) if isinstance(rollup, Mapping) else []:
            if "name" in context:
                passed = (str(context.get("status")).upper() == "COMPLETED"
                          and str(context.get("conclusion")).lower() in RECHECK_PASSED)
                order = run_order(context)
                if str(context["name"]) not in newest or order >= newest[str(context["name"])][0]:
                    newest[str(context["name"])] = (order, passed, when(context.get("completedAt")))
            elif str(context.get("state")).upper() == "SUCCESS":
                found[str(context.get("context"))] = when(context.get("createdAt"))
        break
    return {**found, **{name: time for name, (_, passed, time) in newest.items() if passed}}


def stuck_pull(pull: Mapping[str, Any], required: Iterable[str], now: datetime) -> bool:
    """Whether a pull request is one that "Auto-merge that did not fire" in the docstring reads: ready, its head has a passed
    check `verdict`, auto-merge is on, it waits on nobody, every required check passed, and STUCK_WAIT or more has gone by since
    the latest of the verdict, the turn on of auto-merge and the last required check."""
    required = set(required)
    labels = {str(n.get("name")) for n in nodes(pull.get("labels"))}
    since, passed = blocked_since(pull), passed_checks(pull)
    times = [passed.get(check) for check in required]
    if (pull.get("isDraft") or not pull.get("headRefOid") or not head_commit(pull) or "success" not in verdict_conclusions(pull)
            or labels & set(OWNER_WAITS) or since is None or not required or any(t is None for t in times)):
        return False
    return now - max(since, *(t for t in times if t is not None)) >= STUCK_WAIT


def merge_waiting(pull: Mapping[str, Any], now: datetime) -> bool:
    """The cheap part of `stuck_pull`, from the pull request alone: a candidate costs a read of the ruleset, and a repository
    with none costs no call."""
    since = blocked_since(pull)
    labels = {str(n.get("name")) for n in nodes(pull.get("labels"))}
    return (not pull.get("isDraft") and bool(head_commit(pull)) and "success" in verdict_conclusions(pull)
            and not labels & set(OWNER_WAITS) and since is not None and now - since >= STUCK_WAIT)


def merge_actions(pulls: Iterable[Mapping[str, Any]], required: Iterable[str], workflow: Mapping[int, bool], now: datetime, bot: str,
                  merger: bool) -> list[dict[str, Any]]:
    """The `merge-try` and `merge-miss` actions ("Auto-merge that did not fire" in the docstring). `workflow` maps a pull request's
    number to whether it changes a workflow file: a pull request with no entry (its read failed) is left for the next pass, and
    one that changes a workflow file is left out. `merger`: whether the implementer app's token is there."""
    required = list(required)
    actions: list[dict[str, Any]] = []
    for pull in pulls:
        number, head = int(pull.get("number") or 0), str(pull.get("headRefOid") or "")
        if not stuck_pull(pull, required, now) or workflow.get(number, True):
            continue
        state = str(pull.get("mergeStateStatus") or "UNKNOWN")
        tried = marked(pull, bot, "merge-try", head)
        missed = marked(pull, bot, "merge-miss", head) is not None
        base = {"pr": number, "head": head, "state": state, "run": 0, "try": 0, "comment": 0, "checks": [], "detail": ""}
        count, _, comment = retries(pull, bot, head, MERGE_RETRY_FIND)
        if tried is None and state in MERGES_AT_ONCE and merger and count < MERGE_RETRY_TRIES:
            actions.append({**base, "action": "merge-try", "marker": MARKER.format(action="merge-try", head=head),
                            "retries": count, "retry_comment": comment})
        elif missed or (tried is not None and now - tried < WAIT):
            continue  # one comment per head; a try that is young may still merge
        else:
            detail = ("The review watchdog ran gh pr merge --auto --merge, and the pull request is still open. " if tried is not None
                      else f"GitHub refused the watchdog's merge {count} times in a way that a new try can fix. "
                      if count >= MERGE_RETRY_TRIES and merger
                      else "" if state not in MERGES_AT_ONCE
                      else "The review watchdog has no implementer app token, so it tried no merge. ")
            actions.append({**base, "action": "merge-miss", "detail": detail, "marker": MARKER.format(action="merge-miss", head=head)})
    return actions


def review_wait(pulls: Iterable[Mapping[str, Any]], runs: Iterable[Mapping[str, Any]], now: datetime, owner: str,
                bot: str, jobs: Mapping[str, Any] | None = None, limit: timedelta = WAIT,
                retry_limit: timedelta = RETRY_EVERY) -> timedelta | None:
    """How long until a head that waits gets an action, in whole minutes, or None. It asks `choose` the same question for
    each later minute and takes the first minute with an action that is new: no rule of `choose` is copied here ("A second
    pass" in the module's docstring). It looks ahead `limit` for any action, and `retry_limit` for a `redispatch` (the next
    try of a review that failed: OWL-155)."""
    pulls, runs = list(pulls), list(runs)
    known = {(a["pr"], a["action"]) for a in choose(pulls, runs, now, owner, bot, jobs)}
    for minutes in range(1, int(max(limit, retry_limit).total_seconds() // 60) + 1):
        later = choose(pulls, runs, now + timedelta(minutes=minutes), owner, bot, jobs)
        reach = timedelta(minutes=minutes)
        if any((a["pr"], a["action"]) not in known and reach <= (retry_limit if a["action"] == "redispatch" else limit)
               for a in later):
            return reach
    return None


def gates_wait(pulls: Iterable[Mapping[str, Any]], runs: Iterable[Mapping[str, Any]], now: datetime,
               has_jobs: Callable[[int], bool]) -> timedelta | None:
    """How long until a `gates` run that failed just now is old enough for `stalled_gates`, in whole minutes, or None. A run
    that has jobs is a red gate, not a failure at startup, and is not waited for."""
    pulls, runs = list(pulls), list(runs)
    known = set(stalled_gates(pulls, runs, now))
    for minutes in range(1, int(RETRY_WAIT.total_seconds() // 60) + 1):
        new = set(stalled_gates(pulls, runs, now + timedelta(minutes=minutes))) - known
        if any(not has_jobs(run_id) for run_id in new):
            return timedelta(minutes=minutes)
    return None


def pull_requests(reply: object) -> list[dict[str, Any]]:
    """The open pull requests of this repository. A pull request whose head is in a fork is left out: a review that the
    watchdog starts again would run a fork's code beside the secrets and on the paid runner (agents/README.md "Fork pull
    requests"). The owner reads and merges such a pull request by hand."""
    data = reply.get("data") if isinstance(reply, Mapping) else None
    repo = data.get("repository") if isinstance(data, Mapping) else None
    found = nodes(repo.get("pullRequests")) if isinstance(repo, Mapping) else []
    return [pull for pull in found if not pull.get("isCrossRepository")]


def workflow_runs(reply: object) -> list[dict[str, Any]]:
    found = reply.get("workflow_runs") if isinstance(reply, Mapping) else None
    return [r for r in found if isinstance(r, dict)] if isinstance(found, list) else []


def gh(*args: str, token: str | None = None) -> subprocess.CompletedProcess[str]:
    """One call of the GitHub CLI with the environment's token, or `token`. It reads no stdin: a loop that reads a list must
    not lose it to gh."""
    env = {**os.environ, "GH_TOKEN": token} if token is not None else None
    done = subprocess.run(["gh", *args], capture_output=True, text=True, check=False, env=env, stdin=subprocess.DEVNULL)
    if done.returncode and done.stderr:  # the step's log keeps gh's error text, as it did when the shell ran gh
        print(done.stderr, file=sys.stderr, end="", flush=True)
    return done


def say(text: str) -> None:
    print(text, flush=True)


# the comment of each action, with the head's short sha (and the review run, for `rerun-report`); the marker follows it
TEXTS = {
    "approve-note": "GitHub's Approve does not count here: add the label owner-approved to merge (the owner's Approved, "
                    'agents/README.md "The guards"). This head ({short}) has no check verdict.',
    "conflict": "This head ({short}) conflicts with main, so GitHub started no gates and no review for it. The review watchdog "
                "started the workflow branch-update, which sends the pull request back to its session: merge main, resolve the "
                "conflict, and mark the pull request ready again.",
    "dispatch": "No review ran for this head ({short}) within 15 minutes of its ready mark or push, so the review watchdog "
                "started one.",
    "second-miss": "The review that the watchdog started for this head ({short}) left no check verdict either, and the "
                   "watchdog starts no more. Mark the pull request ready again, or run the workflow 'Claude Code Review' by hand.",
    "rerun-report": "The review of this head ({short}) gave its verdict, but its job report failed and wrote no check verdict, "
                    "so the review watchdog runs the failed jobs of run {run} again. The review itself does not run again.",
    "redispatch": "The review of this head ({short}) failed before it gave a verdict (its job review failed, or a job before it did; a usage limit of the model "
                  "can cause it), so the review watchdog started it again: try {tries} of 10. It starts no more after "
                  "try 10.",
    "review-miss": "The review of this head ({short}) failed 10 times without a verdict, and the watchdog "
                   "starts no more. Look at the failed runs of 'Claude Code Review', then run it by hand.",
    "report-miss": "The review of this head ({short}) gave its verdict, but no check verdict was written, and the watchdog "
                   "reruns nothing more. Rerun the failed jobs of the latest 'Claude Code Review' run of this pull request by hand.",
    "recheck": "This head ({short}) is approved and has auto-merge on, but the required checks {checks} are missing or not "
               "done after 30 minutes. The review watchdog reruns their failed runs, or else puts the label recheck on and "
               "takes it off, which starts them: try {tries} of 2. It starts no more after try 2.",
    "recheck-miss": "The required checks {checks} of this head ({short}) are still missing after 2 tries of the review watchdog, "
                    "and it starts no more. Look at the runs of 'gates' and 'leak' for this head, then start them by hand "
                    "(edit the pull request's text, or add the label recheck).",
    "merge-miss": "This head ({short}) is approved, has auto-merge on and every required check passed, but it did not merge "
                  "within 30 minutes. GitHub says its merge state is {state}. {detail}The review watchdog does no more for it: "
                  "look at the pull request on GitHub, then merge it, or turn auto-merge off and on.",
}
# the comment of a `merge-try`, written after the try: the marker makes it the state of the head (it holds the try's outcome)
MERGE_TRY_TEXT = ("This head ({short}) is approved, has auto-merge on and every required check passed, but GitHub did not merge it "
                  "within 30 minutes (merge state {state}). The review watchdog ran gh pr merge --auto --merge with the implementer "
                  "app's token, which merges at once in that state.{answer}")


def read_jobs(repo: str, ids: Iterable[int], dispatch: str) -> dict[str, Any]:
    """The jobs of each review run that `failed_reviews` named, by run id. The runs need Actions read, which the app's token
    has not: GitHub Actions' token reads them. A read that fails leaves the run out: the next pass decides."""
    jobs: dict[str, Any] = {}
    for run_id in ids:
        done = gh("api", f"repos/{repo}/actions/runs/{run_id}/jobs", token=dispatch)
        try:
            if done.returncode:
                raise ValueError(done.stderr)
            jobs[str(run_id)] = json.loads(done.stdout)
        except ValueError:
            say(f"::warning::review run {run_id}: its jobs were not read; the next pass decides")
    return jobs


def act(env: Mapping[str, str], action: Mapping[str, Any]) -> None:
    """One action of `choose`: the comment first (it is the head's state, so a failed dispatch is never repeated every 15
    minutes), then the review or the rerun that goes with it."""
    repo, pr, head, name = env["GITHUB_REPOSITORY"], str(action["pr"]), str(action["head"]), str(action["action"])
    if name == "merge-try":
        merge_try(env, action)
        return
    if name not in TEXTS:
        say(f"::warning::unknown action {name}")
        return
    short = head[:7]
    text = TEXTS[name].format(short=short, run=action.get("run", 0), tries=action.get("try", 0),
                              checks=", ".join(f"`{c}`" for c in action.get("checks", ())),
                              state=action.get("state", ""), detail=action.get("detail", ""))
    body = f"{text} {action['marker']}"
    if action.get("comment"):  # the one comment of `redispatch`, edited at each try: its marker holds the count
        written = gh("api", "-X", "PATCH", f"repos/{repo}/issues/comments/{action['comment']}", "-f", f"body={body}")
    else:
        written = gh("pr", "comment", pr, "-R", repo, "--body", body)
    if written.returncode:
        say(f"::warning::PR #{pr}: the watchdog's comment failed, so it does nothing more this run")
        return
    dispatch = env.get("DISPATCH", "")
    if name == "conflict" and gh("workflow", "run", "branch-update.yml", "-R", repo, "--ref", env["MAIN"], token=dispatch).returncode:
        say(f"::warning::PR #{pr}: the branch update did not start: start it by hand (`gh workflow run branch-update.yml`)")
    if name in ("dispatch", "redispatch") and gh("workflow", "run", "claude-code-review.yml", "-R", repo, "--ref", env["MAIN"], "-f", f"pr={pr}",
                                 token=dispatch).returncode:
        say(f"::warning::PR #{pr}: the review did not start: start it by hand")
    if name == "rerun-report" and gh("run", "rerun", str(action["run"]), "--failed", "-R", repo, token=dispatch).returncode:
        say(f"::warning::PR #{pr}: the rerun of review run {action['run']} failed: rerun its failed jobs by hand")
    if name == "recheck":
        recheck(env, pr, action)
    say(f"::notice::PR #{pr} ({short}): {name}")


def recheck(env: Mapping[str, str], pr: str, action: Mapping[str, Any]) -> None:
    """The try of a `recheck` action: GitHub Actions' token reruns each run of `action["runs"]`; with no run to rerun, or a
    rerun that GitHub refused (a run that failed at startup cannot be rerun: OWL-164), the reviewer app's token puts the
    label `recheck` on the pull request and takes it off at once. An app's label starts the workflows that listen to it;
    GitHub Actions' token does not. A label that stayed from an earlier try starts nothing, so it comes off first."""
    repo, dispatch = env["GITHUB_REPOSITORY"], env.get("DISPATCH", "")
    refused = not action.get("runs")
    for run_id in action.get("runs", ()):
        if gh("run", "rerun", str(run_id), "-R", repo, token=dispatch).returncode:
            say(f"::warning::PR #{pr}: GitHub refused the rerun of run {run_id}: the label {RECHECK} starts the checks instead")
            refused = True
    if not refused:
        return
    label = f"repos/{repo}/issues/{pr}/labels"
    if action.get("stale"):
        gh("api", "-X", "DELETE", f"{label}/{RECHECK}")
    if gh("api", "-X", "POST", label, "-f", f"labels[]={RECHECK}").returncode:
        say(f"::warning::PR #{pr}: the label {RECHECK} was not added: add it by hand to start the checks")
    elif gh("api", "-X", "DELETE", f"{label}/{RECHECK}").returncode:
        say(f"::warning::PR #{pr}: the label {RECHECK} stays on: take it off by hand, or the next try starts nothing")


def merge_try(env: Mapping[str, str], action: Mapping[str, Any]) -> None:
    """The try of a `merge-try` action: the implementer app's token (MERGER) runs `gh pr merge --auto --merge` again, which merges
    at once in the states of MERGES_AT_ONCE. The comment comes after the try and holds the head's state, so a refusal that
    MERGE_RETRY lists counts a retry in one comment per head (MERGE_RETRY_MARKER) and the next pass tries again: a head gets at most
    MERGE_RETRY_TRIES tries in all, then the next pass writes `merge-miss`; any other refusal counts as the try, and the next pass writes the
    comment for the owner (`merge-miss`)."""
    repo, pr, short = env["GITHUB_REPOSITORY"], str(action["pr"]), str(action["head"])[:7]
    done = gh("pr", "merge", pr, "-R", repo, "--auto", "--merge", token=env.get("MERGER", ""))
    answer = ((done.stdout or "") + (done.stderr or "")).strip()
    if done.returncode and MERGE_RETRY.search(answer):
        count = int(action.get("retries", 0)) + 1
        say(f"::warning::PR #{pr} ({short}): GitHub refused the merge in a way that a new try can fix ({count} of "
            f"{MERGE_RETRY_TRIES}): the next pass tries again")
        note = (f"The review watchdog's merge of this head ({short}) was refused in a way that a new try can fix: try {count}. "
                + MERGE_RETRY_MARKER.format(head=action["head"], count=count, time=datetime.now(UTC).isoformat()))
        if action.get("retry_comment"):
            written = gh("api", "-X", "PATCH", f"repos/{repo}/issues/comments/{action['retry_comment']}", "-f", f"body={note}")
        else:
            written = gh("pr", "comment", pr, "-R", repo, "--body", note)
        if written.returncode:
            say(f"::warning::PR #{pr}: the count of retried merges was not written: the next pass tries again with no limit")
        return
    reason = f' GitHub refused it: "{answer.splitlines()[-1][:200]}".' if done.returncode and answer else ""
    body = MERGE_TRY_TEXT.format(short=short, state=action.get("state", ""), answer=reason) + f" {action['marker']}"
    if gh("pr", "comment", pr, "-R", repo, "--body", body).returncode:
        say(f"::warning::PR #{pr}: the watchdog's comment failed, so the next pass may try the merge again")
    say(f"::notice::PR #{pr} ({short}): merge-try" + (" (refused)" if done.returncode else ""))


def read_required(env: Mapping[str, str]) -> set[str] | None:
    """The required checks of the default branch (the rules API, GitHub Actions' token), or None when the read failed."""
    rules = gh("api", f"repos/{env['GITHUB_REPOSITORY']}/rules/branches/{env['MAIN']}", token=env.get("DISPATCH", ""))
    try:
        return required_checks(json.loads(rules.stdout)) if not rules.returncode else None
    except ValueError:
        return None


def changes_workflow(repo: str, pr: str) -> bool | None:
    """Whether a pull request changes a file under `.github/workflows/` (also by a rename), or None when the read failed. All the
    pages: a pull request can have more than 100 files."""
    read = gh("api", f"repos/{repo}/pulls/{pr}/files", "--paginate", "--jq", ".[] | .filename, (.previous_filename // empty)")
    return None if read.returncode else any(line.startswith(WORKFLOWS) for line in read.stdout.splitlines())


def merge_pass(env: Mapping[str, str], pulls: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """The actions of "Auto-merge that did not fire" in the docstring. It reads the ruleset and a pull request's files only for
    a pull request that waits STUCK_WAIT or more after its verdict and its auto-merge, so a repository with none costs no call.
    A read that fails leaves the pass for the next one. Each pull request that it reads as stuck is one line in the log."""
    if not any(merge_waiting(p, now) for p in pulls):
        return []
    required = read_required(env)
    if required is None:
        say("::warning::the ruleset's required checks were not read: the pass for auto-merge that did not fire waits for the next one")
        return []
    workflow: dict[int, bool] = {}
    for pull in pulls:
        if not stuck_pull(pull, required, now):
            continue
        number = int(pull.get("number") or 0)
        say(f"::notice::PR #{number} ({pull.get('headRefOid')}): approved, auto-merge on, every required check passed, not merged "
            f"after {int(STUCK_WAIT.total_seconds() // 60)} minutes; mergeStateStatus {pull.get('mergeStateStatus')}")
        changed = changes_workflow(env["GITHUB_REPOSITORY"], str(number))
        if changed is None:
            say(f"::warning::PR #{number}: its files were not read: the pass waits for the next one")
        else:
            workflow[number] = changed
    return merge_actions(pulls, required, workflow, now, env["REVIEWER"], bool(env.get("MERGER")))


def required_checks(reply: object) -> set[str] | None:
    """The contexts of the rule `required_status_checks` in the branch rules API's reply, or None when it is no list."""
    if not isinstance(reply, list):
        return None
    return {str(check.get("context")) for rule in reply if isinstance(rule, Mapping) and rule.get("type") == "required_status_checks"
            for check in (rule.get("parameters") or {}).get("required_status_checks") or [] if isinstance(check, Mapping)}


def read_runs(repo: str, workflow: str, head: str, dispatch: str) -> list[dict[str, Any]] | None:
    """The `pull_request` runs of a workflow for a head (GitHub Actions' token), or None when the read failed."""
    read = gh("api", f"repos/{repo}/actions/workflows/{workflow}/runs?event=pull_request&head_sha={head}&per_page=30", token=dispatch)
    try:
        return None if read.returncode else workflow_runs(json.loads(read.stdout))
    except ValueError:
        return None


def recheck_workflows(env: Mapping[str, str]) -> dict[str, str]:
    """The check's name to the workflow's file that writes it (OWL-174): `leak` has `leak.yml`, and each check of GATES_CHECKS
    (as `gates_failed.py` reads it) and `python` has the product's gates workflow (GATES_WORKFLOW, else `gates.yml`)."""
    gates = env.get("GATES_WORKFLOW") or RECHECK_WORKFLOWS["python"]
    names = {"python", *(env.get("GATES_CHECKS") or GATES_DEFAULT).split()}
    return {**RECHECK_WORKFLOWS, **{name: gates for name in names}}


def recheck_pass(env: Mapping[str, str], pulls: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """The actions of "A missing required check": it reads the ruleset and the runs of each workflow only for a pull request
    that is eligible, so a repository with none costs no call. A read that fails leaves the pass for the next one."""
    if not any(recheck_eligible(p, now) for p in pulls):
        return []
    repo, dispatch = env["GITHUB_REPOSITORY"], env.get("DISPATCH", "")
    workflows = recheck_workflows(env)
    required = read_required(env)
    if required is None:
        say("::warning::the ruleset's required checks were not read: the pass for missing checks waits for the next one")
        return []
    missing = {str(p.get("headRefOid")): recheck_missing(p, required, workflows, now) for p in pulls}
    runs: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for head, checks in missing.items():
        found = {workflows[check]: read_runs(repo, workflows[check], head, dispatch) for check in checks}
        if checks and all(r is not None for r in found.values()):  # a head whose read failed waits for the next pass
            runs[head] = {name: r for name, r in found.items() if r is not None}
    return recheck_actions(pulls, required, runs, now, env["REVIEWER"], workflows)


def watch_pass(env: Mapping[str, str], now: datetime, folder: Path) -> tuple[int, timedelta | None]:
    """One pass of `watch`: its exit code, and how long until a head that waits gets an action (`review_wait`)."""
    repo, dispatch = env["GITHUB_REPOSITORY"], env.get("DISPATCH", "")
    owner, name = repo.split("/", 1)
    read = gh("api", "graphql", "-f", f"owner={owner}", "-f", f"name={name}", "-f", f"query={QUERY}")
    if read.returncode:
        return read.returncode, None
    (folder / "pulls.json").write_text(read.stdout)
    listed = gh("api", f"repos/{repo}/actions/workflows/claude-code-review.yml/runs?per_page=50", token=dispatch)
    if listed.returncode:
        return listed.returncode, None
    pulls, runs = pull_requests(json.loads(read.stdout)), workflow_runs(json.loads(listed.stdout))
    jobs = read_jobs(repo, failed_reviews(pulls, runs), dispatch)
    actions = choose(pulls, runs, now, env["OWNER"], env["REVIEWER"], jobs) + recheck_pass(env, pulls, now) + merge_pass(env, pulls, now)
    say(f"{len(actions)} actions")
    for action in actions:
        act(env, action)
    return 0, review_wait(pulls, runs, now, env["OWNER"], env["REVIEWER"], jobs)


def at_run_end(env: Mapping[str, str]) -> bool:
    """Whether this pass started on the end of a run: a cron pass sleeps for nothing, since the next one is a cron too."""
    return env.get("GITHUB_EVENT_NAME") == "workflow_run"


def watch(env: Mapping[str, str], now: datetime, folder: Path = Path(), sleep: Callable[[float], None] = time.sleep,
          clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> int:
    """The step "Start a lost review again, or say what the pull request waits for". On the end of a run it makes one
    more pass after the wait of a head that waits ("A second pass" in the module's docstring)."""
    code, wait = watch_pass(env, now, folder)
    if code or wait is None or not at_run_end(env):
        return code
    say(f"::notice::a head waits {wait.total_seconds() / 60:.0f} minutes: one more pass after the wait")
    sleep(wait.total_seconds())
    (folder / "pulls.json").unlink(missing_ok=True)  # a failed second read leaves none: `rerun-gates` reads no old heads
    return watch_pass(env, clock(), folder)[0]


def rerun_gates(env: Mapping[str, str], folder: Path = Path(), sleep: Callable[[float], None] = time.sleep,
                clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> int:
    """The step "Rerun the gates that GitHub failed at startup": a run with a failed gate keeps its jobs and stays red. On
    the end of a run, a `gates` run that failed less than RETRY_WAIT ago is waited for once."""
    repo = env["GITHUB_REPOSITORY"]
    pulls_file = folder / "pulls.json"
    if not pulls_file.is_file() or not pulls_file.stat().st_size:
        say("no pull requests read")
        return 0
    gates = f"repos/{repo}/actions/workflows/{env.get('GATES_WORKFLOW') or 'gates.yml'}/runs?event=pull_request&per_page=100"

    def job_count(run_id: int) -> subprocess.CompletedProcess[str]:
        return gh("api", f"repos/{repo}/actions/runs/{run_id}/jobs", "--jq", ".total_count")

    listed = gh("api", gates)
    if listed.returncode:
        return listed.returncode
    pulls = pull_requests(json.loads(pulls_file.read_text()))
    now = clock()
    if at_run_end(env):
        wait = gates_wait(pulls, workflow_runs(json.loads(listed.stdout)), now,
                          lambda run_id: job_count(run_id).stdout.strip() != "0")
        if wait is not None:
            say(f"::notice::a gates run failed {wait.total_seconds() / 60:.0f} minutes before its rerun: wait once")
            sleep(wait.total_seconds())
            listed = gh("api", gates)
            if listed.returncode:
                return listed.returncode
            now = clock()
    for run_id in stalled_gates(pulls, workflow_runs(json.loads(listed.stdout)), now):
        count = job_count(run_id)
        if count.returncode:
            return count.returncode
        if count.stdout.strip() != "0":
            continue  # it ran its jobs: a red gate stays red
        if gh("run", "rerun", str(run_id), "-R", repo).returncode:
            say(f"::warning::gates run {run_id} had no job, and its rerun failed: rerun it by hand")
        else:
            say(f"::notice::gates run {run_id} had no job (a failure at startup): rerun once")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("query")
    sub.add_parser("watch")
    sub.add_parser("rerun-gates")
    one = sub.add_parser("choose")
    one.add_argument("pulls", type=Path)
    one.add_argument("runs", type=Path)
    for flag in ("--now", "--owner", "--bot"):
        one.add_argument(flag, required=True)
    one.add_argument("--jobs", type=Path)
    failed = sub.add_parser("failed-reviews")
    failed.add_argument("pulls", type=Path)
    failed.add_argument("runs", type=Path)
    gates = sub.add_parser("stalled-gates")
    gates.add_argument("pulls", type=Path)
    gates.add_argument("gates", type=Path)
    gates.add_argument("--now", required=True)
    args = parser.parse_args()
    if args.command == "query":
        print(QUERY)
        return 0
    if args.command == "watch":
        return watch(os.environ, datetime.now(UTC))
    if args.command == "rerun-gates":
        return rerun_gates(os.environ)
    if args.command == "failed-reviews":
        pulls = pull_requests(json.loads(args.pulls.read_text()))
        for run_id in failed_reviews(pulls, workflow_runs(json.loads(args.runs.read_text()))):
            print(run_id)
        return 0
    now = when(args.now)
    if now is None:
        print(f"--now {args.now!r}: not an ISO 8601 time", file=sys.stderr)
        return 2
    pulls = pull_requests(json.loads(args.pulls.read_text()))
    if args.command == "stalled-gates":
        for run_id in stalled_gates(pulls, workflow_runs(json.loads(args.gates.read_text())), now):
            print(run_id)
        return 0
    runs = workflow_runs(json.loads(args.runs.read_text()))
    jobs = json.loads(args.jobs.read_text()) if args.jobs else {}
    for action in choose(pulls, runs, now, args.owner, args.bot, jobs if isinstance(jobs, dict) else {}):
        print(json.dumps(action))
    return 0


if __name__ == "__main__":
    sys.exit(main())
