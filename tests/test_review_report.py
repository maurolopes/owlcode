"""The job `report` of the review workflow runs main's .github/review_report.py. tests/test_ci.py runs each of
its steps with a fake gh (approve, request changes, needs-decision, a code owner's file, the owner's label, the gates are no part of it any more, auto-merge refused); this file holds the branches that only the script has."""

import ast
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

from tests.test_ci import (ADD_LABEL, ADD_MERGE_NEEDED, ADD_RERUN_LABEL, FAKE_LINEAR, MERGE, MODIFIED, REPO, REPORT_MERGE, REVIEW, reviews_line,
                           run_step, the_step)

SCRIPT = REPO / ".github" / "review_report.py"
HEAD, PUSHED = "a" * 40, "b" * 40
FAKE_GIT = "#!/bin/sh\necho \"git $*\" >> \"$FAKE/log\"\n"


def git_on_path(tmp_path: Path) -> str:
    """A PATH with a fake git first, which logs its calls to gh's log, then run_step's own folder (gh, python3)."""
    folder = tmp_path / "git"
    folder.mkdir(parents=True)
    (folder / "git").write_text(FAKE_GIT)
    (folder / "git").chmod(0o755)
    return f"{folder}:{tmp_path / 'bin'}:/usr/bin:/bin"


def check_env(tmp_path: Path, **more: str) -> dict[str, str]:
    output = tmp_path / "output"
    tmp_path.mkdir(parents=True, exist_ok=True)
    output.write_text("")
    return {"HEAD": HEAD, "CHECK": "99", "GITHUB_OUTPUT": str(output),
            "PATH": git_on_path(tmp_path), **more}


def test_the_check_carries_the_approve_to_a_head_pushed_while_the_review_ran(tmp_path):
    """R1-2: the carry run of a push during the review read the verdicts before this one, so `check` carries the approve
    to the new head (main's verdict.py `carry`), after it wrote the check on the head the review read. Nothing to carry
    writes nothing, and the same head reads nothing more."""
    approve = reviews_line("APPROVED", "approve", "2026-10-28T11:00:00Z")
    carry = json.dumps({"name": "verdict", "head_sha": PUSHED, "status": "completed", "conclusion": "success"})
    says = lambda text, owned=(): {".github/verdict.py": VERDICT_FAKE.format(carry=text, owned=list(owned))}  # noqa: E731 (faked)
    rules = [("pulls/7/reviews", approve, 0), ("headRefOid", PUSHED + "\n", 0)]
    run, calls = run_step(tmp_path / "pushed", "report", "check", rules, says(carry), check_env(tmp_path / "pushed"))
    assert run.returncode == 0, run.stdout + run.stderr
    patch, post = "api -X PATCH repos/owner/repo/check-runs/99 --input -", "api repos/owner/repo/check-runs --input carry.json"
    assert calls.index(patch) < calls.index(f"git fetch -q origin {PUSHED}") < calls.index(post)
    assert json.loads((tmp_path / "pushed" / "work" / "carry.json").read_text())["head_sha"] == PUSHED
    run, calls = run_step(tmp_path / "nothing", "report", "check", rules, says(""), check_env(tmp_path / "nothing"))
    assert run.returncode == 0 and patch in calls and post not in calls
    same = [rules[0], ("headRefOid", HEAD + "\n", 0)]
    run, calls = run_step(tmp_path / "same", "report", "check", same, says(carry), check_env(tmp_path / "same"))
    assert run.returncode == 0 and post not in calls and not any(c.startswith("git ") for c in calls)
    # a failed read of the reviews stops the step before any check is written, as the shell's `set -e` did
    run, calls = run_step(tmp_path / "unread", "report", "check", [("pulls/7/reviews", "", 1)], says(carry),
                          check_env(tmp_path / "unread"))
    assert run.returncode != 0 and patch not in calls


VERDICT_FAKE = """import json, sys
if sys.argv[1] == "merges":
    print(json.dumps({{"owned": {owned!r}, "guarded": [], "waits": [], "text": ""}}))
elif sys.argv[1] == "check":
    print(json.dumps({{"name": "verdict", "head_sha": sys.argv[sys.argv.index("--head") + 1], "status": "completed",
                      "conclusion": "success", "output": {{"title": "Approved", "summary": "ok"}}}}))
elif sys.argv[1] == "carry":
    print({carry!r}, end="")
"""


def test_the_check_is_neutral_while_main_has_no_review_report_py(tmp_path):
    """The pull request that brings the script runs the new workflow on main's checkout, which lacks the script: the check
    is neutral with a title that says so (as for verdict.py before its merge), never left in progress, and the step
    `pushed`, which reads the check's outputs, does not run. A step that runs the script needs it: it fails."""
    step = the_step("report", "check")
    work = tmp_path / "work" / ".github"
    work.mkdir(parents=True)
    fake, bin_ = tmp_path / "fake", tmp_path / "bin"
    fake.mkdir()
    bin_.mkdir()
    (fake / "rules.json").write_text("[]")
    (bin_ / "gh").write_text("#!/bin/sh\necho \"$*\" >> \"$FAKE/log\"\ncat > /dev/null\n")
    (bin_ / "gh").chmod(0o755)
    env = {"PATH": f"{bin_}:/usr/bin:/bin", "FAKE": str(fake), "CHECK": "99", "GITHUB_REPOSITORY": "owner/repo"}
    run = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=work.parent, env=env,
                         capture_output=True, text=True, check=False)
    assert run.returncode == 0, run.stderr
    [call] = (fake / "log").read_text().splitlines()
    assert call.startswith("api -X PATCH repos/owner/repo/check-runs/99 -f status=completed -f conclusion=neutral")
    assert "Main has no review_report.py yet" in call
    assert the_step("report", "review_report.py pushed")["if"].replace(" ", "") == "steps.check.outputs.conclusion!=''"
    steps = yaml.safe_load(REVIEW.read_text())["jobs"]["report"]["steps"]
    for later in steps[steps.index(step) + 1:]:
        if "review_report.py" in later.get("run", ""):
            assert "steps.check.outputs." in str(later.get("if", "")), (later["name"], "needs the check's outputs")


def test_only_the_command_check_writes_a_check_run():
    """The reviewer app's token writes the check `verdict` in the step `check` only; no other command of the
    script calls the Checks API, so a token of another step cannot write it."""
    tree = ast.parse(SCRIPT.read_text())
    writers = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)
               for c in ast.walk(node) if isinstance(c, ast.Constant) and isinstance(c.value, str) and "check-runs" in c.value}
    writers |= {node.name for node in tree.body if isinstance(node, ast.FunctionDef)
                for c in ast.walk(node) if isinstance(c, ast.JoinedStr) and "check-runs" in ast.unparse(c)}
    assert writers == {"check"}, writers


def test_a_command_that_the_script_does_not_know_fails_with_its_usage():
    run = subprocess.run([sys.executable, "-I", str(SCRIPT), "approve"], capture_output=True, text=True, check=False)
    assert run.returncode == 2 and "usage: review_report.py" in run.stderr and "merge" in run.stderr
    run = subprocess.run([sys.executable, "-I", str(SCRIPT)], capture_output=True, text=True, check=False)
    assert run.returncode == 2


def test_a_refused_auto_merge_of_a_merged_pull_request_moves_no_issue(tmp_path):
    """On the last refused try: a pull request that merged or closed meanwhile keeps its issue; it still
    gets the label rerun-needed, and the step fails, as before."""
    code = ("pulls/7/files", json.dumps({"filename": "app/x.py", "status": "modified", "patch": "+a"}) + "\n", 0)
    view = [("--json headRefName", "abc-283-x\n", 0), ("--json title", "A title\n", 0)]
    more = {"TRIES": "1", "WAIT": "0", "LINEAR_API_KEY": "key"}
    for state in ("MERGED", "CLOSED"):
        rules = [code, (MERGE, MODIFIED, 1), ("--json state --jq .state", state + "\n", 0), *view]
        run, calls = run_step(tmp_path / state, "report", REPORT_MERGE, rules, {".github/linear.py": FAKE_LINEAR}, more)
        assert run.returncode == 1 and ADD_RERUN_LABEL in calls, run.stdout + run.stderr
        assert [c for c in calls if c.startswith("linear ")] == ["linear key-from abc-283-x A title"], state
        assert f"::notice::PR #7 is {state.lower()}: ABC-9 stays as it is" in run.stdout


def review_text(*args):
    """`wait_text` of main's script, loaded by its path."""
    spec = importlib.util.spec_from_file_location("review_report_text", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.wait_text(*args)


def test_the_texts_name_the_products_limits_file(tmp_path, monkeypatch):
    """The limits file comes from OWNER_LIMITS_FILE, as verdict.py reads it: with `quota.toml` the owner's note names it,
    never `limits.toml`. With no value, the text is this product's. (The gates' check names are gates_failed.py's: GATES_CHECKS.)"""
    view = [("--json state --jq .state", "OPEN\n", 0), ("--json autoMergeRequest", "true\n", 0),
            ("--json headRefName", "abc-9-x\n", 0), ("--json title", "A title\n", 0)]
    linear = {".github/linear.py": FAKE_LINEAR}
    for name, more, limits in (("default", {}, "owner's key of limits.toml"),
                               ("other", {"OWNER_LIMITS_FILE": "quota.toml"}, "owner's key of quota.toml")):
        owned = ("pulls/7/files", json.dumps({"filename": ".github/workflows/x.yml", "status": "modified", "patch": "+a"})
                 + "\n", 0)
        run, _ = run_step(tmp_path / name / "owned", "report", REPORT_MERGE, [owned, *view], linear,
                              {"LINEAR_API_KEY": "key", **more})
        assert run.returncode == 0, run.stdout + run.stderr
        note = (tmp_path / name / "owned" / "work" / "owner.md").read_text()
        assert "merges (.github/CODEOWNERS):" in note, name  # the step's folder has the list `guarded`
        monkeypatch.chdir(tmp_path)  # a folder with no list: the old words, with the product's limits file
        monkeypatch.setattr(os, "environ", {**os.environ, **more})
        assert limits in review_text("7", [".github/CODEOWNERS"], ""), name


FOLLOW_LINEAR = """LABELS = ("follow-up", "fast-lane", "hands-off")
import json, os, sys
if __name__ == "__main__":
    with open("linear.log", "a") as log:
        log.write(" ".join(sys.argv[1:]) + "\\n")
    if sys.argv[1] == "key-from":
        print("ABC-303")
    elif sys.argv[1] == "list":
        print(json.dumps([{"labels": json.loads(os.environ["ISSUE_LABELS"]), "areas": json.loads(os.environ.get("ISSUE_AREAS", '["workflow"]')), "description": os.environ.get("ISSUE_TEXT", "")}]))
    elif sys.argv[1] == "follow-up":
        if os.environ.get("FOLLOW_FAILS"):
            sys.exit(1)
        print("ABC-400 appended")
"""


def verdict_review(word: str, findings: list, when: str, **more: object) -> str:
    data = {"pull_request": 7, "commit": "c" * 40, "round": 2, "verdict": word, "findings": findings, **more}
    state = "CHANGES_REQUESTED" if word != "approve" else "APPROVED"
    return json.dumps({"user": {"login": "maurolopes-reviewer[bot]"}, "state": state, "submitted_at": when,
                       "body": f"Summary.\n\n```json\n{json.dumps(data)}\n```\n"}) + "\n"


LINE = {"id": "R2-1", "blocking": False, "file": "a.py", "line": 3, "summary": "A test is missing.", "follow_up": True}


def owner_approve(tmp_path: Path, reviews: str, labels: str = '["workflow"]', **more: str):
    view = [("--json state --jq .state", "OPEN", 0), ("--json headRefName", "abc-303-x\n", 0), ("--json title", "T\n", 0),
            ("pulls/7/reviews", reviews, 0)]
    env = {"LINEAR_API_KEY": "k", "HEAD": HEAD, "ISSUE_LABELS": labels, **more}
    run, calls = run_step(tmp_path, "report", "review_report.py owner-approved", view, {".github/linear.py": FOLLOW_LINEAR}, env)
    log = tmp_path / "work" / "linear.log"
    return run, calls, log.read_text().splitlines() if log.exists() else []


def test_the_owners_approve_files_the_follow_up_lines_of_the_last_review(tmp_path):
    """OWL-19: a review that ended in a needs-decision wrote follow-up lines for the approve that follows. The owner's
    approve runs no model, so the report files them into the Area's collecting issue. A review with none files nothing,
    and so does the reviewer's own approve (it filed its lines)."""
    old = verdict_review("request-changes", [{**LINE, "id": "R1-9"}], "2026-11-25T10:00:00Z")
    last = verdict_review("needs-decision", [LINE, {**LINE, "id": "R2-2", "follow_up": False, "fix_now": True}], "2026-11-25T11:00:00Z",
                          decision="Q?")
    owner = verdict_review("approve", [], "2026-11-25T12:00:00Z", approved_by="maurolopes")
    run, _, log = owner_approve(tmp_path / "files", old + last + owner)
    assert run.returncode == 0, run.stdout + run.stderr
    command = next(line for line in log if line.startswith("follow-up"))
    assert command.startswith("follow-up ABC --area workflow --from PR #7, round 2, ccccccc, depth 1 ") and "--priority low" in command
    assert (tmp_path / "files" / "work" / "ABC-303-follow-up.md").read_text() == "- [ ] R2-1 a.py:3: A test is missing.\n"
    asked = verdict_review("request-changes", [LINE], "2026-11-25T11:00:00Z")
    run, _, log = owner_approve(tmp_path / "changes", old + asked + owner)
    assert any(line.startswith("follow-up ABC --area workflow") for line in log), log
    for name, reviews in (("none", verdict_review("needs-decision", [{**LINE, "follow_up": False, "fix_now": True}], "2026-11-25T11:00:00Z")),
                          ("approve", verdict_review("approve", [LINE], "2026-11-25T11:00:00Z")), ("no review", "")):
        run, _, log = owner_approve(tmp_path / name, reviews)
        assert run.returncode == 0 and not any(line.startswith("follow-up") for line in log), name
        assert any(line == "state ABC-303 Approved" for line in log), name


def test_the_owners_approve_follow_up_depth_and_failure(tmp_path):
    """A pull request of a follow-up issue files no line (the depth rule, OWL-225): its `follow_up` lines need the owner's
    choice, so one comment holds them (OWL-230). With no such line it writes nothing. A failure to file, or no Area, writes
    one comment with the lines, and the approve still goes on."""
    last = verdict_review("needs-decision", [LINE], "2026-11-25T11:00:00Z")
    text = "From: PR #3, round 1, abc1234, depth 2\nFrom: PR #4, round 1, abc1234\n"
    run, calls, log = owner_approve(tmp_path / "deep", last, '["workflow", "follow-up"]', ISSUE_TEXT=text)
    assert run.returncode == 0 and not any(line.startswith("follow-up") for line in log), log
    assert any(line == "state ABC-303 Approved" for line in log), log
    comment = [c for c in calls if c.startswith("pr comment 7")]
    assert len(comment) == 1 and "carries `follow-up`" in comment[0] and "R2-1 a.py:3" in "\n".join(calls), calls
    one = verdict_review("request-changes", [{"id": "R1-4", "blocking": False, "file": "b.py", "line": 9, "summary": "Stale.",
                                              "fix_now": True}], "2026-11-25T10:00:00Z", round=1)
    two = verdict_review("needs-decision", [], "2026-11-25T11:00:00Z", previous=[{"id": "R1-4", "fixed": False, "fix_now": True}])
    run, calls, log = owner_approve(tmp_path / "fixnow", one + two, '["workflow", "follow-up"]')
    assert run.returncode == 0 and not any(line.startswith("follow-up") for line in log), log
    assert not [c for c in calls if c.startswith("pr comment")], calls
    assert any(line == "state ABC-303 Approved" for line in log), log
    run, calls, log = owner_approve(tmp_path / "fails", last, FOLLOW_FAILS="1")
    comment = [c for c in calls if c.startswith("pr comment 7")]
    assert run.returncode == 0 and "::warning::" in run.stdout and len(comment) == 1 and "R2-1 a.py:3" in "\n".join(calls)
    run, calls, log = owner_approve(tmp_path / "noarea", last, ISSUE_AREAS="[]")
    assert run.returncode == 0 and not any(line.startswith("follow-up") for line in log)
    assert len([c for c in calls if c.startswith("pr comment 7")]) == 1


def test_the_owners_approve_files_an_open_round_one_fix_now_finding_and_reads_the_area_group(tmp_path):
    """OWL-23: a round-1 fix_now finding that round 2 leaves open (`previous`) is a follow-up line too, with its round-1
    id, file, line and summary. The Area is the issue's label of the group Area (`areas`), never another label."""
    one = verdict_review("request-changes", [{"id": "R1-4", "blocking": False, "file": "b.py", "line": 9, "summary": "A name is stale.",
                                              "fix_now": True}], "2026-11-25T10:00:00Z", round=1)
    two = verdict_review("needs-decision", [LINE], "2026-11-25T11:00:00Z",
                         previous=[{"id": "R1-4", "fixed": False, "fix_now": True}, {"id": "R1-5", "fixed": True, "fix_now": True}])
    run, _, log = owner_approve(tmp_path / "open", one + two, '["Bug", "workflow"]', ISSUE_AREAS='["workflow"]')
    assert run.returncode == 0, run.stdout + run.stderr
    assert next(line for line in log if line.startswith("follow-up")).startswith("follow-up ABC --area workflow ")
    assert (tmp_path / "open" / "work" / "ABC-303-follow-up.md").read_text() == (
        "- [ ] R2-1 a.py:3: A test is missing.\n- [ ] R1-4 b.py:9: A name is stale.\n")
    three = verdict_review("needs-decision", [], "2026-11-25T12:00:00Z", round=3, previous=[{"id": "R2-9", "fixed": True}])
    run, _, log = owner_approve(tmp_path / "round3", one + two + three)
    assert run.returncode == 0, run.stdout + run.stderr
    assert (tmp_path / "round3" / "work" / "ABC-303-follow-up.md").read_text() == "- [ ] R1-4 b.py:9: A name is stale.\n"


def test_the_owners_approve_reads_only_the_current_round_count_and_keeps_open_fix_now_lines_past_the_cap(tmp_path):
    """OWL-23 round 1: an open fix_now of an earlier count is not filed again, and five follow_up lines do not drop an open one."""
    old1 = verdict_review("request-changes", [{"id": "R1-4", "blocking": False, "file": "b.py", "line": 9, "summary": "Old.",
                                               "fix_now": True}], "2026-11-25T09:00:00Z", round=1)
    old2 = verdict_review("needs-decision", [], "2026-11-25T09:30:00Z", previous=[{"id": "R1-4", "fixed": False, "fix_now": True}])
    new1 = verdict_review("needs-decision", [LINE], "2026-11-25T10:00:00Z", round=1)
    run, _, _ = owner_approve(tmp_path / "count", old1 + old2 + new1)
    assert run.returncode == 0, run.stdout + run.stderr
    assert (tmp_path / "count" / "work" / "ABC-303-follow-up.md").read_text() == "- [ ] R2-1 a.py:3: A test is missing.\n"
    five = [{**LINE, "id": f"R2-{n}"} for n in range(1, 6)]
    r1 = verdict_review("request-changes", [{"id": "R1-4", "blocking": False, "file": "b.py", "line": 9, "summary": "Stale.",
                                             "fix_now": True}], "2026-11-25T10:00:00Z", round=1)
    r2 = verdict_review("needs-decision", five, "2026-11-25T11:00:00Z", previous=[{"id": "R1-4", "fixed": False, "fix_now": True}])
    run, _, _ = owner_approve(tmp_path / "cap", r1 + r2)
    assert run.returncode == 0, run.stdout + run.stderr
    lines = (tmp_path / "cap" / "work" / "ABC-303-follow-up.md").read_text().splitlines()
    assert len(lines) == 6 and lines[-1] == "- [ ] R1-4 b.py:9: Stale."


def merge_files(name: str) -> tuple[str, str, int]:
    return ("pulls/7/files", json.dumps({"filename": name, "status": "modified", "patch": "+a"}) + "\n", 0)


def test_auto_merge_tries_again_when_github_says_the_pull_request_is_clean_or_unstable(tmp_path):
    """OWL-104: GitHub refuses auto-merge for a pull request that it can merge at once ("is in unstable status", "is in clean
    status"): the next try merges at once. Before, the step failed with no label and no move, and nothing merged the pull request."""
    view = [("--json headRefName", "abc-104-x\n", 0), ("--json title", "A title\n", 0)]
    more = {"TRIES": "3", "WAIT": "0", "LINEAR_API_KEY": "key"}
    files = {".github/linear.py": FAKE_LINEAR}
    for word in ("unstable", "clean", "has_hooks"):
        refusal = f"GraphQL: Pull request Pull request is in {word} status (enablePullRequestAutoMerge)\n"
        rules = [merge_files("app/x.py"), (MERGE, refusal, 1, 1), ("--json state,autoMergeRequest", "no\n", 0), *view]
        run, calls = run_step(tmp_path / word, "report", REPORT_MERGE, rules, files, more)
        assert run.returncode == 0, run.stdout + run.stderr
        assert calls.count(MERGE) == 2 and ADD_RERUN_LABEL not in calls and not any(c.startswith("linear ") for c in calls), word
    # still refused on the last try: the label, the move to Merge with GitHub's answer and the run's link, exit 1
    refusal = "GraphQL: Pull request Pull request is in unstable status (enablePullRequestAutoMerge)\n"
    rules = [merge_files("app/x.py"), (MERGE, refusal, 1), ("--json state,autoMergeRequest", "no\n", 0), *view]
    run, calls = run_step(tmp_path / "never", "report", REPORT_MERGE, rules, files, {**more, "GITHUB_RUN_ID": "555"})
    assert run.returncode == 1 and calls.count(MERGE) == 3 and ADD_RERUN_LABEL in calls, run.stdout + run.stderr
    assert [c for c in calls if c.startswith("linear ")][-1] == "linear state ABC-9 Owner action"
    text = (tmp_path / "never" / "work" / "retry.md").read_text()
    assert "is in unstable status" in text and "run 555" in text and "after 3 tries" in text


def test_a_retry_never_makes_the_app_merge_a_workflow_file(tmp_path):
    """OWL-104: the workflow-file check runs before each try. A pull request that changes a workflow file is "blocked" at the
    first try (gh asks for auto-merge: refused as "clean"), and is clean at the retry: it gets the comment and no second merge."""
    workflow = merge_files(".github/workflows/x.yml")
    refusal = "GraphQL: Pull request Pull request is in clean status (enablePullRequestAutoMerge)\n"
    state = "--json mergeStateStatus"
    # a workflow file is a code owner's file: only the owner's label for this head sends it to auto_merge
    more = {"TRIES": "3", "WAIT": "0", "OWNER_APPROVED": "true", "HEAD": HEAD}
    head = ("--json headRefOid", HEAD + "\n", 0)
    # clean at the first read: the comment at once, no merge at all
    run, calls = run_step(tmp_path / "clean", "report", REPORT_MERGE, [workflow, head, (state, "CLEAN\n", 0)], more=more)
    assert run.returncode == 0 and MERGE not in calls and any(c.startswith("pr comment 7") for c in calls), run.stdout
    assert ADD_MERGE_NEEDED in calls and not any(c.startswith("linear ") for c in calls), "the label, and no move with no Linear key"
    # blocked at the first read, refused as "clean", clean at the retry: one merge try, then the comment
    rules = [workflow, head, (state, "BLOCKED\n", 0, 1), (state, "CLEAN\n", 0), (MERGE, refusal, 1),
             ("--json state,autoMergeRequest", "no\n", 0)]
    run, calls = run_step(tmp_path / "retry", "report", REPORT_MERGE, rules, more=more)
    assert run.returncode == 0 and calls.count(MERGE) == 1, run.stdout + run.stderr
    assert sum(c.startswith("pr comment 7") for c in calls) == 1 and ADD_LABEL not in calls
    assert calls.index(next(c for c in calls if c.startswith("pr comment 7"))) > calls.index(MERGE)
    assert calls.count(ADD_MERGE_NEEDED) == 1, "the label goes on once, after the comment of the retry that found the pull request clean"
    # OWL-239: with the issue, it goes to Owner action: an approved workflow change waits for the owner's merge. A merged pull request keeps its issue.
    view = [("--json headRefName", "abc-283-x\n", 0), ("--json title", "A title\n", 0)]
    more_linear = {**more, "LINEAR_API_KEY": "key"}
    run, calls = run_step(tmp_path / "linear", "report", REPORT_MERGE, [workflow, head, (state, "CLEAN\n", 0), *view],
                          {".github/linear.py": FAKE_LINEAR}, more_linear)
    assert run.returncode == 0 and ADD_MERGE_NEEDED in calls and [c for c in calls if c.startswith("linear ")][-1] == "linear state ABC-9 Owner action"
    run, calls = run_step(tmp_path / "merged", "report", REPORT_MERGE,
                          [workflow, head, (state, "CLEAN\n", 0), ("--json state --jq .state", "MERGED\n", 0), *view],
                          {".github/linear.py": FAKE_LINEAR}, more_linear)
    assert run.returncode == 0 and ADD_MERGE_NEEDED in calls and not any("linear state" in c for c in calls)


def test_an_unknown_refusal_of_auto_merge_escalates_at_once(tmp_path):
    """OWL-104: any answer that a new try cannot fix gets the label rerun-needed and the move to Owner action with GitHub's answer, and the
    step fails. Before, it failed with no label and no move."""
    view = [("--json headRefName", "abc-104-x\n", 0), ("--json title", "A title\n", 0)]
    answer = "GraphQL: Pull request is not mergeable (enablePullRequestAutoMerge)\n"
    more = {"TRIES": "3", "WAIT": "0", "LINEAR_API_KEY": "key", "GITHUB_RUN_ID": "555"}
    run, calls = run_step(tmp_path / "unknown", "report", REPORT_MERGE, [merge_files("app/x.py"), (MERGE, answer, 1), *view],
                          {".github/linear.py": FAKE_LINEAR}, more)
    assert run.returncode == 1 and calls.count(MERGE) == 1 and ADD_RERUN_LABEL in calls, run.stdout + run.stderr
    assert [c for c in calls if c.startswith("linear ")][1:] == ["linear comment ABC-9 --body-file retry.md",
                                                                 "linear state ABC-9 Owner action"]
    text = (tmp_path / "unknown" / "work" / "retry.md").read_text()
    assert "not mergeable" in text and "run 555" in text and "after 1 try" in text
    # a pull request that merged meanwhile keeps its issue, and still gets the label
    run, calls = run_step(tmp_path / "merged", "report", REPORT_MERGE,
                          [merge_files("app/x.py"), (MERGE, answer, 1), ("--json state --jq .state", "MERGED\n", 0), *view],
                          {".github/linear.py": FAKE_LINEAR}, more)
    assert run.returncode == 1 and ADD_RERUN_LABEL in calls and "linear state ABC-9 Owner action" not in calls


# OWL-124: a guarded file merges on the reviewer's guard check; the owner's files wait whatever the verdict says

START = ".workflow/start.py"  # a guarded file of this repository's list
LISTED: dict[str, str] = {}  # this repository's own list (.github/guarded), which run_step copies
UNSURE_TEXT = ("The reviewer approved PR #7. Its guard check did not pass for these files: .workflow/start.py (unsure: the new "
               "command's input is not checked). The owner adds the label owner-approved, or merges it.\n")


def guarded_approve(guards: list[dict] | None) -> str:
    """reviews.jsonl as the check step wrote it: the reviewer app's approve, with `guards` when given."""
    data: dict = {"pull_request": 7, "commit": HEAD, "round": 1, "verdict": "approve", "summary": "ok", "findings": []}
    if guards is not None:
        data["guards"] = guards
    return json.dumps({"user": {"login": "maurolopes-reviewer[bot]"}, "state": "APPROVED", "submitted_at": "2026-12-06T11:00:00Z",
                       "body": f"Summary.\n\n```json\n{json.dumps(data)}\n```\n", "html_url": "u"}) + "\n"


def guarded_merge(tmp_path: Path, name: str, guards: list[dict] | None, more: dict[str, str] | None = None):
    view = [("--json state", "OPEN\n", 0), ("--json autoMergeRequest", "true\n", 0), ("--json headRefName", "abc-124-x\n", 0),
            ("--json title", "A title\n", 0), ("--json headRefOid", HEAD + "\n", 0)]
    files = {".github/linear.py": FAKE_LINEAR, **LISTED, **({"reviews.jsonl": guarded_approve(guards)} if guards is not None else {})}
    return run_step(tmp_path, "report", REPORT_MERGE, [merge_files(name), *view], files,
                    {"LINEAR_API_KEY": "key", "HEAD": HEAD, "TRIES": "1", "WAIT": "0", **(more or {})})


def test_a_guarded_file_gets_auto_merge_only_when_its_guard_check_says_no(tmp_path):
    """The rows of the issue: a pull request that changes only .workflow/start.py gets auto-merge with `weakens: no`;
    it waits with `unsure`, with `yes` and with no entry (a missing reviews file too), with the comment that names the file
    and the reviewer's reason; the owner's label lifts the wait."""
    no = [{"file": START, "weakens": "no", "reason": "a new flag only"}]
    run, calls = guarded_merge(tmp_path / "no", START, no)
    assert run.returncode == 0 and MERGE in calls and ADD_LABEL not in calls, run.stdout + run.stderr
    assert "--disable-auto" not in " ".join(calls) and "the guard check passed" in run.stdout
    for case, guards in (("unsure", [{"file": START, "weakens": "unsure", "reason": "the new command's input is not checked."}]),
                         ("yes", [{"file": START, "weakens": "yes", "reason": "it drops a hook"}]),
                         ("missing", [{"file": "other.py", "weakens": "no", "reason": "x"}]), ("no-guards", None)):
        run, calls = guarded_merge(tmp_path / case, START, guards)
        assert run.returncode == 0 and MERGE not in calls and ADD_LABEL in calls, (case, run.stdout + run.stderr)
        assert "pr merge 7 -R owner/repo --disable-auto" in calls, "an earlier auto-merge goes off"
        assert [c for c in calls if c.startswith("linear ")][-1] == "linear state ABC-9 Owner action", case
    assert (tmp_path / "unsure" / "work" / "owner.md").read_text() == UNSURE_TEXT
    assert "(yes: it drops a hook)" in (tmp_path / "yes" / "work" / "owner.md").read_text()
    assert f"{START} (no entry: the verdict has no guard check for it)" in (tmp_path / "missing" / "work" / "owner.md").read_text()
    run, calls = guarded_merge(tmp_path / "lift", START, [], {"OWNER_APPROVED": "true"})
    assert run.returncode == 0 and MERGE in calls and ADD_LABEL not in calls, "the owner's label lifts the wait"
    assert f"auto-merge also for these files ({START})" in run.stdout


def test_an_owners_file_waits_whatever_the_guard_check_says(tmp_path):
    """A pull request that changes .github/verdict.py waits for the owner also when the verdict says `weakens: no` for
    it: the guard's own files are no guarded files."""
    run, calls = guarded_merge(tmp_path / "owner", ".github/verdict.py", [{"file": ".github/verdict.py", "weakens": "no", "reason": "x"}])
    assert run.returncode == 0 and MERGE not in calls and ADD_LABEL in calls, run.stdout + run.stderr
    text = (tmp_path / "owner" / "work" / "owner.md").read_text()
    assert text.startswith("The reviewer approved PR #7. It changes files that only the owner merges") and "- .github/verdict.py\n" in text
    assert "guard check" not in text


def test_the_step_before_the_check_turns_off_auto_merge_for_a_guarded_file(tmp_path):
    """`early` reads no verdict: a guarded change turns an earlier auto-merge off, and the merge step turns it on again
    when the guard check passed. A free file leaves it on."""
    from tests.test_ci import EARLY
    view = [("--json autoMergeRequest", "true\n", 0), ("--json headRefOid", HEAD + "\n", 0)]
    run, calls = run_step(tmp_path / "guarded", "report", EARLY, [merge_files(START), *view], LISTED, {"HEAD": HEAD})
    assert run.returncode == 0 and "pr merge 7 -R owner/repo --disable-auto" in calls, run.stdout + run.stderr
    run, calls = run_step(tmp_path / "free", "report", EARLY, [merge_files("app/x.py"), *view], LISTED, {"HEAD": HEAD})
    assert run.returncode == 0 and "pr merge 7 -R owner/repo --disable-auto" not in calls


def test_an_owners_file_and_a_guarded_file_wait_in_one_comment(tmp_path):
    """Both cases at once: the comment lists the owner's files, then the guarded file with the reviewer's reason."""
    both = ("pulls/7/files", "".join(json.dumps({"filename": name, "status": "modified", "patch": "+a"}) + "\n"
                                     for name in (".github/verdict.py", START)), 0)
    view = [("--json state", "OPEN\n", 0), ("--json autoMergeRequest", "false\n", 0), ("--json headRefName", "abc-124-x\n", 0),
            ("--json title", "A title\n", 0)]
    guards = [{"file": START, "weakens": "yes", "reason": "it drops a hook"}]
    files = {".github/linear.py": FAKE_LINEAR, **LISTED, "reviews.jsonl": guarded_approve(guards)}
    run, calls = run_step(tmp_path, "report", REPORT_MERGE, [both, *view], files, {"LINEAR_API_KEY": "key", "HEAD": HEAD})
    assert run.returncode == 0 and MERGE not in calls and ADD_LABEL in calls, run.stdout + run.stderr
    text = (tmp_path / "work" / "owner.md").read_text()
    assert "- .github/verdict.py\n" in text and f"- {START}" not in text
    assert f"Its guard check did not pass for these files: {START} (yes: it drops a hook)." in text
    # the guard check passed, and the owner's file still waits: no notice that says auto-merge
    ok = [{"file": START, "weakens": "no", "reason": "a flag"}]
    run, calls = run_step(tmp_path / "passed", "report", REPORT_MERGE, [both, *view],
                          {**files, "reviews.jsonl": guarded_approve(ok)}, {"LINEAR_API_KEY": "key", "HEAD": HEAD})
    assert run.returncode == 0 and MERGE not in calls and "the guard check passed" not in run.stdout, run.stdout


# OWL-168: the check `verdict` is the guard of a code owner's file, so the owner's label alone merges it

OWNER_FILE = ".github/verdict.py"  # a file of this repository's CODEOWNERS
OTHER_HEAD = "c" * 40


def held_check(tmp_path: Path, files: str, guards: list[dict] | None = None, more: dict[str, str] | None = None, head_now: str = HEAD):
    """The step `check` on the reviewer's approve (main's real verdict.py): the pull request changes `files`."""
    view = [("--json state", "OPEN\n", 0), ("--json autoMergeRequest", "true\n", 0), ("--json headRefName", "abc-168-x\n", 0),
            ("--json title", "A title\n", 0), ("--json headRefOid", head_now + "\n", 0)]
    rules = [("pulls/7/reviews", guarded_approve(guards), 0), merge_files(files), *view]
    run, calls = run_step(tmp_path, "report", "check", rules, {".github/linear.py": FAKE_LINEAR, **LISTED},
                          {**check_env(tmp_path), "LINEAR_API_KEY": "key", **(more or {})})
    work = tmp_path / "work"
    return run, calls, json.loads((work / "check.json").read_text()), (tmp_path / "output").read_text()


def test_an_approve_of_an_owners_file_gets_a_failed_check_until_the_owners_label(tmp_path):
    """The rows of the issue: the reviewer's approve of a pull request that changes a code owner's file gives `verdict` not
    passed, no auto-merge (an earlier one goes off), the label owner-approval-needed and the issue in Owner action. The same head with the owner's
    label gives `verdict` passed, and nothing waits (`merge` then turns auto-merge on). A label for another head lifts nothing."""
    run, calls, body, out = held_check(tmp_path / "wait", OWNER_FILE)
    assert run.returncode == 0, run.stdout + run.stderr
    assert body["conclusion"] == "failure" and body["output"]["title"] == "Waits for the owner's label"
    assert OWNER_FILE in body["output"]["summary"] and "owner-approved" in body["output"]["summary"]
    assert out == "conclusion=failure\n" and MERGE not in calls
    assert "api -X PATCH repos/owner/repo/check-runs/99 --input -" in calls
    assert ADD_LABEL in calls and "pr merge 7 -R owner/repo --disable-auto" in calls
    assert [c for c in calls if c.startswith("linear ")][-1] == "linear state ABC-9 Owner action"
    assert "approved PR #7. It changes files that only the owner merges" in (tmp_path / "wait" / "work" / "owner.md").read_text()
    run, calls, body, out = held_check(tmp_path / "label", OWNER_FILE, more={"OWNER_APPROVED": "true"})
    assert run.returncode == 0 and body["conclusion"] == "success" and out == "conclusion=success\n"
    assert ADD_LABEL not in calls and not any(c.startswith("linear ") and "Owner action" in c for c in calls)
    run, calls, body, out = held_check(tmp_path / "other", OWNER_FILE, more={"OWNER_APPROVED": "true"}, head_now=OTHER_HEAD)
    assert body["conclusion"] == "failure" and ADD_LABEL in calls, "the label stood for an older head"


def test_an_approve_that_waits_for_the_owner_warns_when_the_step_has_no_linear_key(tmp_path):
    """OWL-256: a pull request with an issue key but no LINEAR_API_KEY gets a warning that names the issue, not the line
    for a pull request with no issue."""
    run, calls, _body, _out = held_check(tmp_path / "nokey", OWNER_FILE, more={"LINEAR_API_KEY": ""})
    assert run.returncode == 0 and ADD_LABEL in calls and not any(c.startswith("linear ") and "Owner action" in c for c in calls)
    assert ("::warning::the pull request waits for the owner, and ABC-9 did not move to Owner action: "
            "no LINEAR_API_KEY in this step") in run.stdout
    assert "has no Linear issue" not in run.stdout


def test_an_approve_of_a_guarded_file_passes_only_with_its_guard_check(tmp_path):
    """A guarded file whose guard check passed keeps today's behaviour: the check passes and nothing escalates. One whose guard
    check did not pass waits for the label like a code owner's file, with the reviewer's reason in the check."""
    run, calls, body, out = held_check(tmp_path / "no", START, [{"file": START, "weakens": "no", "reason": "a flag"}])
    assert body["conclusion"] == "success" and out == "conclusion=success\n" and ADD_LABEL not in calls, run.stdout + run.stderr
    run, calls, body, out = held_check(tmp_path / "unsure", START, [{"file": START, "weakens": "unsure", "reason": "not checked."}])
    assert body["conclusion"] == "failure" and "unsure: not checked" in body["output"]["summary"] and ADD_LABEL in calls
    run, calls, body, out = held_check(tmp_path / "free", "app/x.py")
    assert body["conclusion"] == "success" and ADD_LABEL not in calls, "a free file waits for nothing"
    review = {"user": {"login": "maurolopes-reviewer[bot]"}, "state": "CHANGES_REQUESTED", "submitted_at": "2026-12-06T11:00:00Z",
              "body": "x\n\n```json\n" + json.dumps({"verdict": "request-changes", "round": 1}) + "\n```\n", "html_url": "u"}
    rules = [("pulls/7/reviews", json.dumps(review) + "\n", 0), merge_files(OWNER_FILE), ("--json headRefOid", HEAD + "\n", 0)]
    run, calls = run_step(tmp_path / "changes", "report", "check", rules, None, check_env(tmp_path / "changes"))
    assert run.returncode == 0 and ADD_LABEL not in calls, "a failed review reads no files and escalates nothing here"


def test_a_head_pushed_while_the_review_ran_waits_for_the_label_too(tmp_path):
    """`check` carries the approve to a head pushed while the review ran: for a code owner's file that carried check fails too."""
    carry = json.dumps({"name": "verdict", "head_sha": PUSHED, "status": "completed", "conclusion": "success",
                        "output": {"title": "Approved, carried", "summary": "s"}})
    files = {".github/verdict.py": VERDICT_FAKE.format(carry=carry, owned=[OWNER_FILE])}
    rules = [("pulls/7/reviews", reviews_line("APPROVED", "approve", "2026-10-28T11:00:00Z"), 0), merge_files(OWNER_FILE),
             ("--json state", "OPEN\n", 0), ("--json headRefName", "abc-168-x\n", 0), ("--json title", "A title\n", 0),
             ("headRefOid", PUSHED + "\n", 0)]
    run, _ = run_step(tmp_path, "report", "check", rules, {**files, ".github/linear.py": FAKE_LINEAR},
                      {**check_env(tmp_path), "LINEAR_API_KEY": "key"})
    assert run.returncode == 0, run.stdout + run.stderr
    written = json.loads((tmp_path / "work" / "carry.json").read_text())
    assert written["head_sha"] == PUSHED and written["conclusion"] == "failure"
    assert written["output"]["title"] == "Waits for the owner's label"


def reviews_text(owner: str = "") -> str:
    """The reviews file of a pull request: the reviewer app's approve, or the owner's (the reviewer app posts it)."""
    data: dict = {"pull_request": 7, "commit": HEAD, "round": 1, "verdict": "approve", "summary": "ok"}
    if owner:
        data["approved_by"] = owner
    return json.dumps({"user": {"login": "maurolopes-reviewer[bot]"}, "state": "APPROVED", "submitted_at": "2026-12-06T11:00:00Z",
                       "body": f"Summary.\n\n```json\n{json.dumps(data)}\n```\n", "html_url": "u"}) + "\n"


def test_a_branch_update_carries_an_approve_of_an_owners_file_as_a_failed_check(tmp_path, monkeypatch):
    """The job `carry` writes the approve's check to the head of a branch update. The reviewer's own approve of a code owner's file
    (or a guarded one whose guard check did not pass) waits for the label on the new head too, and so does a review that says `approved_by`
    (the review's text proves nothing); a free file and a failed check carry as they are."""
    spec = importlib.util.spec_from_file_location("review_jobs_hold", REPO / ".github" / "review_jobs.py")
    assert spec is not None and spec.loader is not None
    jobs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(jobs)
    changed = {"files": ""}
    monkeypatch.setattr(jobs, "gh", lambda *args, **kw: subprocess.CompletedProcess(args, 0, stdout=changed["files"]))
    monkeypatch.chdir(tmp_path)
    for name, value in (("PR", "7"), ("GITHUB_REPOSITORY", "owner/repo"), ("REVIEWER", "maurolopes-reviewer[bot]")):
        monkeypatch.setenv(name, value)
    passed = {"name": "verdict", "head_sha": PUSHED, "status": "completed", "conclusion": "success", "details_url": "u",
              "output": {"title": "Approved, carried from aaaaaaa", "summary": "s"}}

    def carried(name: str, reviews: str, status: dict = passed) -> dict:
        (tmp_path / "reviews.jsonl").write_text(reviews)
        changed["files"] = merge_files(name)[1]
        return jobs.held_carry(dict(status))  # type: ignore[no-any-return]

    held = carried(OWNER_FILE, reviews_text())
    assert held["conclusion"] == "failure" and held["head_sha"] == PUSHED and held["details_url"] == "u"
    assert held["output"]["title"] == "Waits for the owner's label" and OWNER_FILE in held["output"]["summary"]
    owners = carried(OWNER_FILE, reviews_text("maurolopes"))
    assert owners["conclusion"] == "failure", "approved_by is text of the review: a label stands for one head, so the new head waits"
    assert carried("app/x.py", reviews_text()) == passed, "a free file waits for nothing"
    assert carried(START, reviews_text())["conclusion"] == "failure", "no guard check in the verdict: a guarded file waits"
    failed = {**passed, "conclusion": "failure"}
    assert carried(OWNER_FILE, reviews_text(), failed) == failed


def labeled_event(tmp_path: Path, sender: str = "maurolopes", label: str = "owner-approved", action: str = "labeled", draft: bool = False) -> dict[str, str]:
    """The environment of the step `check` in a run that the label started: the event's payload and the runner's variables. The step
    has no OWNER_APPROVED: the workflow gives it to `early` and `merge` only."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"action": action, "label": {"name": label}, "sender": {"login": sender},
                                 "pull_request": {"draft": draft, "head": {"sha": HEAD}}}))
    return {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_EVENT_PATH": str(event), "GITHUB_TRIGGERING_ACTOR": sender,
            "GITHUB_REPOSITORY_OWNER": "maurolopes"}


def test_the_step_check_reads_the_owners_label_from_the_event_because_the_workflow_gives_it_no_variable(tmp_path):
    """R1-1: the step `check` has no OWNER_APPROVED in the workflow, so the label must lift the hold from the run's own event, by
    main's verdict.py `owner` (only the repository owner's own label, on a ready pull request). Any other label, sender, actor, event or a
    draft lifts nothing."""
    step_env = the_step("report", "check")["env"]
    assert "OWNER_APPROVED" not in step_env, "if the workflow gives the step the variable, this test and `owner_label` can go"
    for case, more, want in (("owner", labeled_event(tmp_path / "owner"), "success"),
                             ("sender", labeled_event(tmp_path / "sender", sender="someone"), "failure"),
                             ("label", labeled_event(tmp_path / "label", label="decide"), "failure"),
                             ("action", labeled_event(tmp_path / "action", action="synchronize"), "failure"),
                             ("draft", labeled_event(tmp_path / "draft", draft=True), "failure"),
                             ("actor", {**labeled_event(tmp_path / "actor"), "GITHUB_TRIGGERING_ACTOR": "someone"}, "failure"),
                             ("event", {**labeled_event(tmp_path / "event"), "GITHUB_EVENT_NAME": "workflow_dispatch"}, "failure"),
                             ("none", {}, "failure")):
        run, calls, body, out = held_check(tmp_path / f"run-{case}", OWNER_FILE, more=more)
        assert run.returncode == 0, (case, run.stdout + run.stderr)
        assert body["conclusion"] == want and out == f"conclusion={want}\n", case
        assert (ADD_LABEL in calls) == (want == "failure"), case
    unread = {**labeled_event(tmp_path / "unread"), "GITHUB_EVENT_PATH": str(tmp_path / "missing.json")}
    assert held_check(tmp_path / "run-unread", OWNER_FILE, more=unread)[2]["conclusion"] == "failure"


def test_a_head_pushed_while_the_review_ran_waits_even_when_the_label_stood_for_the_older_head(tmp_path):
    """The label stood for the head the review read, never for a later one: the carried check of the new head fails."""
    carry = json.dumps({"name": "verdict", "head_sha": PUSHED, "status": "completed", "conclusion": "success",
                        "output": {"title": "Approved, carried", "summary": "s"}})
    files = {".github/verdict.py": VERDICT_FAKE.format(carry=carry, owned=[OWNER_FILE])}
    rules = [("pulls/7/reviews", reviews_line("APPROVED", "approve", "2026-10-28T11:00:00Z"), 0), merge_files(OWNER_FILE),
             ("--json state", "OPEN\n", 0), ("--json headRefName", "abc-168-x\n", 0), ("--json title", "A title\n", 0),
             ("headRefOid", HEAD + "\n", 0, 1), ("headRefOid", PUSHED + "\n", 0)]
    run, _ = run_step(tmp_path, "report", "check", rules, {**files, ".github/linear.py": FAKE_LINEAR},
                      {**check_env(tmp_path), "LINEAR_API_KEY": "key", "OWNER_APPROVED": "true"})
    assert run.returncode == 0, run.stdout + run.stderr
    assert json.loads((tmp_path / "work" / "check.json").read_text())["conclusion"] == "success", "the labeled head passes"
    assert json.loads((tmp_path / "work" / "carry.json").read_text())["conclusion"] == "failure", "the new head waits"


def test_the_owner_note_names_only_the_code_owners_file_when_the_list_guarded_exists(tmp_path, monkeypatch):
    """With `.github/guarded`, an owner's key of limits and AGENTS.md's section are guarded changes, not the owner's files:
    the note names only `.github/CODEOWNERS`. With no list it keeps the old words."""
    monkeypatch.chdir(tmp_path)
    old = review_text("7", [".github/CODEOWNERS"], "")
    assert "owner's key of" in old and "Autonomous runs" in old
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "guarded").write_text("")
    new = review_text("7", [".github/CODEOWNERS"], "")
    assert "merges (.github/CODEOWNERS):" in new and "Autonomous runs" not in new
