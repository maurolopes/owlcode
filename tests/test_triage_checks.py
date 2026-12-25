"""The mechanical checks of the triage (.github/triage.py): each check with a case and a non-case on fake issues, and
`linear.py triage-checks` end to end against the fake Linear of tests/test_linear.py (no network)."""

import importlib.util
import json
import subprocess
import sys
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

import pytest

from tests.conftest import REAL_REPO
from tests.test_linear import ISSUE, Fake, linear, listed


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("github_triage_test", REAL_REPO / ".github" / "triage.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


triage = load()
NOW = datetime(2026, 11, 13, 12, 0, tzinfo=UTC)
AREAS = set(linear.AREAS)
CLOSED = ["Done", "Canceled", "Duplicate"]


def issue(key: str, state: str, **fields: Any) -> dict[str, Any]:
    """An issue as `linear.py list` prints it."""
    return {"identifier": key, "title": f"Title of {key}", "state": state, "labels": ["workflow"], "priority": "medium",
            "size": "S", "created": "2026-11-01T00:00:00Z", "blocked_by": [], "blocks": [], "related": [], "description": "",
            "comments": [], **fields}


def keys(cases: list[dict[str, str]]) -> list[str]:
    return [c["key"] for c in cases]


def test_the_patterns_are_linear_pys():
    assert triage.ORIGIN.pattern == linear.ORIGIN.pattern and triage.TRIGGER == linear.TRIGGER
    assert triage.KEY.pattern == linear.KEY.pattern


def test_triage_unset_wants_a_priority_and_a_size_only_for_a_pull_request():
    issues = [issue("ABC-1", "Triage", priority=None), issue("ABC-2", "Triage", size=None),
              issue("ABC-3", "Triage", size=None, labels=["workflow", "hands-off"]),
              issue("ABC-4", "Triage", size=None, title="Question: which one?"),
              issue("ABC-5", "Triage"), issue("ABC-6", "Todo", priority=None, size=None)]
    found = triage.triage_unset(issues)
    assert keys(found) == ["ABC-1", "ABC-2"]
    assert found[0]["reason"] == "no priority" and found[1]["reason"] == "no size"


def test_area_count_wants_exactly_one_area():
    issues = [issue("ABC-1", "Todo", labels=[]), issue("ABC-2", "Backlog", labels=["frontend", "backend", "fast-lane"]),
              issue("ABC-3", "Todo", labels=["frontend", "fast-lane"])]
    found = triage.area_count(issues, AREAS)
    assert keys(found) == ["ABC-1", "ABC-2"]
    assert found[0]["reason"] == "no Area label" and found[1]["reason"] == "Area labels frontend, backend"


def test_in_progress_idle_wants_a_pull_request_with_a_recent_push():
    pulls = [{"number": 10, "headRefName": "abc-2-fresh", "commits": [{"committedDate": "2026-11-13T08:00:00Z"}]},
             {"number": 11, "headRefName": "abc-3-stale", "commits": [{"committedDate": "2026-11-10T08:00:00Z"},
                                                                     {"committedDate": "2026-11-11T08:00:00Z"}]},
             {"number": 12, "headRefName": "abc-40-other", "commits": []}]
    stack = [{"body": "Draft stack on ABC-9 (branch abc-9-x)"}]
    ended = [{"body": "Draft stack on ABC-9 (branch abc-9-x)"}, {"body": "Draft stack ended on ABC-9: Merge"}]
    issues = [issue("ABC-1", "In Progress"), issue("ABC-2", "In Progress"), issue("ABC-3", "In Progress"),
              issue("ABC-4", "In Progress", comments=stack), issue("ABC-5", "In Progress", comments=ended),
              issue("ABC-6", "Todo")]
    found = triage.in_progress_idle(issues, pulls, NOW)
    assert keys(found) == ["ABC-1", "ABC-3", "ABC-5"], "ABC-4 is a draft stack; ABC-40's branch is not ABC-4's"
    assert found[0]["reason"] == "no open pull request" and found[1]["reason"] == "no push for 52 hours (#11)"


def test_in_progress_idle_lists_a_draft_stack_whose_base_issue_is_closed_after_24_hours():
    def stack(base: str, created: str) -> list[dict[str, str]]:
        return [{"body": f"Draft stack on {base} (branch abc-9-x)", "created": created}]
    issues = [issue("ABC-1", "In Review"),
              issue("ABC-4", "In Progress", comments=stack("ABC-1", "2026-11-01T00:00:00Z")),
              issue("ABC-5", "In Progress", comments=stack("ABC-9", "2026-11-12T13:00:00Z")),
              issue("ABC-6", "In Progress", comments=stack("ABC-9", "2026-11-11T11:00:00Z")),
              issue("ABC-7", "In Progress", comments=stack("ABC-9", "2026-11-01T00:00:00Z")
                    + [{"body": "Draft stack ended on ABC-9: Escalated", "created": "2026-11-02T00:00:00Z"}])]
    other = issue("ABC-8", "In Progress", comments=stack("XYZ-1", "2026-11-01T00:00:00Z"),
                  blocked_by=[{"key": "XYZ-1", "state": "In Review"}])
    done = issue("ABC-10", "In Progress", comments=stack("XYZ-2", "2026-11-01T00:00:00Z"),
                 blocked_by=[{"key": "XYZ-2", "state": "Done"}])
    assert keys(triage.in_progress_idle([other, done], [], NOW, CLOSED)) == ["ABC-10"], "a base in another team is open"
    found = triage.in_progress_idle(issues, [], NOW, CLOSED)
    assert keys(found) == ["ABC-6", "ABC-7"], "ABC-4 stacks on an open issue; ABC-5 is under 24 hours old"
    assert found[0]["reason"] == "draft stack on ABC-9, which is closed: open the pull request"
    assert found[1]["reason"] == "no open pull request"


def test_in_progress_idle_gives_a_draft_stack_on_a_canceled_base_its_own_reason():
    mark = [{"body": "Draft stack on ABC-9 (branch abc-9-x)", "created": "2026-11-01T00:00:00Z"}]
    canceled = issue("ABC-1", "In Progress", comments=mark, blocked_by=[{"key": "ABC-9", "state": "Canceled"}])
    done = issue("ABC-2", "In Progress", comments=mark, blocked_by=[{"key": "ABC-9", "state": "Done"}])
    found = triage.in_progress_idle([canceled, done], [], NOW, CLOSED, ["Canceled"])
    assert keys(found) == ["ABC-1", "ABC-2"]
    assert found[0]["reason"] == ("draft stack on ABC-9, which was canceled: write `Draft stack ended on ABC-9` (the branch "
                                  "holds its commits), go back to Todo and stop: the next run starts a new branch from main")
    assert found[1]["reason"] == "draft stack on ABC-9, which is closed: open the pull request"


def test_in_progress_idle_gives_a_draft_stack_on_a_duplicate_base_the_ended_stack_reason():
    mark = [{"body": "Draft stack on ABC-9 (branch abc-9-x)", "created": "2026-11-01T00:00:00Z"}]
    dup = issue("ABC-1", "In Progress", comments=mark, blocked_by=[{"key": "ABC-9", "state": "Duplicate"}])
    found = triage.in_progress_idle([dup], [], NOW, CLOSED, ["Canceled"], ["Duplicate"])
    assert found[0]["reason"] == ("draft stack on ABC-9, which was closed as a duplicate: write `Draft stack ended on ABC-9` "
                                  "(the branch holds its commits), go back to Todo and stop: the next run starts a new branch from main")
    assert triage.in_progress_idle([dup], [], NOW, CLOSED, ["Canceled"])[0]["reason"].endswith("which is closed: open the pull request")


def test_backlog_unblocked_lists_an_issue_whose_blockers_are_all_closed():
    issues = [issue("ABC-1", "Backlog", blocked_by=[{"key": "ABC-7", "state": "Done"}, {"key": "ABC-8", "state": "Canceled"}]),
              issue("ABC-2", "Backlog", blocked_by=[{"key": "ABC-7", "state": "Done"}, {"key": "ABC-9", "state": "In Review"}]),
              issue("ABC-3", "Backlog"), issue("ABC-4", "Todo", blocked_by=[{"key": "ABC-7", "state": "Done"}])]
    found = triage.backlog_unblocked(issues, CLOSED)
    assert keys(found) == ["ABC-1"] and "ABC-7 (Done), ABC-8 (Canceled)" in found[0]["reason"]


def test_backlog_unblocked_asks_a_person_to_check_an_issue_with_a_canceled_blocker():
    done, gone = {"key": "ABC-7", "state": "Done"}, {"key": "ABC-8", "state": "Canceled"}
    issues = [issue("ABC-1", "Backlog", blocked_by=[gone, done]), issue("ABC-2", "Backlog", blocked_by=[done]),
              issue("ABC-3", "Backlog", blocked_by=[{"key": "ABC-9", "state": "Duplicate"}])]
    found = triage.backlog_unblocked(issues, CLOSED, ["Canceled"])
    assert found[0]["reason"] == ("a blocker was canceled: ABC-8 (Canceled); check that the issue still holds, or cancel it"
                                  ". Other blockers: ABC-7 (Done)")
    assert found[1]["reason"] == "every blocker is closed: ABC-7 (Done)"
    assert found[2]["reason"] == "every blocker is closed: ABC-9 (Duplicate)"


def test_backlog_untriggered_wants_a_blocker_or_a_trigger_line():
    issues = [issue("ABC-1", "Backlog", description="From: x\n\nWhy"),
              issue("ABC-2", "Backlog", description="Found in ABC-1\nTake it when: 50 runs\n"),
              issue("ABC-3", "Backlog", description="**Take it when:** the owner says so"),
              issue("ABC-4", "Backlog", blocked_by=[{"key": "ABC-9", "state": "Todo"}]), issue("ABC-5", "Todo")]
    assert keys(triage.backlog_untriggered(issues)) == ["ABC-1"]


def due(issues: list[dict[str, Any]], states: dict[str, str] | None = None) -> list[dict[str, str]]:
    return triage.backlog_due(issues, states or {}, CLOSED, ["Canceled"], NOW.date())


def test_backlog_due_lists_a_trigger_date_that_is_past_and_not_one_of_today_or_later():
    issues = [issue("ABC-1", "Backlog", description="From: x\nTake it when: 2026-11-12, the owner is back\n"),
              issue("ABC-2", "Backlog", description="Take it when: 2026-11-13\n"),
              issue("ABC-3", "Backlog", description="Take it when: 2026-12-01\n"),
              issue("ABC-4", "Todo", description="Take it when: 2026-01-01\n"),
              issue("ABC-5", "Backlog", description="2026-01-01 is in the text, not in a trigger\n"),
              issue("ABC-6", "Backlog", description="Take it when: 2026-02-30\n")]
    found = due(issues)
    assert keys(found) == ["ABC-1"] and found[0]["reason"] == "its trigger names 2026-11-12, which is past"


def test_backlog_due_reads_no_source_in_parentheses_and_no_lower_bound_date():
    issues = [issue("ABC-1", "Backlog", description="Take it when: someone runs X by hand (the triage, 2026-11-08).\n"),
              issue("ABC-2", "Backlog", description="Take it when: the owner runs the walkthrough ([ABC-7](https://linear.app/x/issue/ABC-7/s), phase b).\n"),
              issue("ABC-3", "Backlog", description="Take it when: one of its checks fails again in the gates after 2026-11-03.\n"),
              issue("ABC-4", "Backlog", description="Take it when: since 2026-11-01 the gates fail twice\n"),
              issue("ABC-5", "Backlog", description="Take it when: 3 days after [ABC-7](https://linear.app/x/issue/ABC-7/s) is deployed.\n"),
              issue("ABC-7", "Backlog", description="Take it when: X happens (the triage (2026-11-08), phase b)\n"),
              issue("ABC-6", "Backlog", description="Take it when: 2026-11-10, or sooner at the owner's call (2026-11-01)\n")]
    found = {c["key"]: c["reason"] for c in due(issues, {"ABC-7": "Done"})}
    assert list(found) == ["ABC-5", "ABC-6"]
    assert found["ABC-5"] == "its trigger names ABC-7, which is Done"
    assert found["ABC-6"] == "its trigger names 2026-11-10, which is past"


def test_backlog_due_lists_a_trigger_key_that_is_closed_and_asks_about_a_canceled_one():
    issues = [issue("ABC-1", "Backlog", description="Take it when: ABC-7 is Done\n"),
              issue("ABC-2", "Backlog", description="**Take it when:** the work of ABC-8 is dropped\n"),
              issue("ABC-3", "Backlog", description="Take it when: ABC-9 merges\n"),
              issue("ABC-4", "Backlog", description="Take it when: XYZ-3 merges\n"),
              issue("ABC-5", "Backlog", description="Take it when: ABC-5 and ABC-12 merge\n"),
              issue("ABC-6", "Backlog", description="Take it when: https://linear.app/x/issue/ABC-7/ssh-2-the-slug merges\n"),
              issue("ABC-12", "Todo")]
    states = {"ABC-7": "Done", "ABC-8": "Canceled", "ABC-9": "In Review"}
    found = due(issues, states)
    reasons = {c["key"]: c["reason"] for c in found}
    assert list(reasons) == ["ABC-1", "ABC-2", "ABC-6"], "an open key, an unread key and the issue's own key give no case"
    assert reasons["ABC-1"] == "its trigger names ABC-7, which is Done"
    assert reasons["ABC-2"] == "its trigger names ABC-8, which was canceled: keep, rewrite or cancel this issue"
    assert reasons["ABC-6"] == "its trigger names ABC-7, which is Done", "a link counts; its slug is no key"


def test_backlog_due_joins_a_date_and_a_key_in_one_case():
    issues = [issue("ABC-1", "Backlog", description="Take it when: ABC-7 is Done or 2026-11-01 comes\n")]
    assert due(issues, {"ABC-7": "Done"})[0]["reason"] == (
        "its trigger names 2026-11-01, which is past; its trigger names ABC-7, which is Done")


@pytest.mark.parametrize("has_key, read", [(False, ["ABC-3", "ABC-404"]), (True, ["ABC-3", "ABC-404", "XYZ-4"])])
def test_the_command_reads_the_state_of_a_key_that_a_trigger_names(capsys, has_key, read):
    """`triage-checks` reads each key that a Backlog trigger names and that is not open, one `Issue` read for each. A key of a
    team with its own key variable is read only when the environment holds that variable."""
    class Team(Fake):
        def __call__(self, query: str, variables: Any) -> dict[str, Any]:
            if query.startswith("query Issue("):
                self.calls.append(("Issue", dict(variables)))
                if variables["id"] == "ABC-404":
                    return {"issue": None}
                return {"issue": {**ISSUE, "identifier": variables["id"], "state": {"name": "Done", "type": "completed"}}}
            if query.startswith("query Team("):
                states = [{"id": "s-b", "name": "Backlog", "type": "backlog", "position": 0},
                          {"id": "s-d", "name": "Done", "type": "completed", "position": 1}]
                return {"teams": {"nodes": [{"id": "team-uuid", "key": "ABC", "states": {"nodes": states}}]}}
            return super().__call__(query, variables)

    text = "Take it when: ABC-3 is Done, or ABC-404, or XYZ-4, or ABC-9, or 2999-01-01\n"
    area = {"nodes": [{"name": "workflow"}]}
    fake = Team()
    fake.pages = [[listed("ABC-8", "Backlog", priority=3, estimate=1, description=text, labels=area),
                   listed("ABC-9", "Backlog", priority=3, estimate=1, labels=area)]]
    environ = {"LINEAR_API_KEY": "k", **({"XYZ_LINEAR_KEY": "k2"} if has_key else {})}
    linear.TEAM_KEYS["XYZ"] = "XYZ_LINEAR_KEY"
    try:
        assert linear.run(["triage-checks", "abc"], post=fake, pulls=lambda: [], environ=environ) == 0
    finally:
        del linear.TEAM_KEYS["XYZ"]
    found = json.loads(capsys.readouterr().out)["checks"]["backlog_due"]
    assert found["rule"] == triage.CHECKS["backlog_due"]
    reasons = [c["reason"] for c in found["cases"]]
    assert [c["key"] for c in found["cases"]] == ["ABC-8"]
    assert reasons[0].split("; ") == ["its trigger names ABC-3, which is Done"] + (["its trigger names XYZ-4, which is Done"] if has_key else [])
    assert [v["id"] for n, v in fake.calls if n == "Issue"] == read, "ABC-9 is open: no read"


def test_fast_lane_broken_checks_the_rules_that_data_can_check():
    good = "Found in ABC-1\n\nWhy\n\n## Needs the owner\n\nNone.\n\n## Done when\n\n* gates"
    issues = [issue("ABC-2", "Todo", labels=["workflow", "fast-lane"], description=good),
              issue("ABC-3", "Todo", labels=["workflow", "fast-lane"], description="From: PR #9, round 1, abc, depth 1\n\n- [ ] R1-1"),
              issue("ABC-4", "Todo", labels=["workflow", "fast-lane"], size="M", description=good),
              issue("ABC-5", "Todo", labels=["workflow", "fast-lane", "hands-off"], description=good),
              issue("ABC-6", "Todo", labels=["workflow", "fast-lane"], description="Why it matters\n\nFound in ABC-1"),
              issue("ABC-7", "Todo", labels=["workflow", "fast-lane"],
                    description="Found in ABC-1\n\n## Needs the owner\n\n* `.github/` is a code owner's path\n\n## Out of scope"),
              issue("ABC-8", "Todo", size="L", description="no origin"), issue("ABC-9", "Triage", labels=["fast-lane"], size="M"),
              # the field as a line (planner.md "The issue"): empty, then not empty
              issue("ABC-10", "Todo", labels=["workflow", "fast-lane"], description="Found in ABC-1\n\n**Needs the owner:** none\n\nWhy"),
              issue("ABC-11", "Todo", labels=["workflow", "fast-lane"],
                    description="Found in ABC-1\n\nNeeds the owner: the owner's review (deploy/ is a code owner's path)"),
              issue("ABC-12", "Todo", labels=["workflow", "fast-lane"], description="Found in ABC-1\n\n- **Needs the owner**:\n  - a live try\n\nWhy")]
    found = {c["key"]: c["reason"] for c in triage.fast_lane_broken(issues)}
    assert list(found) == ["ABC-4", "ABC-5", "ABC-6", "ABC-7", "ABC-11", "ABC-12"]
    assert found["ABC-4"] == "size M, not XS or S" and found["ABC-5"] == "hands-off"
    assert "no origin line" in found["ABC-6"] and found["ABC-7"] == "\"Needs the owner\" is not empty"


def test_paths_reads_files_and_leaves_out_documents_folders_urls_and_numbers():
    text = ("Change `app/store.py` and tests/test_store.py, then mise.toml. See agents/README.md, the folder "
            "app/web/, https://example.com/a/b.html, e.g. Python 3.11 and a gap of 0.005; .github/triage.py.")
    assert triage.paths(issue("ABC-1", "Todo", description=text)) == [
        "app/store.py", "tests/test_store.py", "mise.toml", ".github/triage.py"]
    assert triage.paths(issue("ABC-2", "Todo", title="Fix x/y.py", description="x/y.py again")) == ["x/y.py"]
    dotted = "Change web/src/app.test.ts, vite.config.ts and docs/notes.v2.md."
    assert triage.paths(issue("ABC-3", "Todo", description=dotted)) == ["web/src/app.test.ts", "vite.config.ts"], (
        "a name with more dots keeps its whole extension, so a document stays a document")


def test_related_missing_wants_a_link_between_issues_that_name_one_file():
    def named(key: str, state: str, text: str, **fields: Any) -> dict[str, Any]:
        return issue(key, state, description=text, **fields)

    issues = [named("ABC-1", "Todo", "Change `a/x.py` and AGENTS.md."), named("ABC-2", "Triage", "Also a/x.py and AGENTS.md."),
              named("ABC-3", "In Progress", "a/x.py"), named("ABC-4", "Todo", "a/x.py", related=[{"key": "ABC-1", "state": "Todo"}]),
              named("ABC-5", "Todo", "a/x.py", blocked_by=[{"key": "ABC-2", "state": "Triage"}, {"key": "ABC-3", "state": "In Progress"}]),
              named("ABC-6", "Backlog", "a/x.py"), named("ABC-7", "Todo", "a/x.py", labels=["workflow", "hands-off"]),
              named("ABC-8", "Todo", "only AGENTS.md and README.md"), named("ABC-9", "Todo", "README.md")]
    found = {c["key"]: c["reason"] for c in triage.related_missing(issues)}
    assert found == {
        "ABC-1": "names `a/x.py` as ABC-2, ABC-3, ABC-5 do, with no link: propose `related` to ABC-2, ABC-3, ABC-5",
        "ABC-2": "names `a/x.py` as ABC-3, ABC-4 do, with no link: propose `related` to ABC-3, ABC-4",
        "ABC-3": "names `a/x.py` as ABC-4 does, with no link: propose `related` to ABC-4",
        "ABC-4": "names `a/x.py` as ABC-5 does, with no link: propose `related` to ABC-5",
    }, "a link either way counts; Backlog, hands-off and a shared document give no case"
    # an issue in Decide keeps its pull request open while the owner decides: its links count (DECISIONS.md "Two states
    # wait on the owner")
    decide = [named("ABC-10", "Decide", "b/y.py"), named("ABC-11", "Todo", "b/y.py")]
    assert keys(triage.related_missing(decide)) == ["ABC-10"], "one case for the pair"


def test_related_without_file_finds_a_link_between_issues_with_no_file_in_common():
    def named(key: str, state: str, text: str, *related: str, **fields: Any) -> dict[str, Any]:
        return issue(key, state, description=text, related=[{"key": r, "state": "Todo"} for r in related], **fields)

    issues = [named("ABC-12", "Todo", "Change a/x.py", "ABC-15", "ABC-16", "ABC-17", "ABC-18", "ABC-19", "ABC-20"),
              named("ABC-15", "Todo", "Change b/y.py"), named("ABC-16", "Todo", "Change a/x.py and b/y.py"),
              named("ABC-17", "Todo", "Change b/y.py", labels=["workflow", "hands-off"]), named("ABC-18", "Backlog", "b/y.py"),
              named("ABC-19", "Todo", "only a word and README.md"), named("ABC-20", "Decide", "c/z.py")]
    found = triage.related_without_file(issues)
    assert [(c["key"], c["reason"]) for c in found] == [
        ("ABC-12", "a related link to ABC-15, ABC-20 with no file in common: name the file in both texts, or remove the link")], (
        "a common file, a hands-off issue, Backlog and an issue with no path give no case")
    back = [named("ABC-1", "Todo", "a/x.py"), named("ABC-2", "Todo", "b/y.py", "ABC-1")]
    assert keys(triage.related_without_file(back)) == ["ABC-1"], "a link on the newer issue only counts; the lower number has the case"
    assert "related_without_file" in triage.CHECKS


def test_wrong_team_lists_an_issue_in_triage_or_todo_that_names_a_file_of_the_loop():
    issues = [issue("ABC-1", "Triage", description="Fix `.github/verdict.py`."), issue("ABC-2", "Todo", description="app/a.py"),
              issue("ABC-3", "Backlog", description="Out of scope: .github/verdict.py and agents/planner.md"),
              issue("ABC-4", "Todo", description="Change agents/reviewer.md"), issue("ABC-5", "Triage", description="Fix AGENTS.md")]
    found = triage.wrong_team(issues, lambda path: path.startswith((".github/", "agents/")) or path == "AGENTS.md")
    assert keys(found) == ["ABC-1", "ABC-4"], "Backlog is out; a brief of the loop counts; a name with no folder needs NAME_ONLY"
    assert found[0]["reason"].startswith("names the loop's files (`.github/verdict.py`)")
    assert found[1]["reason"].startswith("names the loop's files (`agents/reviewer.md`)")
    assert triage.wrong_team(issues, None) == []


DECISION_TEXT = "Found in ABC-1\n\n## Why\n\nText.\n\n## Decision\n\nWhich limit? Option 1: 10 minutes. Option 2: 30.\n\n## Done when\n\n* A test."


def test_decision_reads_the_section_up_to_the_next_heading():
    assert triage.decision(issue("ABC-1", "Todo", description=DECISION_TEXT)) == "Which limit? Option 1: 10 minutes. Option 2: 30."
    assert triage.decision(issue("ABC-2", "Todo", description="## Why\n\nNo choice.")) is None


def test_decision_open_ends_with_the_owners_or_the_deciders_answer():
    def one(**fields: Any) -> dict[str, Any]:
        return issue("ABC-1", "Todo", description=DECISION_TEXT, **fields)

    assert triage.decision_open(one())
    assert triage.decision_open(one(comments=[{"body": "I think option 2."}])), "a comment with no answer's words is none"
    assert not triage.decision_open(one(comments=[{"body": "The owner's call, 2026-12-07: option 2."}]))
    assert not triage.decision_open(one(comments=[{"body": "Decider's answer, 2026-12-07: option 1.\n\nThe basis..."}]))
    answered = DECISION_TEXT.replace("Option 2: 30.", "Option 2: 30.\n\n**The owner's call, 2026-12-07:** option 2.")
    assert not triage.decision_open(issue("ABC-1", "Todo", description=answered)), "the answer in the section"
    assert not triage.decision_open(issue("ABC-1", "Todo", description="## Why\n\nNo choice.")), "no section: nothing open"


def test_linear_pys_decision_reads_as_triage_pys_with_no_triage_py():
    """`create` runs in the review job from main's linear.py alone (review_steps.py `trusted`): its check needs no file
    beside it, and reads a new issue's text as triage.py does."""
    assert triage.DECISION.pattern == linear.DECISION.pattern and triage.ANSWERS == linear.ANSWERS
    for text in (DECISION_TEXT, DECISION_TEXT.replace("30.", "30.\n\n- **The owner's call, 2026-12-07:** option 2."),
                 "## Why\n\nNo choice.", DECISION_TEXT + "\n\nDecider's answer, 2026-12-07: below the section"):
        assert linear.decision_open(text) == triage.decision_open(issue("ABC-1", "Todo", description=text))



def test_create_files_an_open_choice_from_a_linear_py_with_no_triage_py(tmp_path):
    alone = tmp_path / "trusted"
    alone.mkdir()
    (alone / "linear.py").write_text((REAL_REPO / ".github" / "linear.py").read_text())
    spec = importlib.util.spec_from_file_location("linear_alone", alone / "linear.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    body = tmp_path / "d.md"
    body.write_text(DECISION_TEXT)
    fake = Fake()
    assert module.run(["create", "ABC", "--title", "t", "--body-file", str(body)], post=fake) == 0
    assert fake.calls[-1][1]["input"]["stateId"] == "s-decide"


def test_decision_unanswered_lists_an_open_choice_in_triage_or_todo():
    issues = [issue("ABC-1", "Triage", description=DECISION_TEXT), issue("ABC-2", "Todo", description=DECISION_TEXT),
              issue("ABC-3", "Decide", description=DECISION_TEXT), issue("ABC-4", "Backlog", description=DECISION_TEXT),
              issue("ABC-5", "Todo", description=DECISION_TEXT, comments=[{"body": "The owner's call, 2026-12-07: option 1."}]),
              issue("ABC-6", "Todo")]
    found = triage.decision_unanswered(issues)
    assert keys(found) == ["ABC-1", "ABC-2"]
    assert "move it to Decide" in found[0]["reason"]
    assert triage.report(issues, [], AREAS, CLOSED, NOW)["checks"]["decision_unanswered"]["cases"] == found


def test_todo_large_lists_an_issue_in_todo_of_size_l():
    issues = [issue("ABC-1", "Todo", size="L"), issue("ABC-2", "Todo", size="M"), issue("ABC-3", "Triage", size="L"),
              issue("ABC-4", "Todo", size="L", labels=["workflow", "hands-off"])]
    assert keys(triage.todo_large(issues)) == ["ABC-1"]


HANDS = ["workflow", "hands-off"]
TASKS = {"start", "gates", "linear:read"}
COMMANDS = {"install", "check", "github-setup"}


def stale(issues: list[dict[str, Any]]) -> list[dict[str, str]]:
    return triage.hands_off_stale(issues, TASKS, COMMANDS)


def test_hands_off_stale_passes_a_live_task_and_a_live_command():
    text = "Run `mise run linear:read -- list OWL`, then:\n\n    mise run gates\n\n`owlcode check` and\n`owlcode install`.\n"
    assert stale([issue("ABC-1", "Todo", labels=HANDS, description=text)]) == []


def test_hands_off_stale_names_a_gone_task_and_a_gone_command():
    text = "Run `mise run deploy:old.` and `mise run gates`.\nThen `owlcode restart` and `owlcode check`.\n"
    found = stale([issue("ABC-1", "Backlog", labels=HANDS, description=text)])
    assert keys(found) == ["ABC-1"]
    assert found[0]["reason"] == ("names `mise run deploy:old`, which no task has; "
                                  "names `owlcode restart`, which is no command")


def test_hands_off_stale_reads_the_comments_and_each_name_once():
    comments = [{"body": "Use mise run old-task, or mise run old-task again."}, {"body": "$ owlcode gone"}]
    found = stale([issue("ABC-1", "Todo", labels=HANDS, comments=comments)])
    assert found[0]["reason"] == "names `mise run old-task`, which no task has; names `owlcode gone`, which is no command"


def test_hands_off_stale_leaves_out_other_issues_placeholders_and_prose():
    prose = "Run mise run TASK, `mise run NAME`; the owlcode repository and owlcode --help need nothing; and\n`owlcode help`."
    issues = [issue("ABC-1", "Todo", description="mise run gone"),
              issue("ABC-2", "Todo", labels=HANDS, description=prose)]
    assert stale(issues) == []


def test_hands_off_stale_gives_no_case_for_a_list_that_is_not_known():
    issues = [issue("ABC-1", "Todo", labels=HANDS, description="mise run gone\n`owlcode gone`")]
    assert triage.hands_off_stale(issues, None, None) == []
    assert keys(triage.hands_off_stale(issues, TASKS, None)) == ["ABC-1"]
    assert keys(triage.hands_off_stale(issues, None, COMMANDS)) == ["ABC-1"]


def test_the_tasks_and_commands_are_read_from_files(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "mise.toml").write_text('[tasks.start]\nrun = "x"\n[tasks."start:deps"]\nrun = "y"\n')
    (tmp_path / "bin" / "owlcode").write_text('COMMANDS = {\n    "install": ("install", "x", f),\n    "github-setup": ("g", "y", f),\n}\n')
    assert linear.mise_task_names(tmp_path) == {"start", "start:deps"}
    assert linear.owlcode_command_names(tmp_path) == {"install", "github-setup"}
    assert linear.mise_task_names(tmp_path / "none") is None and linear.owlcode_command_names(tmp_path / "none") is None


def test_this_repositorys_own_tasks_and_commands_are_read():
    """A product has no `bin/owlcode`: only this repository's own file is read (a product copies this test)."""
    assert "start:deps" in (linear.mise_task_names(REAL_REPO) or set())
    if (REAL_REPO / "bin" / "owlcode").is_file():
        assert "github-setup" in (linear.owlcode_command_names(REAL_REPO) or set())


def test_own_root_is_the_checkout_only_for_its_own_repository(tmp_path):
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", "git@github.com:Acme/Product.git"], check=True)
    assert linear.own_root(tmp_path, None) == tmp_path and linear.own_root(tmp_path, "acme/product") == tmp_path
    assert linear.own_root(tmp_path, "acme/other") is None


def test_triage_checks_for_another_repository_gives_no_stale_case(capsys):
    fake = Fake()
    fake.pages = [[listed("ABC-8", "Todo", priority=3, estimate=1, description="`mise run no-such-task`",
                          labels={"nodes": [{"name": "workflow"}, {"name": "hands-off"}]})]]
    assert linear.run(["triage-checks", "abc", "--repo", "acme/elsewhere"], post=fake, pulls=lambda: []) == 0
    assert json.loads(capsys.readouterr().out)["checks"]["hands_off_stale"]["cases"] == []


def test_triage_checks_prints_hands_off_stale(capsys):
    fake = Fake()
    fake.pages = [[listed("ABC-8", "Todo", priority=3, estimate=1, description="`mise run no-such-task`",
                          labels={"nodes": [{"name": "workflow"}, {"name": "hands-off"}]})]]
    assert linear.run(["triage-checks", "abc"], post=fake, pulls=lambda: []) == 0
    check = json.loads(capsys.readouterr().out)["checks"]["hands_off_stale"]
    assert keys(check["cases"]) == ["ABC-8"] and "no-such-task" in check["cases"][0]["reason"]


def test_loop_files_reads_the_products_list_only_for_a_team_that_is_not_the_loops(tmp_path):
    work = tmp_path / ".workflow"
    work.mkdir()
    (work / "loop_sync.py").write_text((REAL_REPO / ".workflow" / "loop_sync.py").read_text())
    (work / "loop-files.txt").write_text(".github/*.py\n!.github/own.py\nagents/\n")
    assert linear.loop_files(tmp_path, "acme/product") is None, "no pin: the loop's own repository"
    (work / "loop.toml").write_text('repository = "acme/loop"\ncommit = "' + "a" * 40 + '"\n')
    listed_file = linear.loop_files(tmp_path, "acme/product")
    assert listed_file is not None
    assert listed_file(".github/verdict.py") and listed_file("agents/x/y.md")
    assert not listed_file(".github/own.py") and not listed_file("app/a.py")
    assert linear.loop_files(tmp_path, "ACME/loop") is None, "the loop's team"
    assert linear.loop_files(tmp_path, None) is None, "no repository and no origin: the team is not known"
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", "git@github.com:acme/loop.git"], check=True)
    assert linear.loop_files(tmp_path, None) is None, "the checkout's repository is the loop's"
    subprocess.run(["git", "-C", str(tmp_path), "remote", "set-url", "origin", "https://github.com/acme/product"], check=True)
    assert linear.loop_files(tmp_path, None) is not None, "with no repository, the checkout's"


def test_report_shows_every_check_and_every_issue_in_triage_in_full():
    issues = [issue("ABC-1", "Triage", priority=None, comments=[{"body": "the owner's answer"}]), issue("ABC-2", "Todo")]
    found = triage.report(issues, [], AREAS, CLOSED, NOW)
    assert list(found["checks"]) == list(triage.CHECKS) and found["read"]["open_issues"] == 2
    assert found["triage"] == [issues[0]] and found["triage"][0]["comments"] == [{"body": "the owner's answer"}]
    assert keys(found["checks"]["triage_unset"]["cases"]) == ["ABC-1"]
    assert found["checks"]["wrong_team"] == {"rule": triage.CHECKS["wrong_team"], "cases": []}, "no loop_file: no case"
    assert "escalated_stale" not in found["checks"], "the skill `queue` lists the issues in Merge with their wait"


def test_the_command_reads_the_team_every_open_issue_and_the_pull_requests(capsys):
    """One call: the team's closed states, every open issue with its relations (`list`), and the pull requests from the
    `pulls` reader; it prints JSON and moves nothing. No request for each issue in Merge: no check reads its entry."""
    class Team(Fake):
        """ABC's states: its Duplicate has the type `duplicate`, which `list` reads as open."""

        def __call__(self, query: str, variables: Any) -> dict[str, Any]:
            if query.startswith("query Team("):
                self.calls.append(("Team", dict(variables)))
                states = [{"id": f"s-{n}", "name": n, "type": t, "position": i} for i, (n, t) in enumerate(
                    [("Backlog", "backlog"), ("Merge", "started"), ("Done", "completed"), ("Canceled", "canceled"),
                     ("Duplicate", "duplicate")])]
                return {"teams": {"nodes": [{"id": "team-uuid", "key": "ABC", "states": {"nodes": states}}]}}
            return super().__call__(query, variables)

    def blocker(key: str, state: str) -> dict[str, Any]:
        return {"type": "blocks", "issue": {"identifier": key, "state": {"name": state}}}

    area = {"nodes": [{"name": "workflow"}]}
    fake = Team(history=[{"createdAt": "2026-10-01T00:00:00Z", "toState": {"name": "Merge"}}])
    fake.pages = [[listed("ABC-5", "Triage", estimate=2), listed("ABC-6", "Merge", priority=3, labels=area),
                   listed("ABC-7", "In Progress", priority=3, estimate=1, labels=area),
                   listed("ABC-8", "Backlog", priority=3, estimate=1, labels=area,
                          inverseRelations={"nodes": [blocker("ABC-1", "Done"), blocker("ABC-2", "Duplicate")]}),
                   listed("ABC-9", "Duplicate"),
                   listed("ABC-10", "Backlog", priority=3, estimate=1, labels=area,
                          inverseRelations={"nodes": [blocker("ABC-3", "Canceled")]}),
                   listed("ABC-11", "In Progress", priority=3, estimate=1, labels=area,
                          inverseRelations={"nodes": [blocker("ABC-4", "Duplicate")]},
                          comments={"nodes": [{"createdAt": "2026-10-01T00:00:00Z", "body": "Draft stack on ABC-4 (branch abc-4-x)", "user": None}]})]]
    pulls = [{"number": 3, "headRefName": "abc-7-x", "commits": [{"committedDate": datetime.now(UTC).isoformat()}]}]
    assert linear.run(["triage-checks", "abc"], post=fake, pulls=lambda: pulls) == 0
    found = json.loads(capsys.readouterr().out)
    checks = {name: keys(check["cases"]) for name, check in found["checks"].items()}
    assert checks["triage_unset"] == ["ABC-5"] and checks["area_count"] == ["ABC-5"]
    assert checks["in_progress_idle"] == ["ABC-11"] and checks["wrong_team"] == [], "the loop's own repository: no loop_file"
    assert "closed as a duplicate" in found["checks"]["in_progress_idle"]["cases"][0]["reason"], "the team's Duplicate states"
    assert checks["backlog_unblocked"] == ["ABC-8", "ABC-10"], "a blocker in Duplicate is closed"
    reasons = {c["key"]: c["reason"] for c in found["checks"]["backlog_unblocked"]["cases"]}
    assert reasons["ABC-10"].startswith("a blocker was canceled: ABC-3 (Canceled)")
    assert reasons["ABC-8"].startswith("every blocker is closed")
    assert "ABC-9" not in json.dumps(found["checks"]) and found["read"]["open_issues"] == 6, "an issue in Duplicate is not open"
    assert [i["identifier"] for i in found["triage"]] == ["ABC-5"] and found["read"]["open_pull_requests"] == 1
    assert [n for n, _ in fake.calls if n == "Entered"] == []
    assert not {"Move", "Set", "Comment", "Create", "Describe", "Label", "Unlabel"} & {n for n, _ in fake.calls}


def test_open_pulls_reads_each_pull_requests_last_commit_in_gh_pr_lists_shape(monkeypatch):
    """`gh pr list --limit 500 --json commits` asks GitHub for too many nodes (refused, 2026-11-13): one paged GraphQL query
    reads only the last commit of each, and a failure of gh stops the command with the reason."""
    lines = ['{"number": 7, "headRefName": "abc-7-x", "isDraft": true, "commits": {"nodes": [{"commit": {"committedDate": "2026-11-12T10:00:00Z"}}]}}',
             '{"number": 8, "headRefName": "abc-8-y", "isDraft": false, "commits": {"nodes": []}}', ""]
    seen: list[list[str]] = []

    def fake_run(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        seen.append(command)
        return subprocess.CompletedProcess(command, 0, "\n".join(lines), "")

    monkeypatch.setattr(linear.subprocess, "run", fake_run)
    assert linear.open_pulls() == [{"number": 7, "headRefName": "abc-7-x", "isDraft": True, "commits": [{"committedDate": "2026-11-12T10:00:00Z"}]},
                                   {"number": 8, "headRefName": "abc-8-y", "isDraft": False, "commits": []}]
    assert seen[0][:4] == ["gh", "api", "graphql", "--paginate"] and "states: OPEN" in " ".join(seen[0])
    monkeypatch.setattr(linear.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 1, "", "HTTP 401"))
    with pytest.raises(linear.Failed, match="HTTP 401"):
        linear.open_pulls()


def test_the_command_sends_another_teams_key_for_its_trigger_key_and_stops_on_a_failed_read(capsys, monkeypatch):
    """Without an injected `post`, a key of a team with its own variable is read with that variable's key; a read that fails
    for another reason than "no issue" stops the command (exit 1), so a lost case never reads as none."""
    sent: list[str] = []

    def fake_http_post(key: str) -> Any:
        sent.append(key)

        def post(query: str, variables: Any) -> dict[str, Any]:
            if query.startswith("query Issue("):
                if variables["id"] == "XYZ-5":
                    raise linear.Failed("Linear did not answer: timed out")
                return {"issue": {**ISSUE, "identifier": variables["id"], "state": {"name": "Done", "type": "completed"}}}
            if query.startswith("query Team("):
                return {"teams": {"nodes": [{"id": "t", "key": "ABC", "states": {"nodes": [
                    {"id": "s", "name": "Done", "type": "completed", "position": 0}]}}]}}
            return {"issues": {"nodes": [listed("ABC-8", "Backlog", description=f"Take it when: {trigger}\n")],
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        return post

    monkeypatch.setattr(linear, "http_post", fake_http_post)
    monkeypatch.setattr(linear, "TEAM_KEYS", {"XYZ": "XYZ_LINEAR_KEY"})
    monkeypatch.setattr(linear.os, "environ", {"LINEAR_API_KEY": "k-abc", "XYZ_LINEAR_KEY": "k-xyz"})
    trigger = "XYZ-4 is Done"
    assert linear.run(["triage-checks", "abc"], pulls=lambda: []) == 0
    assert [c["key"] for c in json.loads(capsys.readouterr().out)["checks"]["backlog_due"]["cases"]] == ["ABC-8"]
    assert sent == ["k-abc", "k-xyz"], "the team's key, then the other team's key for XYZ-4"
    trigger = "XYZ-5 is Done"
    assert linear.run(["triage-checks", "abc"], pulls=lambda: []) == 1


def test_a_trigger_word_that_is_no_issue_gives_no_case_and_does_not_stop_the_command(capsys):
    """Linear's real answer for a key that names no issue (`GPT-5`, `UTF-8`, `OWL-99999`, measured 2026-12-06 with
    `linear.py issue GPT-5`) is the GraphQL error `Entity not found: Issue`, which `http_post` raises as Failed."""
    class Team(Fake):
        def __call__(self, query: str, variables: Any) -> dict[str, Any]:
            if query.startswith("query Issue("):
                self.calls.append(("Issue", dict(variables)))
                raise linear.Failed("Linear refused: Entity not found: Issue")
            if query.startswith("query Team("):
                return {"teams": {"nodes": [{"id": "t", "key": "ABC", "states": {"nodes": [
                    {"id": "s", "name": "Done", "type": "completed", "position": 0}]}}]}}
            return super().__call__(query, variables)

    fake = Team()
    fake.pages = [[listed("ABC-8", "Backlog", description="Take it when: GPT-5 is out, or the encoding is UTF-8\n")]]
    assert linear.run(["triage-checks", "abc"], post=fake, pulls=lambda: [], environ={"LINEAR_API_KEY": "k"}) == 0
    assert json.loads(capsys.readouterr().out)["checks"]["backlog_due"]["cases"] == []
    assert [v["id"] for n, v in fake.calls if n == "Issue"] == ["GPT-5", "UTF-8"]
