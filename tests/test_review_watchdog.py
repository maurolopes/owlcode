"""The review watchdog (.github/review_watchdog.py and .github/workflows/review-watchdog.yml): a ready pull request
whose head has no check `verdict` 15 minutes after its ready mark or push gets its review started again once, or a comment
that says what it waits for. The step runs with gh faked, never the network."""

import importlib.util
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from types import ModuleType

import yaml

from tests.conftest import REAL_REPO
from tests.test_ci import LOGGING_GH
from tests.test_verdict import verdict

WATCHDOG = REAL_REPO / ".github" / "workflows" / "review-watchdog.yml"
STEP = "Start a lost review again, or say what the pull request waits for"
GATES_STEP = "Rerun the gates that GitHub failed at startup"
# the command that each step runs (the logic is in review_watchdog.py, and the workflow only calls it)
COMMANDS = {STEP: "python3 -I .github/review_watchdog.py watch", GATES_STEP: "python3 -I .github/review_watchdog.py rerun-gates"}
OWNER = "maurolopes"
BOT = "maurolopes-reviewer"  # GraphQL leaves out the [bot] of REST's login
NOW = datetime(2026, 11, 5, 12, 0, tzinfo=UTC)
OLD = "2026-11-05T11:00:00Z"  # an hour before NOW: past the 15 minutes
FRESH = "2026-11-05T11:50:00Z"  # 10 minutes before NOW


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("github_review_watchdog", REAL_REPO / ".github" / "review_watchdog.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


watchdog = load()


def pull(number: int, *, draft: bool = False, verdict: bool | str = False, pushed: str = OLD, ready: tuple[str, ...] = (),
         labels: tuple[str, ...] = (), reviews: tuple[dict, ...] = (), comments: tuple[dict, ...] = (),
         opened: str = "2026-11-05T09:00:00Z", conclusion: str | None = None, mergeable: str = "MERGEABLE", title: str | None = None,
         summary: str | None = None) -> dict:
    """One pull request as the query reads it; its head is `{number:040d}`, pushed when its first check suite began.
    `verdict`: True for a check `verdict`, or its status (IN_PROGRESS, COMPLETED)."""
    check = {"name": "verdict"} | ({"status": verdict} if isinstance(verdict, str) else {}) \
        | ({"conclusion": conclusion.upper()} if conclusion else {}) | ({"title": title} if title else {}) \
        | ({"summary": summary} if summary else {})
    suites = [{"createdAt": pushed, "checkRuns": {"nodes": [check] if verdict else []}}]
    return {"number": number, "isDraft": draft, "createdAt": opened, "headRefOid": f"{number:040d}", "mergeable": mergeable,
            "labels": {"nodes": [{"name": n} for n in labels]}, "reviews": {"nodes": list(reviews)},
            "comments": {"nodes": list(comments)},
            "timelineItems": {"nodes": [{"createdAt": t} for t in ready]},
            "headRef": {"target": {"oid": f"{number:040d}", "committedDate": "2026-11-05T08:00:00Z",
                                   "checkSuites": {"nodes": suites}}}}


def approve(number: int, login: str = OWNER, head: str | None = None) -> dict:
    return {"author": {"login": login}, "state": "APPROVED", "commit": {"oid": head or f"{number:040d}"}}


def said(number: int, action: str, when: str = OLD, login: str = BOT, head: str | None = None) -> dict:
    marker = watchdog.MARKER.format(action=action, head=head or f"{number:040d}")
    return {"author": {"login": login}, "body": f"Some words.\n{marker}", "createdAt": when}


def run(number: int | None = None, status: str = "in_progress", title: str = "a title", event: str = "pull_request",
        run_id: int = 1, conclusion: str | None = None, attempt: int = 1) -> dict:
    return {"id": run_id, "status": status, "conclusion": conclusion, "run_attempt": attempt, "display_title": title,
            "event": event, "pull_requests": [{"number": number}] if number is not None else []}


def verdict_review(number: int, state: str = "APPROVED", when: str = "2026-11-05T11:45:00Z", head: str | None = None) -> dict:
    """The reviewer app's review of the head, as the query reads it (GraphQL: no [bot])."""
    return {"author": {"login": BOT}, "state": state, "submittedAt": when, "commit": {"oid": head or f"{number:040d}"}}


def jobs(*failed: str) -> dict:
    """The jobs API's reply for a review run: each job named in `failed` failed, the others passed."""
    return {"total_count": 4, "jobs": [{"name": n, "conclusion": "failure" if n in failed else "success"}
                                       for n in ("start", "carry", "review", "report")]}


def choose(*pulls: dict, runs: tuple[dict, ...] = (), jobs: dict | None = None) -> list[tuple[int, str]]:
    return [(a["pr"], a["action"]) for a in watchdog.choose(pulls, runs, NOW, OWNER, BOT, jobs)]


def test_a_ready_head_without_a_verdict_gets_its_review_started_once():
    """On 2026-11-04 a ready mark started no review, and the pull request waited about four hours."""
    assert choose(pull(7)) == [(7, "dispatch")]
    assert watchdog.choose([pull(7)], [], NOW, OWNER, BOT)[0]["marker"] == f"<!-- review-watchdog:dispatch:{7:040d} -->"
    assert choose(pull(7, comments=(said(7, "dispatch", FRESH),))) == [], "dispatched 10 minutes ago: it may still come"
    assert choose(pull(7, comments=(said(7, "dispatch", OLD, head="f" * 40),))) == [(7, "dispatch")], \
        "a marker of an older head counts for nothing: a new head may get its own"


def test_a_second_miss_gets_one_comment_for_the_owner_and_no_more_dispatches():
    assert choose(pull(7, comments=(said(7, "dispatch"),))) == [(7, "second-miss")]
    assert choose(pull(7, comments=(said(7, "dispatch"), said(7, "second-miss")))) == [], "once per head"
    assert choose(pull(7, comments=(said(7, "dispatch", login=OWNER),))) == [(7, "dispatch")], \
        "only the watchdog's own comments hold its state"
    assert choose(pull(7, comments=(said(7, "dispatch", login=BOT + "[bot]"),))) == [(7, "second-miss")], \
        "REST's spelling of the app's login is the same app"


def test_a_draft_a_head_with_a_verdict_and_a_running_review_are_left_alone():
    assert choose(pull(7, draft=True)) == []
    assert choose(pull(7, verdict=True)) == [], "a review ran or runs: its `start` writes the check"
    assert choose(pull(7), runs=(run(7),)) == [], "a review for it is running"
    assert choose(pull(7), runs=(run(7, status="queued"),)) == [], "or queued"
    assert choose(pull(7), runs=(run(7, status="completed"),)) == [(7, "dispatch")], "a finished run is no review now"
    assert choose(pull(7), runs=(run(None, title="Claude Code Review by hand: PR #7, round 1", event="workflow_dispatch"),)) == [], \
        "a run by hand names its pull request in its title"


def test_a_review_that_names_no_pull_request_holds_every_dispatch():
    """It may be one of these pull requests' reviews, and a second review would count a round."""
    nameless = run(None, title="Claude Code Review", event="workflow_dispatch")
    assert choose(pull(7), runs=(nameless,)) == []
    assert choose(pull(7, comments=(said(7, "dispatch"),)), runs=(nameless,)) == [(7, "second-miss")], \
        "a comment starts nothing: it still goes"


def test_the_wait_counts_from_the_last_ready_mark_or_push():
    assert choose(pull(7, pushed=FRESH)) == [], "pushed 10 minutes ago"
    assert choose(pull(7, ready=("2026-11-05T10:00:00Z", FRESH))) == [], "the last ready mark was 10 minutes ago"
    assert choose(pull(7, ready=("2026-11-05T10:00:00Z",))) == [(7, "dispatch")]


def test_the_owners_approve_on_github_gets_one_note_and_no_dispatch():
    """The owner's answer (2026-11-04): the label owner-approved stays the one signal; the watchdog says so, once
    per head, and never adds it."""
    assert choose(pull(7, reviews=(approve(7),))) == [(7, "approve-note")]
    assert choose(pull(7, reviews=(approve(7),), labels=("merge-needed",))) == [(7, "approve-note")], "escalated too"
    assert choose(pull(7, reviews=(approve(7),), comments=(said(7, "approve-note"),))) == [], "once per head"
    assert choose(pull(7, reviews=(approve(7),), labels=("owner-approved",))) == [(7, "dispatch")], \
        "the label is there: its own run should have written the check"
    assert choose(pull(7, reviews=(approve(7, login="someone"),))) == [(7, "dispatch")], "only the owner's Approve"
    assert choose(pull(7, reviews=(approve(7, head="f" * 40),))) == [(7, "dispatch")], "an Approve of an older head"


def test_only_the_head_branchs_own_commit_counts():
    """The head's checks come from the head branch's commit; a branch that is gone, or that moved past
    the pull request's head since, waits for the next run."""
    assert choose({**pull(7), "headRef": None}) == []
    moved = pull(7)
    moved["headRef"]["target"]["oid"] = "f" * 40
    assert choose(moved) == []


def test_a_ready_escalated_pull_request_with_no_verdict_gets_its_review_once_per_head():
    """OWL-163: a pull request kept the label `merge` of its workflow patch, its head had no check `verdict`, and the
    watchdog left it alone. Only `decide` waits on the owner; the owner's Approve still gets its note first."""
    assert choose(pull(7, labels=("merge-needed",))) == [(7, "dispatch")]
    assert choose(pull(7, labels=("merge-needed",), comments=(said(7, "dispatch"),))) == [(7, "second-miss")], "once per head"
    assert choose(pull(7, labels=("merge-needed",), comments=(said(7, "dispatch"), said(7, "second-miss")))) == []
    assert choose(pull(7, labels=("merge-needed",), verdict=True)) == [], "a head with its check waits on the owner"
    assert choose(pull(7, labels=("merge-needed",), draft=True)) == [], "a workflow patch waits in draft"
    assert choose(pull(7, labels=("decide",))) == [], "a round past the third: the label decide, no review, no verdict"
    assert choose(pull(7, labels=("merge-needed", "decide"))) == []


def test_each_pull_request_is_chosen_on_its_own():
    assert choose(pull(7), pull(8, verdict=True), pull(9, reviews=(approve(9),))) == [(7, "dispatch"), (9, "approve-note")]


def gates_run(run_id: int, head: str, *, conclusion: str = "failure", attempt: int = 1, ended: str = OLD,
              status: str = "completed", event: str = "pull_request", number: int | None = None) -> dict:
    return {"id": run_id, "head_sha": head, "event": event, "status": status, "conclusion": conclusion,
            "run_attempt": attempt, "updated_at": ended, "pull_requests": [{"number": number}] if number else []}


def test_a_report_that_failed_after_the_reviews_verdict_is_rerun_once():
    """On 2026-11-16 a review approved at 03:36, then the job `report` failed in its checkout (attempt
    1), the head kept the check "Under review" in progress, and the pull request waited 4.7 hours.
    Its shape: the reviewer app's APPROVED (and a COMMENTED) review on the head, the check in progress, the run failed."""
    failed = run(7, status="completed", conclusion="failure", run_id=43798756662)
    reviews = (verdict_review(7), {"author": {"login": BOT}, "state": "COMMENTED", "submittedAt": "2026-11-05T11:45:06Z",
                                   "commit": {"oid": f"{7:040d}"}})
    stuck = pull(7, verdict="IN_PROGRESS", reviews=reviews)
    report_failed = {"43798756662": jobs("report")}
    assert choose(stuck, runs=(failed,), jobs=report_failed) == [(7, "rerun-report")]
    assert watchdog.choose([stuck], [failed], NOW, OWNER, BOT, report_failed)[0]["run"] == 43798756662
    assert choose(pull(7, verdict="IN_PROGRESS", reviews=reviews, comments=(said(7, "rerun-report", "2026-11-05T11:55:00Z"),)),
                  runs=(failed,), jobs=report_failed) == [], "once per head: the rerun starts"
    # A rerun whose call failed leaves the run a failed attempt 1 under the marker: the owner is told
    assert choose(pull(7, verdict="IN_PROGRESS", reviews=reviews, comments=(said(7, "rerun-report"),)), runs=(failed,),
                  jobs=report_failed) == [(7, "report-miss")], "the rerun never started"
    assert choose(pull(7, verdict="IN_PROGRESS", reviews=reviews,
                       comments=(said(7, "rerun-report"), said(7, "report-miss"))), runs=(failed,),
                  jobs=report_failed) == [], "told once"
    assert choose(pull(7, verdict="IN_PROGRESS", reviews=(verdict_review(7, "CHANGES_REQUESTED"),)), runs=(failed,),
                  jobs=report_failed) == [(7, "rerun-report")], "a request for changes needs its check too"
    assert choose(pull(7, verdict="IN_PROGRESS", reviews=(verdict_review(7, when="2026-11-05T11:55:00Z"),)),
                  runs=(failed,), jobs=report_failed) == [], "5 minutes after the review: report may still run"
    assert choose(pull(7, verdict="IN_PROGRESS", reviews=(verdict_review(7, head="f" * 40),)), runs=(failed,),
                  jobs=report_failed) == [], "a review of an older head is no verdict of this one"
    assert choose(stuck, runs=(failed,), jobs={}) == [], "the jobs were not read: the next pass decides"


def test_a_head_with_its_check_or_a_running_review_is_left_alone():
    failed = run(7, status="completed", conclusion="failure")
    report_failed = {"1": jobs("report")}
    assert choose(pull(7, verdict="COMPLETED", reviews=(verdict_review(7),)), runs=(failed,), jobs=report_failed) == []
    assert choose(pull(7, verdict="IN_PROGRESS", reviews=(verdict_review(7),)),
                  runs=(failed, run(7, run_id=2)), jobs=report_failed) == [], "a review runs for it: the rerun, maybe"
    assert choose(pull(7, draft=True, verdict="IN_PROGRESS", reviews=(verdict_review(7),)), runs=(failed,),
                  jobs=report_failed) == []


def test_a_report_that_failed_again_or_a_run_not_found_gets_one_comment_for_the_owner():
    reviews = (verdict_review(7),)
    again = run(7, status="completed", conclusion="failure", attempt=2)
    assert choose(pull(7, verdict="IN_PROGRESS", reviews=reviews), runs=(again,), jobs={"1": jobs("report")}) == \
        [(7, "report-miss")], "attempt 2: the rerun failed too"
    assert choose(pull(7, verdict="IN_PROGRESS", reviews=reviews)) == [(7, "report-miss")], "no run of it in the list"
    assert choose(pull(7, verdict="IN_PROGRESS", reviews=reviews, comments=(said(7, "report-miss"),))) == [], \
        "once per head"
    other = run(7, status="completed", conclusion="failure")
    assert choose(pull(7, verdict="IN_PROGRESS", reviews=reviews), runs=(other,), jobs={"1": jobs("carry")}) == \
        [(7, "report-miss")], "another job failed: nothing to rerun"
    # The review gave its verdict, then its job timed out, and report failed too: a rerun of the failed
    # jobs would run the review again, a second review
    assert choose(pull(7, verdict="IN_PROGRESS", reviews=reviews), runs=(other,), jobs={"1": jobs("review", "report")}) \
        == [(7, "report-miss")], "never a second review"


def test_a_review_job_that_failed_with_no_verdict_keeps_todays_path():
    """No review of the reviewer app on the head: the job `review` gave no verdict, and the watchdog does what it did
    before, never a rerun of the review."""
    failed = run(7, status="completed", conclusion="failure")
    review_failed = {"1": jobs("review", "report")}
    assert choose(pull(7, verdict="IN_PROGRESS"), runs=(failed,), jobs=review_failed) == []
    assert choose(pull(7), runs=(failed,), jobs=review_failed) == [(7, "dispatch")]


def failed_head(number: int = 7, **kwargs: object) -> dict:
    """A head whose review failed with no verdict: its check `verdict` failed (2026-12-06, a usage limit)."""
    return pull(number, verdict="COMPLETED", conclusion="failure", **kwargs)  # type: ignore[arg-type]


def retry(count: int, when: str) -> dict:
    marker = watchdog.REDISPATCH.format(head=f"{7:040d}", count=count, time=when)
    return {"databaseId": 4242, "author": {"login": BOT}, "body": f"Words.\n{marker}", "createdAt": OLD}


def test_a_review_that_failed_in_its_job_review_with_no_verdict_is_started_again_every_30_minutes_up_to_10_times():
    """On 2026-12-06 two reviews failed at the model's usage limit, their check `verdict` failed, and nothing started them."""
    failed = run(7, status="completed", conclusion="failure")
    review_failed = {"1": jobs("review", "report")}

    def pick(*pulls: dict, runs: tuple[dict, ...] = (failed,), read: dict | None = review_failed) -> list[tuple[int, str]]:
        return choose(*pulls, runs=runs, jobs=read)
    assert pick(failed_head()) == [(7, "redispatch")]
    first = watchdog.choose([failed_head()], [failed], NOW, OWNER, BOT, review_failed)[0]
    assert first["try"] == 1 and first["comment"] == 0 and first["marker"].startswith(f"<!-- review-watchdog:redispatch:{7:040d}:1:")
    again = watchdog.choose([failed_head(comments=(retry(3, "2026-11-05T11:00:00+00:00"),))], [failed], NOW, OWNER, BOT, review_failed)[0]
    assert again["try"] == 4 and again["comment"] == 4242, "the one comment is edited, its count goes up"
    assert pick(failed_head(comments=(retry(3, "2026-11-05T11:40:00+00:00"),))) == [], "the last try was 20 minutes ago"
    assert pick(failed_head(comments=(retry(3, "2026-11-05T11:30:00+00:00"),))) == [(7, "redispatch")], "30 minutes"
    spent = failed_head(comments=(retry(10, "2026-11-05T09:00:00+00:00"),))
    assert pick(spent) == [(7, "review-miss")], "after the 10th try: one comment for the owner"
    assert pick(failed_head(comments=(retry(10, "2026-11-05T09:00:00+00:00"), said(7, "review-miss")))) == [], "once per head"
    assert pick(failed_head(comments=(retry(2, "2026-11-05T09:00:00+00:00"),), pushed=OLD)) == [(7, "redispatch")]


def test_a_review_run_that_failed_before_its_job_review_counts_as_a_failed_try():
    """PR 59 follow-up: a run that failed in `start` (`review` skipped) or at startup (no job) stopped the tries."""
    failed = run(7, status="completed", conclusion="failure")
    start_failed = {"total_count": 4, "jobs": [{"name": "start", "conclusion": "failure"}, {"name": "review", "conclusion": "skipped"},
                                               {"name": "report", "conclusion": "skipped"}]}
    no_jobs = {"total_count": 0, "jobs": []}
    for read in (start_failed, no_jobs):
        assert choose(failed_head(), runs=(failed,), jobs={"1": read}) == [(7, "redispatch")]
        spent = failed_head(comments=(retry(10, "2026-11-05T09:00:00+00:00"),))
        assert choose(spent, runs=(failed,), jobs={"1": read}) == [(7, "review-miss")]
    assert choose(failed_head(), runs=(failed,), jobs={"1": jobs("report")}) == [], "only `report` failed: not a failed try"


def test_a_failed_verdict_is_left_alone_when_the_review_gave_its_verdict_or_the_pull_request_waits_on_the_owner():
    failed = run(7, status="completed", conclusion="failure")
    review_failed = {"1": jobs("review", "report")}

    def pick(*pulls: dict, runs: tuple[dict, ...] = (failed,), read: dict | None = review_failed) -> list[tuple[int, str]]:
        return choose(*pulls, runs=runs, jobs=read)
    assert pick(failed_head(reviews=(verdict_review(7, "CHANGES_REQUESTED"),))) == [], "a BOT review of the head: a verdict"
    assert pick(failed_head(reviews=(verdict_review(7, head="f" * 40),))) == [(7, "redispatch")], "a review of an older head"
    assert pick(failed_head(labels=("merge-needed",))) == [] and pick(failed_head(labels=("decide",))) == []
    assert pick(failed_head(draft=True)) == []
    assert pick(failed_head(), runs=(run(7),)) == [], "a review runs"
    assert pick(failed_head(), runs=(failed,), read={"1": jobs("report")}) == [], "the job review passed: not this case"
    assert pick(failed_head(), read=None) == [], "its jobs were not read: the next pass decides"
    assert pick(failed_head(), runs=(run(7, status="completed", conclusion="success"),)) == [], "the latest run did not fail"
    assert pick(pull(7, verdict="COMPLETED", conclusion="success")) == [], "a passed verdict"
    nameless = run(None, title="Claude Code Review", event="workflow_dispatch")
    assert pick(failed_head(), runs=(failed, nameless)) == [], "a review that names no pull request may be this one's"
    both = failed_head()
    both["headRef"]["target"]["checkSuites"]["nodes"].append(
        {"createdAt": OLD, "checkRuns": {"nodes": [{"name": "verdict", "status": "COMPLETED", "conclusion": "SUCCESS"}]}})
    assert pick(both) == [], "a passed check `verdict` too: the head has its verdict"


def test_the_failed_reviews_whose_jobs_are_read_are_each_pull_requests_latest_in_attempt_1():
    def ids(*runs: dict, pulls: tuple[dict, ...] = (pull(7),)) -> list[int]:
        return watchdog.failed_reviews(pulls, runs)
    assert ids(run(7, status="completed", conclusion="failure", run_id=5)) == [5]
    assert ids(run(7, status="completed", conclusion="failure", run_id=5),
               run(7, status="completed", conclusion="success", run_id=6)) == [], "only the latest run"
    assert ids(run(7, status="completed", conclusion="failure", run_id=5, attempt=2)) == []
    assert ids(run(7, status="completed", conclusion="failure", run_id=5, attempt=2),
               pulls=(failed_head(),)) == [5], "a head with a failed check `verdict`: any attempt"
    assert ids(run(None, title="Claude Code Review: PR #7, round 1", status="completed", conclusion="failure",
                   run_id=5, event="workflow_dispatch")) == [5], "a run by hand names its pull request in its title"
    assert ids(run(8, status="completed", conclusion="failure", run_id=5)) == [], "no open pull request of it"
    assert ids(run(7, status="completed", conclusion="failure"), pulls=(pull(7, draft=True),)) == []


def stalled(pulls: tuple[dict, ...], *runs: dict) -> list[int]:
    return watchdog.stalled_gates(pulls, runs, NOW)


def test_a_current_heads_gates_run_that_failed_in_attempt_1_is_checked_once_gates_retry_had_its_turn():
    """On 2026-11-09 GitHub failed a pull request's gates run at startup (no job), gates-retry failed at startup too,
    and the pull request waited two hours."""
    head = f"{7:040d}"
    pulls = (pull(7),)
    assert stalled(pulls, gates_run(1, head)) == [1]
    assert stalled(pulls, gates_run(1, head, conclusion="startup_failure")) == [1]
    assert stalled(pulls, gates_run(1, head, ended="2026-11-05T11:58:00Z")) == [], "2 minutes ago: gates-retry's turn"
    assert stalled(pulls, gates_run(1, head, attempt=2)) == [], "rerun once: attempt 2 is the owner's"
    assert stalled(pulls, gates_run(1, head, conclusion="success")) == []
    assert stalled(pulls, gates_run(1, head, status="in_progress", conclusion="")) == []
    assert stalled(pulls, gates_run(1, "f" * 40)) == [], "an outdated head: its rerun would cancel the new head's gates"
    assert stalled(pulls, gates_run(1, head, event="push")) == []
    assert stalled(pulls, gates_run(1, head), gates_run(2, head, conclusion="success")) == [], "only the head's latest run"
    assert stalled((pull(7), pull(8)), gates_run(1, head), gates_run(2, f"{8:040d}")) == [1, 2]


def test_a_label_run_never_hides_a_full_gates_run_that_failed_at_startup():
    """OWL-179: a label run has jobs, so `rerun-gates` skips it; its newer id must not hide the failed full run."""
    head = f"{7:040d}"
    label = {**gates_run(2, head, conclusion="success"), "display_title": f"{watchdog.LABEL_RUN}docs"}
    assert stalled((pull(7),), gates_run(1, head), label) == [1]
    mirror = importlib.util.spec_from_file_location("gates_mirror_for_test", REAL_REPO / ".github" / "gates_mirror.py")
    module = importlib.util.module_from_spec(mirror)
    mirror.loader.exec_module(module)
    assert watchdog.LABEL_RUN == module.LABEL_RUN


def run_step(tmp_path: Path, pulls: list[dict], runs: list[dict] | None = None, fail: str | None = None,
             name: str = STEP, more: list | None = None,
             extra: dict[str, str] | None = None) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """A step's command as GitHub runs it (bash -e, pipefail) in a folder with main's script, gh faked."""
    fake, bin_, work = tmp_path / "fake", tmp_path / "bin", tmp_path / "work"
    for folder in (fake, bin_, work / ".github"):
        folder.mkdir(parents=True)
    (work / ".github" / "review_watchdog.py").write_text((REAL_REPO / ".github" / "review_watchdog.py").read_text())
    rules = [("claude-code-review.yml/runs", json.dumps({"workflow_runs": runs or []}), 0),
             ("api graphql", json.dumps({"data": {"repository": {"pullRequests": {"nodes": pulls}}}}), 0)]
    if fail:
        rules.insert(0, (fail, "", 1))
    rules[:0] = more or []
    (fake / "rules.json").write_text(json.dumps(rules))
    if name != STEP:  # the review step wrote the pull requests
        (work / "pulls.json").write_text(rules[-1][1])
    (fake / "log").write_text("")
    (bin_ / "gh").write_text(LOGGING_GH)
    (bin_ / "gh").chmod(0o755)
    (bin_ / "python3").symlink_to(sys.executable)
    env = {"PATH": f"{bin_}:/usr/bin:/bin", "FAKE": str(fake), "GITHUB_REPOSITORY": "owner/repo", "GH_TOKEN": "token",
           "OWNER": OWNER, "MAIN": "main", "REVIEWER": "maurolopes-reviewer[bot]", "DISPATCH": "dispatch-token", **(extra or {})}
    done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", COMMANDS[name]],
                          cwd=work, env=env, capture_output=True, text=True, check=False)
    return done, (fake / "log").read_text().splitlines()


def test_the_step_comments_with_the_marker_then_starts_the_review(tmp_path: Path):
    # the step reads the real clock (`date`): times well in the past
    past = {"pushed": "2026-01-01T00:00:00Z", "opened": "2026-01-01T00:00:00Z"}
    done, calls = run_step(tmp_path / "one", [pull(7, **past), pull(8, verdict=True, **past),
                                              pull(9, reviews=(approve(9),), **past)])
    assert done.returncode == 0, done.stderr
    comments = [c for c in calls if c.startswith("pr comment")]
    assert len(comments) == 2 and comments[0].startswith("pr comment 7 ") and comments[1].startswith("pr comment 9 ")
    assert f"<!-- review-watchdog:dispatch:{7:040d} -->" in comments[0] and "started one" in comments[0]
    assert "add the label owner-approved" in comments[1] and f"approve-note:{9:040d}" in comments[1]
    starts = [c for c in calls if c.startswith("workflow run")]
    assert starts == ["workflow run claude-code-review.yml -R owner/repo --ref main -f pr=7"], "a dispatch for 7 only"
    assert calls.index(comments[0]) < calls.index(starts[0]), "the comment first: it is the head's state"
    tokens = (tmp_path / "one" / "fake" / "tokens").read_text().splitlines()
    assert all(t.startswith("dispatch-token ") for t in tokens if " workflow run " in f" {t} "), "GitHub Actions' token starts it"
    assert all(t.startswith("token ") for t in tokens if " pr comment " in f" {t} "), "the reviewer app's token comments"
    # Listing the runs needs Actions read, which only GitHub Actions' token has here
    assert any(t.startswith("dispatch-token ") and "claude-code-review.yml/runs" in t for t in tokens)
    assert any(t.startswith("token ") and t.split()[1:3] == ["api", "graphql"] for t in tokens), "the app reads the pulls"


def test_the_step_reads_the_failed_runs_jobs_then_comments_and_reruns_the_failed_report(tmp_path: Path):
    """GitHub Actions' token reads the jobs and reruns the failed ones of the run; the reviewer app comments."""
    past = {"pushed": "2026-01-01T00:00:00Z", "opened": "2026-01-01T00:00:00Z"}
    stuck = pull(7, verdict="IN_PROGRESS", reviews=(verdict_review(7, when="2026-01-01T01:00:00Z"),), **past)
    failed = run(7, status="completed", conclusion="failure", run_id=99)
    done, calls = run_step(tmp_path / "one", [stuck], runs=[failed], more=[("runs/99/jobs", json.dumps(jobs("report")), 0)])
    assert done.returncode == 0, done.stderr
    comments = [c for c in calls if c.startswith("pr comment")]
    assert len(comments) == 1 and "runs the failed jobs of run 99 again" in comments[0] and \
        f"<!-- review-watchdog:rerun-report:{7:040d} -->" in comments[0]
    reruns = [c for c in calls if c.startswith("run rerun")]
    assert reruns == ["run rerun 99 --failed -R owner/repo"]
    assert calls.index(comments[0]) < calls.index(reruns[0]), "the comment first: it is the head's state"
    assert not any(c.startswith("workflow run") for c in calls), "no second review"
    tokens = (tmp_path / "one" / "fake" / "tokens").read_text().splitlines()
    assert any(t.startswith("dispatch-token ") and "runs/99/jobs" in t for t in tokens), "Actions read: GitHub's token"
    assert all(t.startswith("dispatch-token ") for t in tokens if " run rerun " in f" {t} ")
    done, calls = run_step(tmp_path / "unread", [stuck], runs=[failed], more=[("runs/99/jobs", "", 1)])
    assert done.returncode == 0, done.stderr
    assert not any(c.startswith(("pr comment", "run rerun")) for c in calls), "jobs unread: the next pass decides"


def test_the_step_starts_a_failed_review_again_with_one_comment_that_it_creates_then_edits(tmp_path: Path):
    past = {"pushed": "2026-01-01T00:00:00Z", "opened": "2026-01-01T00:00:00Z"}
    failed = run(7, status="completed", conclusion="failure", run_id=99)
    more = [("runs/99/jobs", json.dumps(jobs("review", "report")), 0)]
    done, calls = run_step(tmp_path / "one", [failed_head(**past)], runs=[failed], more=more)
    assert done.returncode == 0, done.stderr
    comments = [c for c in calls if c.startswith("pr comment")]
    assert len(comments) == 1 and "try 1 of 10" in comments[0] and f"redispatch:{7:040d}:1:" in comments[0]
    assert [c for c in calls if c.startswith("workflow run")] == ["workflow run claude-code-review.yml -R owner/repo --ref main -f pr=7"]
    old = retry(1, "2026-01-01T00:00:00+00:00")
    done, calls = run_step(tmp_path / "two", [failed_head(comments=(old,), **past)], runs=[failed], more=more)
    assert done.returncode == 0, done.stderr
    edits = [c for c in calls if c.startswith("api -X PATCH repos/owner/repo/issues/comments/4242")]
    assert len(edits) == 1 and "try 2 of 10" in edits[0] and f"redispatch:{7:040d}:2:" in edits[0]
    assert not any(c.startswith("pr comment") for c in calls), "one comment: the next try edits it"
    assert any(c.startswith("workflow run") for c in calls)


def test_a_failed_comment_starts_no_review(tmp_path: Path):
    """Without the comment the next run would not know of the dispatch, and would start the review again."""
    done, calls = run_step(tmp_path / "fail", [pull(7, pushed="2026-01-01T00:00:00Z", opened="2026-01-01T00:00:00Z")],
                           fail="pr comment")
    assert done.returncode == 0, done.stderr
    assert not any(c.startswith("workflow run") for c in calls) and "comment failed" in done.stdout


def test_a_failed_dispatch_a_failed_report_rerun_and_a_reply_that_is_no_json_only_warn(tmp_path: Path):
    """The shell's warnings stay: the step goes on, exits 0, and says what to do by hand (the same-warnings rule)."""
    past = {"pushed": "2026-01-01T00:00:00Z", "opened": "2026-01-01T00:00:00Z"}
    done, calls = run_step(tmp_path / "dispatch", [pull(7, **past)], fail="workflow run")
    assert done.returncode == 0 and "the review did not start: start it by hand" in done.stdout
    assert any(c.startswith("pr comment 7 ") for c in calls), "the comment came first and stays"
    stuck = pull(7, verdict="IN_PROGRESS", reviews=(verdict_review(7, when="2026-01-01T01:00:00Z"),), **past)
    failed = run(7, status="completed", conclusion="failure", run_id=99)
    done, calls = run_step(tmp_path / "rerun", [stuck], runs=[failed], fail="run rerun",
                           more=[("runs/99/jobs", json.dumps(jobs("report")), 0)])
    assert done.returncode == 0 and "the rerun of review run 99 failed: rerun its failed jobs by hand" in done.stdout
    done, calls = run_step(tmp_path / "json", [stuck], runs=[failed], more=[("runs/99/jobs", "not json", 0)])
    assert done.returncode == 0 and "review run 99: its jobs were not read" in done.stdout
    assert not any(c.startswith(("pr comment", "run rerun")) for c in calls)


def test_the_error_text_of_a_failed_gh_call_reaches_the_steps_log_next_to_the_warning(monkeypatch, capsys):
    """The stderr of gh went to the step's log when the shell ran gh. A dispatch that GitHub refuses (HTTP 403)
    keeps its reason there, and a read that fails prints it once."""
    def refuse(argv, **kwargs):
        ok = argv[1:3] == ["pr", "comment"]  # the comment works, the dispatch and the reads do not
        return subprocess.CompletedProcess(argv, 0 if ok else 1, "", "" if ok else "HTTP 403: Resource not accessible\n")
    monkeypatch.setattr(watchdog.subprocess, "run", refuse)
    action = {"pr": 7, "head": "a" * 40, "action": "dispatch", "marker": "m"}
    watchdog.act({"GITHUB_REPOSITORY": "owner/repo", "MAIN": "main", "DISPATCH": "t"}, action)
    seen = capsys.readouterr()
    assert "HTTP 403: Resource not accessible" in seen.err and "the review did not start" in seen.out
    assert watchdog.watch({"GITHUB_REPOSITORY": "owner/repo"}, NOW) == 1
    assert capsys.readouterr().err.count("HTTP 403") == 1, "once, not twice"


def test_an_unknown_action_warns_and_calls_nothing(capsys):
    watchdog.act({"GITHUB_REPOSITORY": "owner/repo", "MAIN": "main"}, {"pr": 7, "head": "a" * 40, "action": "bogus", "marker": "m"})
    assert "::warning::unknown action bogus" in capsys.readouterr().out


def test_the_step_reruns_only_a_stalled_gates_run_that_has_no_job(tmp_path: Path):
    """The rule picks the runs; the step reruns the whole run only when it has no job, so a red gate stays red."""
    past = {"pushed": "2026-01-01T00:00:00Z", "opened": "2026-01-01T00:00:00Z"}
    gates = {"workflow_runs": [gates_run(11, f"{7:040d}", ended="2026-01-01T01:00:00Z"),
                               gates_run(12, f"{8:040d}", ended="2026-01-01T01:00:00Z")]}
    more = [("gates.yml/runs", json.dumps(gates), 0), ("runs/11/jobs", "0", 0), ("runs/12/jobs", "2", 0)]
    done, calls = run_step(tmp_path / "gates", [pull(7, **past), pull(8, **past)], name=GATES_STEP, more=more)
    assert done.returncode == 0, done.stderr
    assert [c for c in calls if c.startswith("run rerun")] == ["run rerun 11 -R owner/repo"], "run 12 ran its jobs"
    assert "gates run 11 had no job" in done.stdout
    tokens = (tmp_path / "gates" / "fake" / "tokens").read_text().splitlines()
    assert all(t.startswith("token ") for t in tokens), "GitHub Actions' token (the step's GH_TOKEN), never the app's"
    done, calls = run_step(tmp_path / "fail", [pull(7, **past)], name=GATES_STEP, fail="run rerun", more=more)
    assert done.returncode == 0 and "rerun it by hand" in done.stdout, "a failed rerun warns, and the step goes on"


def test_the_gates_step_reads_the_runs_of_gates_workflow(tmp_path: Path):
    """Another product names its own gates workflow (GATES_WORKFLOW); the default is this product's gates.yml."""
    past = {"pushed": "2026-01-01T00:00:00Z", "opened": "2026-01-01T00:00:00Z"}
    gates = {"workflow_runs": [gates_run(11, f"{7:040d}", ended="2026-01-01T01:00:00Z")]}
    more = [("workflows/checks.yml/runs", json.dumps(gates), 0), ("runs/11/jobs", "0", 0)]
    done, calls = run_step(tmp_path / "other", [pull(7, **past)], name=GATES_STEP, more=more,
                           extra={"GATES_WORKFLOW": "checks.yml"})
    assert done.returncode == 0, done.stderr
    assert [c for c in calls if c.startswith("run rerun")] == ["run rerun 11 -R owner/repo"]
    assert not any("gates.yml" in c for c in calls)


def test_the_workflow_runs_mains_code_every_15_minutes_and_writes_no_check():
    flow = yaml.safe_load(WATCHDOG.read_text())
    triggers = flow[True]  # YAML 1.1 reads the key `on` as True
    assert set(triggers) == {"schedule", "workflow_run", "workflow_dispatch"}, "never a pull request's code"
    assert triggers["workflow_run"] == {"workflows": ["gates", "Claude Code Review"], "types": ["completed"]}
    assert "'cancelled'" in flow["jobs"]["watch"]["if"], "a cancelled run starts no pass"
    assert flow["concurrency"] == {"group": "review-watchdog", "cancel-in-progress": False}, "one pass at a time"
    minutes = triggers["schedule"][0]["cron"].split()[0].split(",")
    assert len(minutes) == 4 and all(int(b) - int(a) == 15 for a, b in pairwise(minutes))
    job = flow["jobs"]["watch"]
    assert job["permissions"] == {"contents": "read", "actions": "write"}, "no checks or pull requests write"
    token = next(s for s in job["steps"] if s.get("id") == "token")["with"]
    assert {k: v for k, v in token.items() if k.startswith("permission-")} == \
        {"permission-pull-requests": "write", "permission-contents": "read", "permission-checks": "read"}, \
        "the app's token: comments, and reading the head commit"
    for step in job["steps"]:
        assert "--add-label" not in step.get("run", "") and "labels" not in step.get("run", ""), "never a label"
    gates = next(s for s in job["steps"] if s.get("name") == GATES_STEP)
    assert gates["env"] == {"GH_TOKEN": "${{ github.token }}"} and gates["if"] == "${{ !cancelled() }}", \
        "GitHub Actions' token reruns; a failed review step does not stop the gates' rerun"


def test_each_step_only_calls_mains_script_which_needs_no_other_file():
    """The logic of both steps is in review_watchdog.py, so a change of the rules needs no workflow patch. The
    checkout takes that one file, and the script reads nothing else of the repository (standard library only)."""
    job = yaml.safe_load(WATCHDOG.read_text())["jobs"]["watch"]
    login = 'echo "REVIEWER=${SLUG}[bot]" >> "$GITHUB_ENV"'  # the reviewer app's login from its token: test_ci.py
    assert {s["name"]: s["run"] for s in job["steps"] if "run" in s and s["run"].strip() != login} == COMMANDS
    checkout = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout@"))
    assert checkout["with"]["sparse-checkout"] == ".github/review_watchdog.py"


def test_a_failed_read_ends_the_watch_with_gh_s_code_and_no_comment(tmp_path: Path):
    """The shell's `set -e` ended the step at a failed read: the pull requests, or the review workflow's runs."""
    past = {"pushed": "2026-01-01T00:00:00Z", "opened": "2026-01-01T00:00:00Z"}
    for part in ("api graphql", "claude-code-review.yml/runs"):
        done, calls = run_step(tmp_path / part[:6], [pull(7, **past)], fail=part)
        assert done.returncode == 1, (part, done.stdout)
        assert not any(c.startswith(("pr comment", "workflow run")) for c in calls), part


def test_the_gates_step_reads_nothing_without_pulls_and_fails_on_a_failed_read(tmp_path: Path):
    """The step runs after a failed review step (`!cancelled()`), when pulls.json may be missing or empty."""
    work = tmp_path / "work"
    work.mkdir()
    done = subprocess.run([sys.executable, "-I", str(REAL_REPO / ".github" / "review_watchdog.py"), "rerun-gates"], cwd=work,
                          env={"GITHUB_REPOSITORY": "owner/repo", "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, check=False)
    assert done.returncode == 0 and "no pull requests read" in done.stdout
    (work / "pulls.json").write_text("")
    done = subprocess.run([sys.executable, "-I", str(REAL_REPO / ".github" / "review_watchdog.py"), "rerun-gates"], cwd=work,
                          env={"GITHUB_REPOSITORY": "owner/repo", "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, check=False)
    assert done.returncode == 0 and "no pull requests read" in done.stdout
    past = {"pushed": "2026-01-01T00:00:00Z", "opened": "2026-01-01T00:00:00Z"}
    done, calls = run_step(tmp_path / "read", [pull(7, **past)], name=GATES_STEP, fail="gates.yml/runs")
    assert done.returncode == 1 and not any(c.startswith("run rerun") for c in calls)
    done, calls = run_step(tmp_path / "jobs", [pull(7, **past)], name=GATES_STEP, fail="runs/11/jobs",
                           more=[("gates.yml/runs", json.dumps({"workflow_runs": [gates_run(11, f"{7:040d}", ended="2026-01-01T01:00:00Z")]}), 0)])
    assert done.returncode == 1 and not any(c.startswith("run rerun") for c in calls), "jobs unread: no rerun"


def waits(*pulls: dict, runs: tuple[dict, ...] = (), jobs: dict | None = None) -> int | None:
    found = watchdog.review_wait(pulls, runs, NOW, OWNER, BOT, jobs)
    return None if found is None else int(found.total_seconds() // 60)


def test_a_head_that_is_young_waits_the_minutes_that_its_age_lacks():
    """OWL-148: a pass on the end of a run came at 10 minutes, and the wait is 15."""
    assert waits(pull(7, pushed=FRESH)) == 5
    assert waits(pull(7, pushed="2026-11-05T11:59:30Z")) == 15, "the longest wait"
    assert waits(pull(7)) is None, "an old head has its action now"


def test_a_head_that_the_watchdog_does_not_act_on_has_no_wait():
    young = {"pushed": FRESH}
    assert waits(pull(7, verdict=True, **young)) is None, "its check `verdict` or `Under review` is there"
    assert waits(pull(7, draft=True, **young)) is None
    assert waits(pull(7, labels=("decide",), **young)) is None
    assert waits(pull(7, **young), runs=(run(7),)) is None, "a review runs"
    assert waits(pull(7, **young), runs=(run(None),)) is None, "a review that names no pull request may be this one's"


def test_the_wait_of_a_second_miss_a_young_report_and_the_soonest_head_count():
    assert waits(pull(7, comments=(said(7, "dispatch", FRESH),))) == 5, "the second miss comes 15 minutes after the dispatch"
    young_report = pull(7, verdict="IN_PROGRESS", reviews=(verdict_review(7, when="2026-11-05T11:55:00Z"),))
    assert waits(young_report, runs=(run(7, status="completed", conclusion="failure"),), jobs={"1": jobs("report")}) == 5
    assert waits(pull(7, pushed="2026-11-05T11:47:00Z"), pull(8, pushed=FRESH)) == 2, "the soonest"


def test_a_head_whose_action_is_due_now_is_not_waited_for():
    """The first pass acted for it, so the second pass would repeat nothing."""
    assert waits(pull(7), pull(8, pushed=FRESH)) == 5, "head 7 has its action now: only head 8 waits"


def test_the_next_try_of_a_failed_review_is_waited_for_up_to_30_minutes_and_nothing_else_is():
    """OWL-155: the tries come 30 minutes apart, so the sleep that stops at 15 minutes left the next try to the cron."""
    failed = run(7, status="completed", conclusion="failure")
    review_failed = {"1": jobs("review", "report")}

    def wait(when: str, **kwargs: object) -> int | None:
        found = watchdog.review_wait([failed_head(comments=(retry(3, when),))], [failed], NOW, OWNER, BOT, review_failed, **kwargs)  # type: ignore[arg-type]
        return None if found is None else int(found.total_seconds() // 60)
    assert wait("2026-11-05T11:50:00+00:00") == 20, "the last try was 10 minutes ago: 20 more, past the 15 of WAIT"
    assert wait("2026-11-05T11:31:00+00:00") == 1
    assert wait("2026-11-05T11:20:00+00:00") is None, "its try is due now: the first pass made it"
    assert wait("2026-11-05T11:50:00+00:00", retry_limit=watchdog.WAIT) is None, "the old limit"
    retried = failed_head(comments=(retry(3, "2026-11-05T11:50:00+00:00"),))
    soon = watchdog.review_wait([retried, pull(8, pushed=FRESH)], [failed], NOW, OWNER, BOT, review_failed)
    assert soon == timedelta(minutes=5), "the soonest: the young head's own wait"
    assert watchdog.review_wait([pull(8, pushed=FRESH)], [], NOW, OWNER, BOT, None, limit=timedelta(minutes=3)) is None, \
        "an action that is no `redispatch` keeps the limit of WAIT"


def test_the_workflow_s_timeout_covers_the_longest_sleep_and_the_gates_step():
    """OWL-155: the review sleep reaches RETRY_EVERY, then the gates step may sleep RETRY_WAIT."""
    job = yaml.safe_load(WATCHDOG.read_text())["jobs"]["watch"]
    needed = (watchdog.RETRY_EVERY + watchdog.RETRY_WAIT).total_seconds() / 60
    assert job["timeout-minutes"] >= needed + 2, "two minutes for the reads, the comments and the starts"


class FakeGh:
    """gh as `watch` and `rerun-gates` call it: the replies by a part of the arguments, each call logged."""

    def __init__(self, replies: dict[str, str]):
        self.replies, self.calls = replies, []

    def __call__(self, *args: str, token: str | None = None) -> subprocess.CompletedProcess[str]:
        line = " ".join(args)
        self.calls.append(line)
        out = next((v for k, v in self.replies.items() if k in line), "")
        return subprocess.CompletedProcess(args, 0, out, "")


def graphql(*pulls: dict) -> str:
    return json.dumps({"data": {"repository": {"pullRequests": {"nodes": list(pulls)}}}})


def test_a_pass_on_a_run_end_sleeps_until_the_wait_of_a_head_then_makes_one_more_pass(monkeypatch, tmp_path: Path):
    gh = FakeGh({"api graphql": graphql(pull(7, pushed=FRESH)), "claude-code-review.yml/runs": json.dumps({"workflow_runs": []})})
    monkeypatch.setattr(watchdog, "gh", gh)
    slept: list[float] = []
    env = {"GITHUB_REPOSITORY": "owner/repo", "OWNER": OWNER, "REVIEWER": BOT, "MAIN": "main", "GITHUB_EVENT_NAME": "workflow_run"}

    later = NOW + timedelta(minutes=5)  # the second pass's time: the head is then 15 minutes old
    assert watchdog.watch(env, NOW, tmp_path, sleep=slept.append, clock=lambda: later) == 0
    assert slept == [300.0], "5 minutes: the head's wait"
    assert sum(c.startswith("api graphql") for c in gh.calls) == 2, "the second pass reads everything again"


def test_the_second_pass_acts_when_the_head_is_old_enough(monkeypatch, tmp_path: Path):
    gh = FakeGh({"api graphql": graphql(pull(7, pushed=FRESH)), "claude-code-review.yml/runs": json.dumps({"workflow_runs": []})})
    monkeypatch.setattr(watchdog, "gh", gh)
    env = {"GITHUB_REPOSITORY": "owner/repo", "OWNER": OWNER, "REVIEWER": BOT, "MAIN": "main", "GITHUB_EVENT_NAME": "workflow_run"}
    assert watchdog.watch(env, NOW, tmp_path, sleep=lambda _: None, clock=lambda: NOW + timedelta(minutes=5)) == 0
    assert [c for c in gh.calls if c.startswith("workflow run")] == [
        "workflow run claude-code-review.yml -R owner/repo --ref main -f pr=7"], "dispatched once, by the second pass"
    assert sum("pr comment" in c for c in gh.calls) == 1


def test_a_cron_pass_and_a_pass_with_nothing_to_wait_for_never_sleep(monkeypatch, tmp_path: Path):
    runs = {"claude-code-review.yml/runs": json.dumps({"workflow_runs": []})}
    env = {"GITHUB_REPOSITORY": "owner/repo", "OWNER": OWNER, "REVIEWER": BOT, "MAIN": "main"}

    def no_sleep(seconds: float) -> None:
        raise AssertionError(f"slept {seconds}")

    monkeypatch.setattr(watchdog, "gh", FakeGh({"api graphql": graphql(pull(7, pushed=FRESH)), **runs}))
    assert watchdog.watch(env | {"GITHUB_EVENT_NAME": "schedule"}, NOW, tmp_path, sleep=no_sleep) == 0
    monkeypatch.setattr(watchdog, "gh", FakeGh({"api graphql": graphql(pull(7, verdict=True, pushed=FRESH)), **runs}))
    assert watchdog.watch(env | {"GITHUB_EVENT_NAME": "workflow_run"}, NOW, tmp_path, sleep=no_sleep) == 0


def test_a_failed_read_makes_no_second_pass(monkeypatch, tmp_path: Path):
    def broken(*args: str, token: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 4, "", "boom")

    monkeypatch.setattr(watchdog, "gh", broken)
    env = {"GITHUB_REPOSITORY": "owner/repo", "OWNER": OWNER, "REVIEWER": BOT, "GITHUB_EVENT_NAME": "workflow_run"}
    assert watchdog.watch(env, NOW, tmp_path, sleep=lambda _: 1 / 0) == 4


def test_the_gates_step_waits_once_for_a_run_that_failed_with_no_job_then_reruns_it(monkeypatch, tmp_path: Path):
    recent = gates_run(11, f"{7:040d}", ended="2026-11-05T11:58:00Z")  # 2 minutes before NOW: gates-retry has its turn
    gh = FakeGh({"gates.yml/runs": json.dumps({"workflow_runs": [recent]}), "runs/11/jobs": "0"})
    monkeypatch.setattr(watchdog, "gh", gh)
    (tmp_path / "pulls.json").write_text(graphql(pull(7)))
    slept: list[float] = []
    clock = iter([NOW, NOW + timedelta(minutes=3)])
    env = {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_EVENT_NAME": "workflow_run"}
    assert watchdog.rerun_gates(env, tmp_path, sleep=slept.append, clock=lambda: next(clock)) == 0
    assert slept == [180.0] and "run rerun 11 -R owner/repo" in gh.calls
    gh.calls.clear()
    slept.clear()
    clock = iter([NOW, NOW])
    assert watchdog.rerun_gates(env | {"GITHUB_EVENT_NAME": "schedule"}, tmp_path, sleep=slept.append,
                                clock=lambda: next(clock)) == 0
    assert slept == [] and "run rerun 11 -R owner/repo" not in gh.calls, "a cron pass waits for nothing"


def test_the_gates_step_does_not_wait_for_a_red_gate(monkeypatch, tmp_path: Path):
    recent = gates_run(11, f"{7:040d}", ended="2026-11-05T11:58:00Z")
    gh = FakeGh({"gates.yml/runs": json.dumps({"workflow_runs": [recent]}), "runs/11/jobs": "3"})
    monkeypatch.setattr(watchdog, "gh", gh)
    (tmp_path / "pulls.json").write_text(graphql(pull(7)))
    env = {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_EVENT_NAME": "workflow_run"}
    assert watchdog.rerun_gates(env, tmp_path, sleep=lambda _: 1 / 0, clock=lambda: NOW) == 0
    assert not any(c.startswith("run rerun") for c in gh.calls)


def test_a_failed_second_read_of_the_gates_runs_returns_gh_s_code_and_reruns_nothing(monkeypatch, tmp_path: Path):
    recent = gates_run(11, f"{7:040d}", ended="2026-11-05T11:58:00Z")
    gh = FakeGh({"gates.yml/runs": json.dumps({"workflow_runs": [recent]}), "runs/11/jobs": "0"})
    reads = []

    def second_fails(*args: str, token: str | None = None) -> subprocess.CompletedProcess[str]:
        if "gates.yml/runs" in " ".join(args):
            reads.append(args)
            if len(reads) == 2:
                gh.calls.append(" ".join(args))
                return subprocess.CompletedProcess(args, 6, "", "boom")
        return gh(*args, token=token)

    monkeypatch.setattr(watchdog, "gh", second_fails)
    (tmp_path / "pulls.json").write_text(graphql(pull(7)))
    env = {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_EVENT_NAME": "workflow_run"}
    assert watchdog.rerun_gates(env, tmp_path, sleep=lambda _: None, clock=lambda: NOW) == 6
    assert not any(c.startswith("run rerun") for c in gh.calls)


def test_a_run_of_an_outdated_head_is_never_rerun_after_a_sleep(monkeypatch, tmp_path: Path):
    """R1-1: the head B pushed during the sleep has a newer run in the same group: a rerun of A's run would cancel it."""
    old = gates_run(11, f"{7:040d}", ended="2026-11-05T11:50:00Z", number=7)
    new = gates_run(12, f"{8:040d}", ended=OLD, status="in_progress", conclusion=None, number=7)  # type: ignore[arg-type]
    assert stalled((pull(7),), old, new) == [], "head 7's run is outdated: the pulls were read before head 8 was pushed"
    assert stalled((pull(7), pull(8)), old, new) == [], "also when the pulls know both heads"
    assert stalled((pull(7),), old) == [11], "no newer run: it counts"
    other = gates_run(13, f"{9:040d}", ended=OLD, number=9)
    assert stalled((pull(7), pull(9)), old, other) == [11, 13], "another pull request's run does not count"


def test_a_failed_second_read_leaves_no_old_pulls_for_the_gates_step(monkeypatch, tmp_path: Path):
    reads = []

    def second_fails(*args: str, token: str | None = None) -> subprocess.CompletedProcess[str]:
        if "api graphql" in " ".join(args):
            reads.append(args)
            if len(reads) == 2:
                return subprocess.CompletedProcess(args, 6, "", "boom")
            return subprocess.CompletedProcess(args, 0, graphql(pull(7, pushed=FRESH)), "")
        return subprocess.CompletedProcess(args, 0, json.dumps({"workflow_runs": []}), "")

    monkeypatch.setattr(watchdog, "gh", second_fails)
    env = {"GITHUB_REPOSITORY": "owner/repo", "OWNER": OWNER, "REVIEWER": BOT, "MAIN": "main", "GITHUB_EVENT_NAME": "workflow_run"}
    assert watchdog.watch(env, NOW, tmp_path, sleep=lambda _: None, clock=lambda: NOW) == 6
    assert not (tmp_path / "pulls.json").exists()


def test_a_ready_pull_request_with_a_conflict_and_no_verdict_is_sent_back_once_per_head_and_gets_no_approve_note():
    """OWL-160: GitHub runs no workflow for it, so no review can start. The watchdog starts the branch update."""
    conflict = {"mergeable": "CONFLICTING"}
    assert choose(pull(7, **conflict)) == [(7, "conflict")], "no `dispatch`: a review cannot run"
    assert choose(pull(7, reviews=(approve(7),), **conflict)) == [(7, "conflict")], "no `approve-note` on a head with a conflict"
    assert choose(pull(7, labels=("merge-needed",), **conflict)) == [(7, "conflict")], "the branch update takes the label off"
    assert choose(pull(7, comments=(said(7, "conflict"),), **conflict)) == [], "once per head"
    assert choose(pull(7, comments=(said(7, "conflict", head="f" * 40),), **conflict)) == [(7, "conflict")], "a new head again"
    assert choose(pull(7, comments=(said(7, "conflict", login=OWNER),), **conflict)) == [(7, "conflict")], "only the bot's comment counts"
    assert choose(pull(7, labels=("decide",), **conflict)) == [], "it waits on the owner"
    assert choose(pull(7, draft=True, **conflict)) == []
    assert choose(pull(7, verdict=True, **conflict)) == [], "a head with a verdict is the branch update's, as an approved one"
    assert choose(pull(7, pushed=FRESH, **conflict)) == [], "the head is young: wait as for a review"
    assert choose(pull(7, mergeable="UNKNOWN")) == [(7, "dispatch")], "GitHub has not computed it: the old rule"


def test_the_step_comments_and_starts_the_branch_update_for_a_conflict(tmp_path: Path):
    past = {"pushed": "2026-01-01T00:00:00Z", "opened": "2026-01-01T00:00:00Z"}
    done, calls = run_step(tmp_path / "one", [pull(7, mergeable="CONFLICTING", **past)])
    assert done.returncode == 0, done.stderr
    comments = [c for c in calls if c.startswith("pr comment")]
    assert len(comments) == 1 and f"<!-- review-watchdog:conflict:{7:040d} -->" in comments[0] and "conflicts with main" in comments[0]
    starts = [c for c in calls if c.startswith("workflow run")]
    assert starts == ["workflow run branch-update.yml -R owner/repo --ref main"], "the branch update, not a review"
    tokens = (tmp_path / "one" / "fake" / "tokens").read_text().splitlines()
    assert all(t.startswith("dispatch-token ") for t in tokens if " workflow run " in f" {t} ")


# --- A missing required check (OWL-164): an approved pull request with auto-merge on, blocked for 30 minutes ---
REQUIRED = {"python", "leak", "verdict"}
GATES, LEAK = "gates.yml", "leak.yml"


def gated(number: int, *, has: tuple[str, ...] = ("leak",), rollup: list[dict] | None = None, blocked: str = OLD,
          state: str = "BLOCKED", auto: bool = True, verdict: bool = True, labels: tuple[str, ...] = (),
          comments: tuple[dict, ...] = (), draft: bool = False) -> dict:
    """An approved pull request: its check `verdict` passed at `blocked`, auto-merge on, and a check rollup that holds the
    checks in `has` (each passed), or the contexts of `rollup`."""
    found = pull(number, verdict="COMPLETED" if verdict else False, conclusion="success" if verdict else None, labels=labels,
                 comments=comments, draft=draft)
    if verdict:
        found["headRef"]["target"]["checkSuites"]["nodes"][0]["checkRuns"]["nodes"][0]["completedAt"] = blocked
    contexts = rollup if rollup is not None else [{"name": n, "status": "COMPLETED", "conclusion": "SUCCESS"} for n in has]
    found["mergeStateStatus"] = state
    found["autoMergeRequest"] = {"enabledAt": blocked} if auto else None
    found["commits"] = {"nodes": [{"commit": {"oid": f"{number:040d}", "statusCheckRollup": {"contexts": {"nodes": contexts}}}}]}
    return found


def wf(run_id: int, event: str = "pull_request", conclusion: str | None = "failure", attempt: int = 1,
       status: str = "completed", number: int = 7, created: str = OLD, started: str | None = None) -> dict:
    return {"id": run_id, "event": event, "status": status, "conclusion": conclusion, "run_attempt": attempt,
            "head_sha": f"{number:040d}", "created_at": created, "run_started_at": started or created}


def tried(number: int, count: int, when: str) -> dict:
    marker = watchdog.RECHECK_MARKER.format(head=f"{number:040d}", count=count, time=when)
    return {"databaseId": 99, "author": {"login": BOT}, "body": f"Some words.\n{marker}", "createdAt": when}


def recheck(*pulls: dict, runs: dict | None = None, required: set[str] = REQUIRED) -> list[dict]:
    heads = {f"{p['number']:040d}": (runs or {}) for p in pulls}
    return watchdog.recheck_actions(pulls, required, heads, NOW, BOT)


def test_an_approved_head_blocked_with_python_only_from_a_dispatch_run_gets_the_label_recheck():
    """The outage of 2026-12-07: the manual run of `gates` passed on the head, but the pull request does not count it."""
    [action] = recheck(gated(7), runs={GATES: [wf(5, event="workflow_dispatch", conclusion="success")], LEAK: []})
    assert (action["pr"], action["action"], action["checks"], action["runs"], action["try"]) == (7, "recheck", ["python"], [], 1)
    assert action["marker"] == watchdog.RECHECK_MARKER.format(head=f"{7:040d}", count=1, time=NOW.isoformat())
    assert action["comment"] == 0 and action["stale"] is False


def test_each_check_of_gates_checks_has_the_gates_workflow_for_the_recheck_pass():
    """OWL-174: a product's `web` job beside `python` in one gates workflow is rechecked, and a red `web` is red."""
    assert watchdog.recheck_workflows({}) == {"python": GATES, "web": GATES, "leak": LEAK}
    assert watchdog.recheck_workflows({"GATES_CHECKS": "unit lint", "GATES_WORKFLOW": "c.yml"}) == \
        {"python": "c.yml", "unit": "c.yml", "lint": "c.yml", "leak": LEAK}
    workflows = watchdog.recheck_workflows({})
    required = {"python", "web", "leak", "verdict"}
    queued = [{"name": "python", "status": "COMPLETED", "conclusion": "SUCCESS"}, {"name": "leak", "status": "COMPLETED", "conclusion": "SUCCESS"},
              {"name": "web", "status": "QUEUED"}]
    heads = {f"{7:040d}": {GATES: [wf(5, status="queued", conclusion=None)]}}
    [action] = watchdog.recheck_actions([gated(7, rollup=queued)], required, heads, NOW, BOT, workflows)
    assert action["action"] == "recheck" and action["checks"] == ["web"]
    red = gated(7, rollup=[{"databaseId": 9, "name": "web", "status": "COMPLETED", "conclusion": "FAILURE"}])
    assert watchdog.red_checks(red) & set(workflows) & required == {"web"}
    assert watchdog.recheck_actions([red], required, heads, NOW, BOT, workflows) == [], "a red web: no label that runs it again"


def test_a_missing_check_whose_run_failed_in_attempt_1_is_rerun_and_gets_no_label():
    [action] = recheck(gated(7), runs={GATES: [wf(5, conclusion="startup_failure"), wf(4, conclusion="success")]})
    assert action["runs"] == [5], "the newest pull_request run"
    [both] = recheck(gated(7, has=()), runs={GATES: [wf(5)], LEAK: [wf(6, conclusion="failure")]})
    assert both["checks"] == ["leak", "python"] and both["runs"] == [6, 5]
    [one] = recheck(gated(7, has=()), runs={GATES: [wf(5)], LEAK: []})
    assert one["runs"] == [], "one check has no run to rerun: the label starts both"
    [again] = recheck(gated(7), runs={GATES: [wf(5, attempt=2)]})
    assert again["runs"] == [], "a rerun already failed: GitHub cannot rerun it, so the label"
    [running] = recheck(gated(7), runs={GATES: [wf(5, status="queued", conclusion=None)]})
    assert running["runs"] == [], "a run that never left the queue holds its group: the label starts a new one"


def test_two_missing_checks_of_one_workflow_rerun_its_run_once():
    """R1-1 of PR #97: `python` and `web` share gates.yml, so its failed run is one run to rerun, not two."""
    workflows = watchdog.recheck_workflows({})
    both = [{"name": "leak", "status": "COMPLETED", "conclusion": "SUCCESS"}]
    heads = {f"{7:040d}": {GATES: [wf(5, conclusion="startup_failure")]}}
    [action] = watchdog.recheck_actions([gated(7, rollup=both)], {"python", "web", "leak", "verdict"}, heads, NOW, BOT, workflows)
    assert action["checks"] == ["python", "web"] and action["runs"] == [5]


def test_a_run_in_progress_that_began_lately_is_not_cancelled_by_the_label():
    """R1-2 of PR #90: the owner's rerun, or gates-retry, is attempt 2 of a run created long ago, but it began a minute ago. The
    label's run would join its group and cancel it, so the pass waits RECHECK_WAIT from the run's start."""
    began = "2026-11-05T11:59:00Z"
    rerun = wf(5, status="in_progress", conclusion=None, attempt=2, started=began)  # created an hour ago, restarted a minute ago
    assert recheck(gated(7, rollup=[{"name": "python", "status": "IN_PROGRESS"}, {"name": "leak", "status": "COMPLETED", "conclusion": "SUCCESS"}]),
                   runs={GATES: [rerun]}) == []
    assert recheck(gated(7), runs={GATES: [wf(5, status="queued", conclusion=None, created=FRESH)]}) == [], "a queued run of 10 minutes"
    assert recheck(gated(7, comments=(tried(7, 2, OLD),)), runs={GATES: [rerun]}) == [], "no comment for the owner while it runs"
    old = wf(5, status="in_progress", conclusion=None, started="2026-11-05T11:30:00Z")
    assert [a["action"] for a in recheck(gated(7), runs={GATES: [old]})] == ["recheck"], "a run of 30 minutes counts as missing"
    done = wf(5, attempt=2, conclusion="failure", started=began)
    assert [a["action"] for a in recheck(gated(7), runs={GATES: [done]})] == ["recheck"], "a run that ended is no run in progress"
    dispatch = wf(6, event="workflow_dispatch", status="in_progress", conclusion=None, started=began)
    assert [a["action"] for a in recheck(gated(7), runs={GATES: [dispatch]})] == ["recheck"], "its group is another one"


def test_a_red_gate_beside_a_missing_one_gets_no_label_that_would_run_it_again():
    """R1-3 of PR #90: the label `recheck` starts every job of `gates` and `leak`, so a red `python` would run again and could
    merge with no owner's rerun. The newest check run of a name decides: a newer pass hides an older red run."""
    def run_of(name: str, conclusion: str, number: int) -> dict:
        return {"databaseId": number, "name": name, "status": "COMPLETED", "conclusion": conclusion}

    runs = {GATES: [], LEAK: []}
    assert recheck(gated(7, rollup=[run_of("python", "FAILURE", 10)]), runs=runs) == [], "`python` red, `leak` missing"
    assert recheck(gated(7, rollup=[run_of("leak", "TIMED_OUT", 10)]), runs=runs) == [], "`leak` red, `python` missing"
    assert recheck(gated(7, rollup=[{"context": "python", "state": "FAILURE"}]), runs=runs) == [], "a commit status in failure"
    assert recheck(gated(7, rollup=[run_of("python", "STARTUP_FAILURE", 10), run_of("python", "SUCCESS", 11)]), runs=runs)[0]["checks"] == ["leak"], \
        "an older red run beside a newer pass: the pass counts"
    assert recheck(gated(7, rollup=[run_of("python", "SUCCESS", 10), run_of("python", "FAILURE", 11)]), runs=runs) == [], "the newer run is red"
    cancelled = [run_of("python", "FAILURE", 10), run_of("python", "CANCELLED", 11)]
    assert [a["action"] for a in recheck(gated(7, rollup=cancelled), runs=runs)] == ["recheck"], "a newer cancelled run is no red run"
    assert recheck(gated(7, rollup=[run_of("web", "FAILURE", 10)]), runs=runs, required=REQUIRED)[0]["checks"] == ["leak", "python"], \
        "a red check that no workflow here writes is no reason to stop"


def test_a_head_with_every_required_check_done_gets_nothing_from_this_pass():
    assert recheck(gated(7, has=("python", "leak", "verdict")), runs={}) == []
    assert recheck(gated(7, has=("python", "leak")), runs={}) == [], "`verdict` is the reviewer's: it passed"
    assert recheck(gated(7, has=()), runs={}, required={"verdict", "web"}) == [], "a check that no workflow here writes"
    red = [{"name": "python", "status": "COMPLETED", "conclusion": "FAILURE"}, {"name": "leak", "status": "COMPLETED", "conclusion": "SUCCESS"}]
    assert recheck(gated(7, rollup=red), runs={}) == [], "a red gate is no miss: `gates-failed` has it"
    status = [{"context": "python", "state": "SUCCESS"}, {"name": "leak", "status": "COMPLETED", "conclusion": "SKIPPED"}]
    assert recheck(gated(7, rollup=status), runs={}) == []


def test_a_check_that_is_not_done_or_was_cancelled_counts_as_missing():
    """A `gates` run cancelled by hand leaves a cancelled `python`, and a queued run no completed one."""
    cases = [{"name": "python", "status": "COMPLETED", "conclusion": "CANCELLED"}, {"name": "python", "status": "QUEUED"},
             {"name": "python", "status": "COMPLETED", "conclusion": "STALE"}, {"context": "python", "state": "PENDING"}]
    for context in cases:
        rollup = [context, {"name": "leak", "status": "COMPLETED", "conclusion": "SUCCESS"}]
        assert [a["checks"] for a in recheck(gated(7, rollup=rollup), runs={GATES: []})] == [["python"]], context


def test_the_newest_run_of_a_check_decides_whether_it_is_done():
    """R1-6 of PR #90: GitHub reads a required check from the newest run (the measurement of option B). An older pass beside a
    newer run that waits (an outage run, or the run of a label in its own group) is no pass: the head stays BLOCKED."""
    def run_of(status: str, conclusion: str | None, number: int) -> dict:
        return {"databaseId": number, "name": "leak", "status": status, "conclusion": conclusion}

    python = {"name": "python", "status": "COMPLETED", "conclusion": "SUCCESS"}
    runs = {GATES: [], LEAK: []}
    for newer in (run_of("QUEUED", None, 11), run_of("COMPLETED", "CANCELLED", 11), run_of("IN_PROGRESS", None, 11)):
        rollup = [python, run_of("COMPLETED", "SUCCESS", 10), newer]
        assert recheck(gated(7, rollup=rollup), runs=runs)[0]["checks"] == ["leak"], newer
        assert recheck(gated(7, rollup=[newer, run_of("COMPLETED", "SUCCESS", 10), python]), runs=runs)[0]["checks"] == ["leak"], \
            "the order of the rollup is no order of the runs"
    healed = [python, run_of("COMPLETED", "CANCELLED", 10), run_of("COMPLETED", "SUCCESS", 11)]
    assert recheck(gated(7, rollup=healed), runs=runs) == [], "an older cancelled run beside a newer pass"
    assert recheck(gated(7, rollup=[python, run_of("QUEUED", None, 10), run_of("COMPLETED", "SUCCESS", 11)]), runs=runs) == []
    status = {"context": "leak", "state": "SUCCESS"}
    assert recheck(gated(7, rollup=[python, status, run_of("QUEUED", None, 11)]), runs=runs) == [], "a commit status stays as it was"


def test_a_pull_request_that_is_no_candidate_gets_nothing():
    runs = {GATES: [], LEAK: []}
    assert [a["action"] for a in recheck(gated(7), runs=runs)] == ["recheck"]
    assert recheck(gated(7, labels=("merge-needed",)), runs=runs) == [], "it waits on the owner"
    assert recheck(gated(7, labels=("decide",)), runs=runs) == []
    assert recheck(gated(7, verdict=False), runs=runs) == [], "no passed check `verdict`: the other passes of the watchdog"
    assert recheck(gated(7, auto=False), runs=runs) == [], "auto-merge off: nothing merges it anyway"
    assert recheck(gated(7, state="CLEAN"), runs=runs) == [] and recheck(gated(7, state="BEHIND"), runs=runs) == []
    assert recheck(gated(7, draft=True), runs=runs) == []
    assert recheck(gated(7, blocked=FRESH), runs=runs) == [], "blocked for 10 minutes: the checks may still come"
    assert recheck(gated(7, blocked="2026-11-05T11:31:00Z"), runs=runs) == [], "29 minutes"
    assert [a["action"] for a in recheck(gated(7, blocked="2026-11-05T11:30:00Z"), runs=runs)] == ["recheck"], "30 minutes"
    old_auto = gated(7, blocked=OLD)
    old_auto["autoMergeRequest"] = {"enabledAt": FRESH}
    assert recheck(old_auto, runs=runs) == [], "the wait counts from the later of the verdict and auto-merge"
    assert watchdog.recheck_actions([gated(7)], REQUIRED, {}, NOW, BOT) == [], "the runs of the head were not read: the next pass decides"
    assert watchdog.recheck_actions([gated(7)], REQUIRED, {"f" * 40: runs}, NOW, BOT) == []


def test_a_head_gets_two_tries_30_minutes_apart_then_one_comment_for_the_owner():
    runs = {GATES: [], LEAK: []}
    just = "2026-11-05T11:45:00Z"  # 15 minutes ago
    assert recheck(gated(7, comments=(tried(7, 1, just),)), runs=runs) == [], "the first try may still work"
    [second] = recheck(gated(7, comments=(tried(7, 1, "2026-11-05T11:30:00Z"),)), runs=runs)
    assert (second["action"], second["try"], second["comment"]) == ("recheck", 2, 99), "the one comment is edited"
    assert recheck(gated(7, comments=(tried(7, 2, just),)), runs=runs) == [], "the second try may still work"
    [miss] = recheck(gated(7, comments=(tried(7, 2, "2026-11-05T11:30:00Z"),)), runs=runs)
    assert (miss["action"], miss["marker"]) == ("recheck-miss", watchdog.MARKER.format(action="recheck-miss", head=f"{7:040d}"))
    done = said(7, "recheck-miss")
    assert recheck(gated(7, comments=(tried(7, 2, OLD), done)), runs=runs) == [], "once per head, and no label"
    assert [a["action"] for a in recheck(gated(7, comments=(tried(7, 2, OLD, ),), labels=("recheck",)), runs=runs)] == ["recheck-miss"]
    other = watchdog.RECHECK_MARKER.format(head="f" * 40, count=2, time=OLD)
    old_head = {"databaseId": 5, "author": {"login": BOT}, "body": other, "createdAt": OLD}
    assert [a["try"] for a in recheck(gated(7, comments=(old_head,)), runs=runs)] == [1], "a new head starts again"
    assert [a["try"] for a in recheck(gated(7, comments=(tried(7, 1, OLD) | {"author": {"login": OWNER}},)), runs=runs)] == [1]


def test_a_label_that_stayed_from_an_earlier_try_is_marked_stale():
    [action] = recheck(gated(7, labels=("recheck",)), runs={GATES: [], LEAK: []})
    assert action["stale"] is True


def test_the_required_checks_come_from_the_ruleset_of_the_branch():
    reply = [{"type": "deletion"}, {"type": "required_status_checks", "parameters": {"required_status_checks": [
        {"context": "python", "integration_id": 1}, {"context": "leak"}, {"context": "verdict"}]}}, {"type": "pull_request"}]
    assert watchdog.required_checks(reply) == REQUIRED
    assert watchdog.required_checks([{"type": "deletion"}]) == set()
    assert watchdog.required_checks({"message": "Not Found"}) is None and watchdog.required_checks(None) is None


def recheck_step(tmp_path: Path, *, runs: dict[str, list[dict]] | None = None, fail: str | None = None,
                 pulls: list[dict] | None = None, rules: str | None = None) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """The step with a pull request that has been blocked for a long time (the step reads the real clock)."""
    past = "2026-01-01T00:00:00Z"
    gone = gated(7, blocked=past)
    gone["headRef"]["target"]["checkSuites"]["nodes"][0]["createdAt"] = past
    more = [("rules/branches/main", rules if rules is not None else json.dumps(
        [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": c} for c in sorted(REQUIRED)]}}]), 0)]
    more += [(f"workflows/{name}/runs", json.dumps({"workflow_runs": found}), 0) for name, found in (runs or {}).items()]
    return run_step(tmp_path, pulls if pulls is not None else [gone], more=more if fail is None else [(fail, "", 1), *more])


def test_the_step_comments_then_reruns_the_failed_run_with_github_actions_token_and_adds_no_label(tmp_path: Path):
    done, calls = recheck_step(tmp_path, runs={GATES: [wf(5)], LEAK: []})
    assert done.returncode == 0, done.stderr
    comment, rerun = (next(c for c in calls if c.startswith(p)) for p in ("pr comment 7", "run rerun"))
    assert f"recheck:{7:040d}:1:" in comment and "try 1 of 2" in comment and "`python`" in comment
    assert rerun == "run rerun 5 -R owner/repo" and calls.index(comment) < calls.index(rerun), "the comment is the state: first"
    assert not any("/issues/7/labels" in c for c in calls), "a failed run that can be rerun needs no label"
    tokens = (tmp_path / "fake" / "tokens").read_text().splitlines()
    assert any(t.startswith("dispatch-token run rerun") for t in tokens), "GitHub Actions' token reruns"
    assert any(t.startswith("dispatch-token api repos/owner/repo/rules/branches/main") for t in tokens)
    assert any(f"head_sha={7:040d}" in t and t.startswith("dispatch-token") for t in tokens), "the runs of the head only"


def test_the_step_puts_the_label_recheck_on_with_the_reviewer_apps_token_and_takes_it_off(tmp_path: Path):
    """An app's label starts the workflows; the token of GitHub Actions does not."""
    done, calls = recheck_step(tmp_path, runs={GATES: [wf(5, event="workflow_dispatch", conclusion="success")]})
    assert done.returncode == 0, done.stderr
    add, remove = "api -X POST repos/owner/repo/issues/7/labels -f labels[]=recheck", "api -X DELETE repos/owner/repo/issues/7/labels/recheck"
    assert [c for c in calls if "/issues/7/labels" in c] == [add, remove]
    assert calls.index(next(c for c in calls if c.startswith("pr comment 7"))) < calls.index(add) < calls.index(remove)
    tokens = (tmp_path / "fake" / "tokens").read_text().splitlines()
    assert f"token {add}" in tokens and f"token {remove}" in tokens, "the reviewer app's token"
    assert not any(c.startswith("run rerun") for c in calls)


def test_a_rerun_that_github_refuses_gets_the_label_instead(tmp_path: Path):
    done, calls = recheck_step(tmp_path, runs={GATES: [wf(5)], LEAK: []}, fail="run rerun")
    assert done.returncode == 0 and "refused the rerun of run 5" in done.stdout, done.stdout
    assert [c for c in calls if "/issues/7/labels" in c] == ["api -X POST repos/owner/repo/issues/7/labels -f labels[]=recheck",
                                                   "api -X DELETE repos/owner/repo/issues/7/labels/recheck"]


def test_a_stale_label_comes_off_before_the_new_one_goes_on(tmp_path: Path):
    past = "2026-01-01T00:00:00Z"
    stale = gated(7, blocked=past, labels=("recheck",))
    stale["headRef"]["target"]["checkSuites"]["nodes"][0]["createdAt"] = past
    done, calls = recheck_step(tmp_path, runs={GATES: []}, pulls=[stale])
    assert [c.split()[2] for c in calls if "/issues/7/labels" in c] == ["DELETE", "POST", "DELETE"], done.stdout


def test_a_failed_label_or_removal_only_warns_and_the_third_miss_comments_once(tmp_path: Path):
    done, calls = recheck_step(tmp_path / "add", runs={GATES: []}, fail="-X POST")
    assert done.returncode == 0 and "was not added" in done.stdout and not any("-X DELETE" in c for c in calls)
    done, calls = recheck_step(tmp_path / "remove", runs={GATES: []}, fail="-X DELETE")
    assert done.returncode == 0 and "stays on" in done.stdout
    past = "2026-01-01T00:00:00Z"
    miss = gated(7, blocked=past, comments=(tried(7, 2, past),))
    miss["headRef"]["target"]["checkSuites"]["nodes"][0]["createdAt"] = past
    done, calls = recheck_step(tmp_path / "miss", runs={GATES: []}, pulls=[miss])
    assert done.returncode == 0 and [c for c in calls if c.startswith("pr comment")] and not any("/issues/7/labels" in c for c in calls)
    assert "recheck-miss" in next(c for c in calls if c.startswith("pr comment")) and "start them by hand" in done.stdout + "".join(calls)


def test_a_pass_with_no_candidate_reads_neither_the_rules_nor_the_runs(tmp_path: Path):
    done, calls = recheck_step(tmp_path, pulls=[pull(7, verdict=True, conclusion="success")])
    assert done.returncode == 0 and not any("rules/branches" in c or "workflows/gates" in c for c in calls)


def test_a_failed_read_of_the_rules_or_of_the_runs_leaves_the_pass_to_the_next_one(tmp_path: Path):
    for case, fail in (("rules", "rules/branches"), ("runs", "workflows/gates.yml/runs")):
        done, calls = recheck_step(tmp_path / case, runs={GATES: [], LEAK: []}, fail=fail)
        assert done.returncode == 0, done.stderr
        assert not any(c.startswith("pr comment") or "/issues/7/labels" in c for c in calls), case
    done, calls = recheck_step(tmp_path / "text", runs={GATES: []}, rules="not json")
    assert done.returncode == 0 and not any("/issues/7/labels" in c for c in calls) and "were not read" in done.stdout


def test_the_review_workflow_starts_nothing_for_the_label_recheck():
    """A label of the watchdog is no owner's Approved: `start` runs for `owner-approved` only, `carry` never for a label, and
    the other jobs need `start`."""
    review = yaml.safe_load((REAL_REPO / ".github" / "workflows" / "claude-code-review.yml").read_text())
    jobs = review["jobs"]
    assert "github.event.label.name == 'owner-approved'" in jobs["start"]["if"]
    assert "labeled" not in jobs["carry"]["if"]
    assert "start" in jobs["review"]["needs"] and "start" in jobs["report"]["needs"]
    assert "github.event.label.name != 'owner-approved'" in review["concurrency"]["group"], "a label has a group of its own"


def test_gates_and_leak_start_on_a_label_and_their_jobs_always_run():
    """`gates` and `leak` also start on `labeled`. A run for a label other than `recheck` has a group of its own, so it cancels no
    run of the head (a rerun that runs, a `recheck` run), and its jobs run under their own names (`python` copies the head's last full result since OWL-177, `leak` runs in full): no run writes a skipped
    `python` or `leak` (OWL-30: a skipped required check counts as passed; OWL-164, the owner's call, 2026-12-08: a skip under
    another name hid the passed check, because GitHub reads a required check from the newest run of its workflow)."""
    if not (REAL_REPO / ".workflow" / "agent_user.py").is_file():
        return  # gates.yml and leak.yml are a product's own: only the loop's repository checks them (OWL-171); a product's CI fails a skip (OWL-173)
    for name, base, gate in (("gates.yml", {"opened", "synchronize", "reopened"}, "python"),
                             ("leak.yml", {"opened", "synchronize", "reopened", "edited", "ready_for_review"}, "leak")):
        flow = yaml.safe_load((REAL_REPO / ".github" / "workflows" / name).read_text())
        assert set(flow[True]["pull_request"]["types"]) == base | {"labeled"}, name
        group = flow["concurrency"]["group"]
        assert "github.event.action == 'labeled' && github.event.label.name != 'recheck'" in group and "github.run_id" in group, name
        assert flow["concurrency"]["cancel-in-progress"] is True
        assert gate in flow["jobs"], name
        for job_id, job in flow["jobs"].items():
            assert "labeled" not in str(job.get("if", "")) and "label" not in str(job.get("name", "")), (name, job_id)


def test_a_skipped_run_is_no_newest_run():
    """R1-4 of PR #90: a newer `pull_request` run whose jobs all skipped holds no check, and must not hide the real run."""
    head = f"{7:040d}"
    pulls = (pull(7),)
    assert stalled(pulls, gates_run(1, head), gates_run(2, head, conclusion="skipped")) == [1], "the real run that failed at startup"
    assert stalled(pulls, gates_run(2, head, conclusion="skipped")) == []
    real, skipped = wf(5), wf(6, conclusion="skipped")
    assert watchdog.newest_run([real, skipped], f"{7:040d}") is real
    [action] = recheck(gated(7), runs={GATES: [real, skipped]})
    assert action["runs"] == [5], "the failed run is rerun: the skipped run did not hide it"


def test_a_rerun_in_progress_of_a_red_gate_is_not_cancelled_whatever_its_age():
    """R2-2 of PR #90: the owner's rerun of a red `python` is neither red nor, once old, a young run."""
    def run_of(name: str, status: str, conclusion: str | None, number: int) -> dict:
        return {"databaseId": number, "name": name, "status": status, "conclusion": conclusion}

    leak = run_of("leak", "COMPLETED", "SUCCESS", 9)
    old = wf(5, status="in_progress", conclusion=None, started="2026-11-05T10:00:00Z")
    rerun = [leak, run_of("python", "COMPLETED", "FAILURE", 10), run_of("python", "IN_PROGRESS", None, 11)]
    assert recheck(gated(7, rollup=rerun), runs={GATES: [old]}) == []
    plain = [leak, run_of("python", "IN_PROGRESS", None, 11)]
    assert [a["action"] for a in recheck(gated(7, rollup=plain), runs={GATES: [old]})] == ["recheck"], "no red run before it"


def test_an_old_rerun_in_progress_of_a_missing_check_gets_no_label_even_when_the_rollup_lost_the_red_run():
    """R1-1 of PR #106 (OWL-182): the rollup lists no red run, but the run is attempt 2: the label would cancel it."""
    old = "2026-11-05T10:00:00Z"
    assert watchdog.rerun_in_progress(wf(5, status="in_progress", conclusion=None, attempt=2, started=old))
    assert recheck(gated(7), runs={GATES: [wf(5, status="queued", conclusion=None, attempt=2, started=old)]}) == []
    [action] = recheck(gated(7), runs={GATES: [wf(5, status="queued", conclusion=None, attempt=1, started=old)]})
    assert action["action"] == "recheck", "attempt 1 stuck in the queue still gets the label"
    [done] = recheck(gated(7), runs={GATES: [wf(5, conclusion="cancelled", attempt=2)]})
    assert done["action"] == "recheck", "a completed rerun is no rerun in progress"


# --- Auto-merge that did not fire (OWL-180): an approved pull request whose required checks all passed, not merged ---
def stuck(number: int = 7, *, state: str = "CLEAN", at: str = OLD, last: str | None = None, passed: tuple[str, ...] = ("python", "leak", "verdict"),
          **kwargs: object) -> dict:
    """The pull request of OWL-180's "Why": its check `verdict` passed and auto-merge went on at `at`, and each check of
    `passed` passed (the last of them at `last`, else `at`)."""
    contexts = [{"databaseId": n, "name": name, "status": "COMPLETED", "conclusion": "SUCCESS", "completedAt": at}
                for n, name in enumerate(passed, 1)]
    if last and contexts:
        contexts[-1]["completedAt"] = last
    return gated(number, rollup=contexts, blocked=at, state=state, **kwargs)  # type: ignore[arg-type]


def merge(*pulls: dict, workflow: bool = False, merger: bool = True, now: datetime = NOW) -> list[dict]:
    return watchdog.merge_actions(pulls, REQUIRED, {int(p["number"]): workflow for p in pulls}, now, BOT, merger)


def merge_names(*pulls: dict, **kwargs: object) -> list[tuple[int, str]]:
    return [(a["pr"], a["action"]) for a in merge(*pulls, **kwargs)]  # type: ignore[arg-type]


def test_the_constants_of_the_merge_try_are_the_ones_of_the_review_report():
    """The watchdog's checkout holds this one script, so it cannot import `review_report.py`: a test keeps the copies equal."""
    spec = importlib.util.spec_from_file_location("github_review_report", REAL_REPO / ".github" / "review_report.py")
    assert spec and spec.loader
    report = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(report)
    assert watchdog.MERGES_AT_ONCE == report.MERGES_AT_ONCE
    assert watchdog.MERGE_RETRY.pattern == report.RETRY.pattern and watchdog.MERGE_RETRY.flags == report.RETRY.flags
    assert watchdog.STUCK_WAIT == timedelta(minutes=30)


def test_an_approved_pull_request_whose_checks_all_passed_gets_the_merge_try_after_30_minutes_and_not_before():
    """2026-12-09: every required check passed at 10:11:42, auto-merge was on, and the pull request stayed open for an hour."""
    [action] = merge(stuck(7))
    assert (action["pr"], action["action"], action["state"]) == (7, "merge-try", "CLEAN")
    assert action["marker"] == watchdog.MARKER.format(action="merge-try", head=f"{7:040d}")
    assert merge_names(stuck(7, at="2026-11-05T11:31:00Z")) == [], "the verdict and auto-merge are 29 minutes old"
    assert merge_names(stuck(7, at="2026-11-05T11:30:00Z")) == [(7, "merge-try")], "30 minutes"
    assert merge_names(stuck(7, last="2026-11-05T11:31:00Z")) == [], "the last required check is 29 minutes old"
    assert merge_names(stuck(7, last="2026-11-05T11:30:00Z")) == [(7, "merge-try")]
    later = stuck(7, at="2026-11-05T11:35:00Z")
    assert merge_names(later) == [] and merge_names(later, now=NOW + timedelta(minutes=5)) == [(7, "merge-try")]


def test_each_state_in_which_gh_merges_at_once_gets_the_try_and_any_other_state_the_comment():
    for state in ("CLEAN", "UNSTABLE", "HAS_HOOKS"):
        assert merge_names(stuck(7, state=state)) == [(7, "merge-try")], state
    for state in ("BLOCKED", "BEHIND", "DIRTY", "UNKNOWN"):
        [action] = merge(stuck(7, state=state))
        assert (action["action"], action["state"]) == ("merge-miss", state), state
    assert merge(stuck(7, state="BLOCKED"))[0]["detail"] == "", "no try was made: nothing to say about one"


def test_a_second_pass_on_the_same_head_gets_the_comment_and_no_second_try():
    tried = said(7, "merge-try", when="2026-11-05T11:40:00Z")
    assert merge_names(stuck(7, comments=(tried,))) == [(7, "merge-miss")], "15 minutes after the try"
    assert "ran gh pr merge" in merge(stuck(7, comments=(tried,)))[0]["detail"]
    assert merge_names(stuck(7, comments=(said(7, "merge-try", when="2026-11-05T11:46:00Z"),))) == [], "a young try may still merge"
    both = (tried, said(7, "merge-miss"))
    assert merge_names(stuck(7, comments=both)) == [], "one comment per head, and no more"
    assert merge_names(stuck(7, comments=(said(7, "merge-try"), said(7, "merge-miss", login="someone")))) == [(7, "merge-miss")], \
        "only the bot's marker counts"
    other = said(7, "merge-try", head=f"{8:040d}")
    assert merge_names(stuck(7, comments=(other,))) == [(7, "merge-try")], "a marker of another head is no try of this one"


def retried(number: int, count: int, when: str = OLD) -> dict:
    marker = watchdog.MERGE_RETRY_MARKER.format(head=f"{number:040d}", count=count, time=when)
    return {"databaseId": 55, "author": {"login": BOT}, "body": f"Some words.\n{marker}", "createdAt": when}


def test_a_head_whose_merge_was_refused_in_a_retried_way_three_times_gets_the_comment_for_the_owner():
    """OWL-181: a retried refusal writes no `merge-try`, so a head that got one on every pass was tried with no limit."""
    [action] = merge(stuck(7, comments=(retried(7, 2),)))
    assert (action["action"], action["retries"], action["retry_comment"]) == ("merge-try", 2, 55)
    [action] = merge(stuck(7, comments=(retried(7, 3),)))
    assert action["action"] == "merge-miss" and "3 times" in action["detail"]
    assert merge_names(stuck(7, comments=(retried(7, 3), said(7, "merge-miss")))) == [], "one comment per head"
    assert merge_names(stuck(7, comments=(retried(8, 3),))) == [(7, "merge-try")], "the count of another head is no count of this one"


def test_a_retried_refusal_writes_one_counting_comment_that_the_next_one_edits(monkeypatch):
    calls: list[tuple[str, ...]] = []

    def gh(*args: str, token: str = ""):
        calls.append(args)
        if args[0] == "pr" and args[1] == "merge":
            return subprocess.CompletedProcess(args, 1, "", "Pull request is in clean status")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(watchdog, "gh", gh)
    env = {"GITHUB_REPOSITORY": "acme/product", "MERGER": "t"}
    head = f"{7:040d}"
    watchdog.merge_try(env, {"pr": 7, "head": head, "state": "CLEAN", "marker": "m", "retries": 0, "retry_comment": 0})
    assert calls[-1][:3] == ("pr", "comment", "7") and "merge-retry:" + head + ":1:" in calls[-1][-1]
    watchdog.merge_try(env, {"pr": 7, "head": head, "state": "CLEAN", "marker": "m", "retries": 1, "retry_comment": 55})
    assert calls[-1][:4] == ("api", "-X", "PATCH", "repos/acme/product/issues/comments/55") and ":2:" in calls[-1][-1]
    assert not any("merge-try" in c[-1] for c in calls if c[0] == "pr" and c[1] == "comment"), "no `merge-try` comment"


def test_a_comment_for_a_blocked_head_does_not_use_up_the_try_of_a_later_clean_state():
    assert merge_names(stuck(7, state="CLEAN", comments=(said(7, "merge-miss"),))) == [(7, "merge-try")]
    assert merge_names(stuck(7, state="BLOCKED", comments=(said(7, "merge-miss"),))) == []


def test_without_the_implementer_apps_token_the_pass_comments_and_tries_no_merge():
    [action] = merge(stuck(7), merger=False)
    assert action["action"] == "merge-miss" and "no implementer app token" in action["detail"]


def test_a_pull_request_that_is_no_candidate_gets_no_merge_try():
    """Each case misses one condition of the issue's list: a missing or red required check, a draft, `merge`, `decide`,
    auto-merge off, no passed verdict, and a head that the rollup does not belong to."""
    red = stuck(7)
    red["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["nodes"][0]["conclusion"] = "FAILURE"
    waiting = stuck(7)
    waiting["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["nodes"][0] |= {"status": "IN_PROGRESS", "conclusion": None}
    newer = stuck(7)
    newer["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["nodes"].append(
        {"databaseId": 50, "name": "python", "status": "IN_PROGRESS", "conclusion": None})
    cancelled = stuck(7)
    cancelled["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["nodes"][0]["conclusion"] = "CANCELLED"
    elsewhere = stuck(7)
    elsewhere["commits"]["nodes"][0]["commit"]["oid"] = f"{99:040d}"
    for name, case in (("a missing check", stuck(7, passed=("leak", "verdict"))), ("a red check", red), ("a check not done", waiting),
                       ("a newer run that waits", newer), ("a cancelled check", cancelled), ("a draft", stuck(7, draft=True)),
                       ("merge", stuck(7, labels=("merge-needed",))), ("decide", stuck(7, labels=("decide",))),
                       ("auto-merge off", stuck(7, auto=False)), ("no verdict", stuck(7, verdict=False)),
                       ("another head's rollup", elsewhere)):
        assert merge_names(case) == [], name
    assert merge_names(stuck(7, labels=("workflow",))) == [(7, "merge-try")], "an Area label is no reason to wait"
    assert watchdog.merge_actions((stuck(7),), set(), {7: False}, NOW, BOT, True) == [], "no required check is known"


def test_a_check_with_no_time_leaves_the_pull_request_for_the_next_pass():
    pull_ = stuck(7)
    del pull_["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["nodes"][1]["completedAt"]
    assert merge_names(pull_) == []


def test_a_commit_status_in_success_counts_as_a_passed_check():
    status = stuck(7, passed=("python", "verdict"))
    status["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["nodes"].append(
        {"context": "leak", "state": "SUCCESS", "createdAt": OLD})
    assert merge_names(status) == [(7, "merge-try")]
    status["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["nodes"][-1]["state"] = "PENDING"
    assert merge_names(status) == []


def test_a_pull_request_that_changes_a_workflow_file_or_whose_files_were_not_read_gets_nothing():
    assert merge_names(stuck(7), workflow=True) == []
    assert watchdog.merge_actions((stuck(7),), REQUIRED, {}, NOW, BOT, True) == [], "its read failed: the next pass decides"


def merge_step(tmp_path: Path, *, more: list | None = None, files: str = "README.md\n", extra: dict[str, str] | None = None,
               pulls: list[dict] | None = None, rules: str | None = None) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """The step with an approved pull request that every check passed on long ago (the step reads the real clock)."""
    past = "2026-01-01T00:00:00Z"
    gone = stuck(7, at=past)
    gone["headRef"]["target"]["checkSuites"]["nodes"][0]["createdAt"] = past
    required = rules if rules is not None else json.dumps(
        [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": c} for c in sorted(REQUIRED)]}}])
    return run_step(tmp_path, pulls if pulls is not None else [gone], more=[*(more or []), ("pulls/7/files", files, 0),
                                                                             ("rules/branches/main", required, 0)],
                    extra={"MERGER": "merger-token", **(extra or {})})


def test_the_step_runs_the_merge_with_the_implementer_apps_token_then_comments_with_the_marker(tmp_path: Path):
    done, calls = merge_step(tmp_path)
    assert done.returncode == 0, done.stderr
    merged = "pr merge 7 -R owner/repo --auto --merge"
    comment = next(c for c in calls if c.startswith("pr comment 7"))
    assert merged in calls and calls.index(merged) < calls.index(comment), "the try first: a refusal that is tried again writes no comment"
    assert f"merge-try:{7:040d}" in comment and "merge state CLEAN" in comment and "ran gh pr merge --auto --merge" in comment
    tokens = (tmp_path / "fake" / "tokens").read_text().splitlines()
    assert f"merger-token {merged}" in tokens, "the implementer app's token: GitHub merges as that account, and the merge starts workflows"
    assert "token api repos/owner/repo/pulls/7/files --paginate --jq .[] | .filename, (.previous_filename // empty)" in tokens
    assert any(t.startswith("dispatch-token api repos/owner/repo/rules/branches/main") for t in tokens)
    assert f"PR #7 ({7:040d}): approved, auto-merge on, every required check passed, not merged after 30 minutes; mergeStateStatus CLEAN" \
        in done.stdout, "the log: the number, the head and the state"
    assert not any("/labels" in c for c in calls), "no label"


def test_a_refusal_that_a_new_try_fixes_is_counted_and_not_a_merge_try_and_any_other_refusal_counts_as_the_try(tmp_path: Path):
    done, calls = merge_step(tmp_path / "retry", more=[("pr merge", 'GraphQL: Base branch was modified. Review and try the merge again. (mergePullRequest)', 1)])
    assert done.returncode == 0, done.stderr
    assert any(c.startswith("pr merge 7") for c in calls) and not any(f"merge-try:{7:040d}" in c for c in calls)
    assert "the next pass tries again" in done.stdout
    done, calls = merge_step(tmp_path / "other", more=[("pr merge", "Pull request is not mergeable: the merge commit cannot be cleanly created", 1)])
    assert done.returncode == 0, done.stderr
    [comment] = [c for c in calls if c.startswith("pr comment 7")]
    assert f"merge-try:{7:040d}" in comment and "GitHub refused it" in comment and "not mergeable" in comment


def test_the_step_comments_for_a_blocked_head_and_runs_no_merge(tmp_path: Path):
    blocked = stuck(7, state="BLOCKED", at="2026-01-01T00:00:00Z")
    done, calls = merge_step(tmp_path, pulls=[blocked])
    assert done.returncode == 0, done.stderr
    assert not any(c.startswith("pr merge") for c in calls)
    [comment] = [c for c in calls if c.startswith("pr comment 7")]
    assert f"merge-miss:{7:040d}" in comment and "merge state is BLOCKED" in comment
    assert "mergeStateStatus BLOCKED" in done.stdout


def test_the_step_without_the_implementer_apps_token_comments_and_runs_no_merge(tmp_path: Path):
    done, calls = merge_step(tmp_path, extra={"MERGER": ""})
    assert done.returncode == 0, done.stderr
    assert not any(c.startswith("pr merge") for c in calls)
    assert any(c.startswith("pr comment 7") and "no implementer app token" in c for c in calls)


def test_the_step_leaves_a_workflow_file_a_failed_read_and_a_failed_ruleset_alone(tmp_path: Path):
    for case, kwargs in (("workflow", {"files": ".github/workflows/gates.yml\nREADME.md\n"}),
                         ("renamed", {"files": "docs/a.md\n.github/workflows/old.yml\n"}),
                         ("files", {"more": [("pulls/7/files", "", 1)]}), ("rules", {"rules": "not json"})):
        done, calls = merge_step(tmp_path / case, **kwargs)  # type: ignore[arg-type]
        assert done.returncode == 0, (case, done.stderr)
        assert not any(c.startswith(("pr merge", "pr comment")) for c in calls), case


def test_a_pass_with_no_waiting_pull_request_reads_neither_the_rules_nor_the_files(tmp_path: Path):
    done, calls = merge_step(tmp_path, pulls=[pull(7, verdict=True, conclusion="success"), stuck(8, at=OLD, auto=False)])
    assert done.returncode == 0 and not any("rules/branches" in c or "/files" in c for c in calls)


def test_the_workflow_gives_the_watch_step_the_implementer_apps_token_that_turns_on_auto_merge():
    """The merge try needs the token of the account that turns on auto-merge: a merge by GitHub Actions' token starts no
    workflow, and the reviewer app's token cannot write contents. The token step is the one of `report`'s `merger`, with
    `continue-on-error` (no token: the pass only comments), and the watch step reads it as MERGER. No new trigger, no new
    permission of the job: only this app token's own."""
    job = yaml.safe_load(WATCHDOG.read_text())["jobs"]["watch"]
    merger = next(s for s in job["steps"] if s.get("id") == "merger")
    assert merger["uses"].startswith("actions/create-github-app-token@") and merger["continue-on-error"] is True
    assert "IMPLEMENTER_APP_CLIENT_ID" in merger["if"], "a repository with no implementer app runs the pass without a token"
    assert merger["with"]["client-id"] == "${{ vars.IMPLEMENTER_APP_CLIENT_ID }}"
    assert merger["with"]["private-key"] == "${{ secrets.IMPLEMENTER_APP_PRIVATE_KEY }}"
    assert {k: v for k, v in merger["with"].items() if k.startswith("permission-")} == \
        {"permission-contents": "write", "permission-pull-requests": "write", "permission-checks": "read"}
    watch = next(s for s in job["steps"] if s.get("name") == STEP)
    assert watch["env"]["MERGER"] == "${{ steps.merger.outputs.token }}"
    assert watch["env"]["GH_TOKEN"] == "${{ steps.token.outputs.token }}", "the comments stay the reviewer app's"
    assert next(s for s in job["steps"] if s.get("name") == GATES_STEP).get("env") == {"GH_TOKEN": "${{ github.token }}"}, \
        "the gates step never sees the merge token"
    # a `workflow_dispatch` on a branch checks out that branch: the job that holds the app's token must pin main's script
    checkout = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout@"))
    assert checkout["with"]["ref"] == "${{ github.event.repository.default_branch }}", "main's code only, also for a dispatch"


# A skip in a copied test is a failed run in a product's CI (OWL-171, OWL-173): only these reasons are allowed.
SKIP_OK = ("platform:", "no ")  # the Mac's own tools or system; a missing tool
SKIP_LOOP_ONLY = "the history up to PINNED is not in this clone"  # test_attribution: the product's copy returns before it


def test_a_copied_test_skips_only_for_a_missing_tool_or_a_platform():
    """Each test of `.workflow/loop-files.txt` that a product copies skips only when a tool is missing (`no jq`) or the system
    differs (`platform: ...`): any other reason skips in the product's CI, which fails a skip (agents/README.md "Setting up a
    product")."""
    import ast
    import glob

    listed = [line.strip() for line in (REAL_REPO / ".workflow" / "loop-files.txt").read_text().splitlines()
              if line.strip().startswith("tests/test_")]
    files = sorted({Path(p) for pattern in listed for p in glob.glob(str(REAL_REPO / pattern))})
    assert files, "the list names no test"
    bad = []
    for path in files:
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.func.attr not in ("skip", "skipif"):
                continue
            reason = next((k.value for k in node.keywords if k.arg == "reason"), node.args[0] if node.func.attr == "skip" and node.args else None)
            text = reason.value if isinstance(reason, ast.Constant) and isinstance(reason.value, str) else None
            if text is None or not (text.startswith(SKIP_OK) or text.startswith(SKIP_LOOP_ONLY)):
                bad.append(f"{path.name}:{node.lineno}: {text!r}")
    assert not bad, "a skip in a copied test fails a product's CI; start the reason with `platform:` or `no TOOL`:\n" + "\n".join(bad)


def test_a_review_run_that_passed_but_posted_no_verdict_is_a_failed_try():
    """OWL-191, 2026-12-09: the run and its job `review` passed, the model posted nothing, the check said "No verdict"."""
    passed = run(7, status="completed", conclusion="success")
    read = {"1": jobs()}

    def silent(**kwargs: object) -> dict:
        return failed_head(title="No verdict", summary=verdict.NO_VERDICT["success"], **kwargs)  # type: ignore[arg-type]
    assert choose(silent(), runs=(passed,), jobs=read) == [(7, "redispatch")]
    assert watchdog.failed_reviews([silent()], [passed]) == [1]
    assert choose(silent(reviews=(verdict_review(7),)), runs=(passed,), jobs=read) == [], "a verdict review of the head"
    assert choose(failed_head(), runs=(passed,), jobs=read) == [], "another failed check: the job review passed"
    assert choose(silent(labels=("decide",)), runs=(passed,), jobs=read) == []
    assert choose(silent(comments=(retry(3, "2026-11-05T11:40:00+00:00"),)), runs=(passed,), jobs=read) == [], "RETRY_EVERY"
    spent = silent(comments=(retry(10, "2026-11-05T09:00:00+00:00"),))
    assert choose(spent, runs=(passed,), jobs=read) == [(7, "review-miss")], "the 10th try gives review-miss"
    assert choose(silent(comments=(retry(10, "2026-11-05T09:00:00+00:00"), said(7, "review-miss"))), runs=(passed,), jobs=read) == []


def test_the_watchdogs_no_verdict_title_is_the_title_that_verdict_py_writes():
    """R1-1: a change of the title in verdict.py would stop the OWL-191 retry with no error."""
    assert watchdog.NO_VERDICT_TITLE == verdict.check_body(None, "a" * 40, "success")["output"]["title"]


def test_a_no_verdict_check_of_a_skipped_model_step_is_no_try():
    """OWL-192: a round past the third has the title "No verdict" too; its run passes, and the retry must not start it."""
    passed = run(7, status="completed", conclusion="success")
    read = {"1": jobs()}
    skipped = failed_head(title="No verdict", summary=verdict.NO_VERDICT["skipped"])
    assert choose(skipped, runs=(passed,), jobs=read) == []
    assert watchdog.failed_reviews([skipped], [passed]) == []
    assert verdict.NO_VERDICT["success"].startswith(watchdog.NO_VERDICT_MODEL_ENDED), "a change in verdict.py would stop the retry"


# OWL-238 part 1: the five labels of an action of the owner wait on the owner like `merge`

ACTION_LABELS = ("owner-approval-needed", "merge-needed", "patch-needed", "rerun-needed", "review-start-needed", "move-issue-to-todo")


def test_each_label_of_an_action_of_the_owner_waits_on_the_owner_as_merge_does():
    """A pull request with one of the five labels gets what one with `merge` gets (and nothing that `decide`'s waiting skips):
    the review's dispatch, the approve note, the conflict, and no recheck, no merge try, no redispatch."""
    assert set(ACTION_LABELS) | {"decide"} == set(watchdog.OWNER_WAITS)
    conflict = {"mergeable": "CONFLICTING"}
    failed = run(7, status="completed", conclusion="failure")
    runs = {GATES: [], LEAK: []}
    for label in ACTION_LABELS:
        assert choose(pull(7, reviews=(approve(7),), labels=(label,))) == [(7, "approve-note")], label
        assert choose(pull(7, labels=(label,))) == [(7, "dispatch")], label
        assert choose(pull(7, labels=(label,), verdict=True)) == [], label
        assert choose(pull(7, labels=(label,), **conflict)) == [(7, "conflict")], label
        assert choose(failed_head(labels=(label,)), runs=(failed,), jobs={"1": jobs("review", "report")}) == [], label
        assert recheck(gated(7, labels=(label,)), runs=runs) == [], label
        assert merge_names(stuck(7, labels=(label,))) == [], label
    assert [a["action"] for a in recheck(gated(7, labels=("workflow",)), runs=runs)] == ["recheck"], "an Area label waits for nothing"


def test_a_red_label_run_in_a_newer_suite_stays_newest_after_a_passed_rerun_in_the_older_suite():
    """OWL-258: a rerun keeps its old check suite and gets a higher run id; GitHub kept the red label run of the newer suite."""
    def context(ident: int, suite: int, status: str, conclusion: str | None) -> dict:
        return {"databaseId": ident, "checkSuite": {"databaseId": suite}, "name": "web", "status": status, "conclusion": conclusion,
                "completedAt": OLD}
    assert "checkSuite { databaseId }" in watchdog.QUERY
    label_red = context(140797835290, 124678759500, "COMPLETED", "FAILURE")
    rerun_passed = context(140800790856, 124678759434, "COMPLETED", "SUCCESS")
    blocked = gated(7, rollup=[label_red, rerun_passed])
    assert watchdog.run_order(rerun_passed) > (0, 0) and watchdog.run_order(label_red) > watchdog.run_order(rerun_passed)
    assert watchdog.red_checks(blocked) == {"web"} and "web" not in watchdog.passed_checks(blocked)
    assert watchdog.counted_checks(blocked) == {"web"} and watchdog.rerun_checks(blocked) == set()
    rerun_waits = gated(7, rollup=[label_red, context(140800790900, 124678759434, "IN_PROGRESS", None)])
    assert watchdog.rerun_checks(rerun_waits) == set(), "the older suite's rerun is no rerun in progress: the red label run is newest"
    again = gated(7, rollup=[label_red, rerun_passed, context(140900000000, 124679000000, "COMPLETED", "SUCCESS")])
    assert watchdog.red_checks(again) == set() and "web" in watchdog.passed_checks(again), "a new label run clears it"
    plain = gated(7, rollup=[{**label_red, "checkSuite": None}, {**rerun_passed, "checkSuite": None}])
    assert watchdog.red_checks(plain) == set(), "with no suite id the run id orders, as before"
