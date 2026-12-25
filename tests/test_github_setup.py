""".workflow/github_setup.py (`owlcode github-setup`): a product's repository set up the way the loop needs it. A fake `gh`
records each write and sends nothing."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / ".workflow" / "github_setup.py"
SPEC = importlib.util.spec_from_file_location("github_setup", SCRIPT)
assert SPEC and SPEC.loader
setup = importlib.util.module_from_spec(SPEC)
sys.modules["github_setup"] = setup
SPEC.loader.exec_module(setup)

NAME = "acme/product"
PRT = "on:\n  pull_request_target:\n    types: [labeled]\n"
PUBLIC = {"private": False}

MERGES = {"allow_merge_commit": True, "allow_squash_merge": False, "allow_rebase_merge": False, "delete_branch_on_merge": True,
          "allow_auto_merge": True, "allow_update_branch": False, "private": True}


class FakeGitHub:
    """The replies by path; every write is recorded, never sent."""

    def __init__(self, replies: dict[str, Any]) -> None:
        self.replies = replies
        self.writes: list[tuple[str, str, Any]] = []
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    def __call__(self, path: str, *args: str, body: dict[str, Any] | None = None, allow_404: bool = False) -> Any:
        self.calls.append((path, args))
        if "--method" in args:
            self.writes.append((args[args.index("--method") + 1], path, body))
            return {}
        return self.replies.get(path)


def right_labels() -> list[dict[str, Any]]:
    """The repository's labels as GitHub lists them when every label of the loop is as the script wants it."""
    return [{"name": n, "color": c, "description": t} for n, c, t in [*setup.LABELS, *setup.area_labels({})]]


LABELS_PATH = f"repos/{NAME}/labels?per_page=100&page=1"


def run(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], replies: dict[str, Any], *args: str) -> tuple[FakeGitHub, str, int]:
    fake = FakeGitHub({f"repos/{NAME}": dict(MERGES), LABELS_PATH: right_labels(), **replies})
    monkeypatch.setattr(setup, "gh", fake)
    opened: list[str] = []
    monkeypatch.setattr(setup.webbrowser, "open", opened.append)
    code = setup.main([NAME, *args])
    out = capsys.readouterr().out
    return fake, out + "".join(f"opened {u}\n" for u in opened), code


def test_a_new_ruleset_requires_the_checks_without_an_up_to_date_branch(monkeypatch, capsys) -> None:
    fake, said, code = run(monkeypatch, capsys, {}, "--check", "python", "--check", "verdict", "--code-owners", "--bypass-admin",
                           "--auto-merge", "--no-browser")
    assert code == 0 and "ruleset: creating 'main'" in said and "adds check verdict" in said
    [(method, path, body)] = fake.writes
    assert (method, path) == ("POST", f"repos/{NAME}/rulesets")
    checks = next(r for r in body["rules"] if r["type"] == "required_status_checks")["parameters"]
    assert checks["strict_required_status_checks_policy"] is False, "pull requests merge in parallel (agents/README.md)"
    assert [c["context"] for c in checks["required_status_checks"]] == ["python", "verdict"]
    review = next(r for r in body["rules"] if r["type"] == "pull_request")["parameters"]
    assert review["require_code_owner_review"] is True and review["allowed_merge_methods"] == ["merge"]
    assert body["bypass_actors"] == [setup.ADMIN]


def test_an_existing_ruleset_keeps_the_owners_rules_and_its_checks_without_check(monkeypatch, capsys) -> None:
    current = {"id": 7, "name": "main", "enforcement": "active", "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
               "bypass_actors": [{"actor_id": 9, "actor_type": "Integration", "bypass_mode": "always"}],
               "rules": [{"type": "required_signatures"}, {"type": "required_status_checks", "parameters": {
                   "strict_required_status_checks_policy": False, "do_not_enforce_on_create": False,
                   "required_status_checks": [{"context": "python", "integration_id": 1}]}}]}
    replies = {f"repos/{NAME}/rulesets": [{"id": 7, "name": "main"}], f"repos/{NAME}/rulesets/7": current}
    fake, said, _ = run(monkeypatch, capsys, replies, "--auto-merge", "--no-browser")
    assert "keeps rule required_signatures (not managed by this script)" in said
    assert "keeps the bypass list (Integration 9; not managed by this script)" in said
    [(method, path, body)] = fake.writes
    assert (method, path) == ("PUT", f"repos/{NAME}/rulesets/7")
    assert {"type": "required_signatures"} in body["rules"]
    kept = next(r for r in body["rules"] if r["type"] == "required_status_checks")
    assert kept["parameters"]["required_status_checks"] == [{"context": "python", "integration_id": 1}]
    fake, said, _ = run(monkeypatch, capsys, replies, "--no-checks", "--auto-merge", "--no-browser")
    assert "removes check python" in said
    assert not any(r["type"] == "required_status_checks" for r in fake.writes[0][2]["rules"])


def test_a_setup_without_code_owners_removes_an_existing_code_owner_review_and_says_so(monkeypatch, capsys) -> None:
    """OWL-168: the check `verdict` is the guard of a code owner's file and the label alone merges it, so the recommended command
    has no `--code-owners`: the step turns an existing code owner review off and prints that line. A dry run sends nothing."""
    current = {"id": 3, **setup.ruleset(["python", "verdict"], code_owners=True)}
    replies = {f"repos/{NAME}/rulesets": [{"id": 3, "name": "main"}], f"repos/{NAME}/rulesets/3": current}
    fake, said, code = run(monkeypatch, capsys, replies, "--dry-run", "--auto-merge", "--no-browser")
    assert code == 0 and fake.writes == []
    assert "ruleset:   removes the code owner review (the check verdict is the guard of a code owner's file)" in said
    fake, said, code = run(monkeypatch, capsys, replies, "--auto-merge", "--no-browser")
    [(method, path, body)] = fake.writes
    assert (method, path) == ("PUT", f"repos/{NAME}/rulesets/3")
    assert next(r for r in body["rules"] if r["type"] == "pull_request")["parameters"]["require_code_owner_review"] is False
    fake, said, code = run(monkeypatch, capsys, replies, "--code-owners", "--auto-merge", "--no-browser")
    assert fake.writes == [] and "code owner review" not in said, "the flag still keeps the review, for a repository that wants it"


def test_a_ruleset_that_matches_sends_nothing(monkeypatch, capsys) -> None:
    wanted = setup.ruleset(["python", "verdict"], code_owners=True, bypass_admin=True)
    replies = {f"repos/{NAME}/rulesets": [{"id": 3, "name": "main"}], f"repos/{NAME}/rulesets/3": {"id": 3, **wanted}}
    fake, said, code = run(monkeypatch, capsys, replies, "--check", "python", "--check", "verdict", "--code-owners", "--bypass-admin",
                           "--auto-merge", "--no-browser")
    assert code == 0 and fake.writes == []
    assert "ruleset: unchanged (required checks: python, verdict)" in said
    assert "merges: already merge commits only" in said


def _with_admin_mode(mode: str, others: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    wanted = setup.ruleset(["python", "verdict"], bypass_admin=True)
    admin = {**setup.ADMIN, "bypass_mode": mode}
    return {"id": 3, **wanted, "bypass_actors": [admin, *(others or [])]}


def _ruleset_replies(current: dict[str, Any]) -> dict[str, Any]:
    return {f"repos/{NAME}/rulesets": [{"id": 3, "name": "main"}], f"repos/{NAME}/rulesets/3": current}


def test_the_admin_role_bypasses_through_a_pull_request_only_never_with_a_direct_push(monkeypatch, capsys) -> None:
    """OWL-237: the mode `always` lets any token of the owner's account push to main. The mode `pull_request` keeps the merge by
    hand. A new ruleset gets it, an existing one with `always` is corrected and the step says so, one with it is unchanged."""
    assert setup.ADMIN["bypass_mode"] == "pull_request"
    fake, said, _ = run(monkeypatch, capsys, {}, "--check", "python", "--bypass-admin", "--auto-merge", "--no-browser")
    assert fake.writes[0][2]["bypass_actors"] == [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}]
    replies = _ruleset_replies(_with_admin_mode("always"))
    fake, said, code = run(monkeypatch, capsys, replies, "--check", "python", "--check", "verdict", "--bypass-admin", "--dry-run",
                           "--auto-merge", "--no-browser")
    assert code == 0 and fake.writes == []
    assert "ruleset:   the admin role bypasses through a pull request only (was: always)" in said
    assert "changes the bypass list" not in said
    fake, said, _ = run(monkeypatch, capsys, replies, "--check", "python", "--check", "verdict", "--bypass-admin", "--auto-merge",
                        "--no-browser")
    [(method, path, body)] = fake.writes
    assert (method, path) == ("PUT", f"repos/{NAME}/rulesets/3")
    assert body["bypass_actors"] == [setup.ADMIN]
    replies = _ruleset_replies(_with_admin_mode("pull_request"))
    fake, said, _ = run(monkeypatch, capsys, replies, "--check", "python", "--check", "verdict", "--bypass-admin", "--auto-merge",
                        "--no-browser")
    assert fake.writes == [] and "ruleset: unchanged" in said


def test_an_admin_role_with_the_mode_always_is_corrected_without_the_flag_and_other_actors_stay(monkeypatch, capsys) -> None:
    other = {"actor_id": 9, "actor_type": "Integration", "bypass_mode": "always"}
    replies = _ruleset_replies(_with_admin_mode("always", [other]))
    fake, said, _ = run(monkeypatch, capsys, replies, "--check", "python", "--check", "verdict", "--auto-merge", "--no-browser")
    assert "the admin role bypasses through a pull request only (was: always)" in said
    assert "keeps the bypass list (Integration 9; not managed by this script)" in said
    [(_, _, body)] = fake.writes
    assert body["bypass_actors"] == [setup.ADMIN, other], "the other actor keeps its mode `always`"


def test_the_merges_change_only_the_keys_that_differ_and_leave_the_update_button(monkeypatch, capsys) -> None:
    fake, said, _ = run(monkeypatch, capsys, {f"repos/{NAME}": {**MERGES, "allow_squash_merge": True, "allow_auto_merge": True}},
                        "--no-browser")
    patch = next(body for method, path, body in fake.writes if method == "PATCH")
    assert patch == {"allow_squash_merge": False, "allow_auto_merge": False}
    assert "merges: allow_squash_merge True -> False" in said


def test_each_variable_is_made_changed_or_left_and_a_bad_one_is_refused(monkeypatch, capsys) -> None:
    replies = {f"repos/{NAME}/actions/variables/B": {"value": "old"}, f"repos/{NAME}/actions/variables/C": {"value": "same"}}
    fake, said, _ = run(monkeypatch, capsys, replies, "--variable", "A=1", "--variable", "B=new", "--variable", "C=same", "--no-browser")
    variables = [(m, p) for m, p, _ in fake.writes if "variables" in p]
    assert variables == [("POST", f"repos/{NAME}/actions/variables"), ("PATCH", f"repos/{NAME}/actions/variables/B")]
    assert "variable A: new, 1" in said and "variable B: old -> new" in said and "variable C: already same" in said
    with pytest.raises(SystemExit) as refused:
        setup.main([NAME, "--variable", "no-equals"])
    assert refused.value.code == 2


def test_the_apps_are_the_ones_named_and_none_is_built_in(monkeypatch, capsys) -> None:
    _, said, _ = run(monkeypatch, capsys, {}, "--app", "acme-product-implementer", "--app", "acme-product-reviewer")
    assert "opened https://github.com/apps/acme-product-implementer/installations/new" in said
    assert "app acme-product-reviewer: tick 'product' under 'Only select repositories'" in said
    _, said, _ = run(monkeypatch, capsys, {}, "--no-browser")
    assert "apps: none named" in said and "github.com/apps/" not in said


def test_the_dry_run_reads_and_prints_and_sends_and_opens_nothing(monkeypatch, capsys) -> None:
    fake, said, code = run(monkeypatch, capsys, {f"repos/{NAME}": {**MERGES, "allow_squash_merge": True}}, "--dry-run", "--check", "python",
                           "--variable", "A=1", "--app", "acme-product-reviewer")
    assert code == 0 and fake.writes == []
    assert "ruleset: would create 'main'" in said and "variable A: new, 1" in said and "opened" not in said
    assert said.rstrip().endswith("dry run: nothing changed")


def test_the_labels_of_the_loop_are_made_set_and_then_left(monkeypatch, capsys) -> None:
    """OWL-238: a missing label is made, a label whose color or description differs is set, nothing is deleted, and a run after
    the real one prints "labels: unchanged" and sends nothing."""
    have = [row for row in right_labels() if row["name"] not in ("patch-needed", "backend", "rerun-needed")]
    have += [{"name": "Rerun-Needed", "color": "000000", "description": "old"}, {"name": "someone-elses", "color": "ffffff", "description": ""}]
    fake, said, code = run(monkeypatch, capsys, {LABELS_PATH: have}, "--dry-run")
    assert code == 0 and not [1 for _, p, _ in fake.writes if "/labels" in p]
    assert "label patch-needed: would make it (eb5757, The owner reads the workflow patch, then adds apply-workflow-patch)" in said
    assert "label backend: would make it" in said
    assert "label rerun-needed: would set color 000000 -> eb5757, description old -> The owner reruns the failed job that the comment names" in said
    assert "labels: unchanged" not in said and "someone-elses" not in said
    fake, said, code = run(monkeypatch, capsys, {LABELS_PATH: have})
    methods = [(m, p) for m, p, _ in fake.writes if "/labels" in p]
    assert methods == [("POST", f"repos/{NAME}/labels"), ("PATCH", f"repos/{NAME}/labels/Rerun-Needed"), ("POST", f"repos/{NAME}/labels")]
    assert {b["name"] for m, p, b in fake.writes if m == "POST" and p.endswith("/labels")} == {"patch-needed", "backend"}
    assert not [1 for m, _, _ in fake.writes if m == "DELETE"], "it never deletes a label"
    fake, said, code = run(monkeypatch, capsys, {})
    assert code == 0 and not [1 for _, p, _ in fake.writes if "/labels" in p] and "labels: unchanged" in said, "a second run lists nothing"


def test_a_label_merge_that_the_repository_still_has_is_listed_for_the_owner_to_delete(monkeypatch, capsys) -> None:
    """OWL-240: the old label is no longer made or set; the script names it and deletes nothing, with --dry-run or without."""
    have = [*right_labels(), {"name": "merge", "color": "eb5757", "description": "old"}]
    for args in (("--dry-run",), ()):
        fake, said, code = run(monkeypatch, capsys, {LABELS_PATH: have}, *args)
        assert code == 0 and "label merge: no longer used: delete it by hand" in said and not [1 for m, _, _ in fake.writes if m == "DELETE"]
    fake, said, code = run(monkeypatch, capsys, {LABELS_PATH: right_labels()})
    assert "no longer used" not in said, "a repository with no such label hears nothing"


def test_the_list_of_labels_holds_each_label_of_the_loop_once_within_githubs_limit() -> None:
    names = [n for n, _, _ in setup.LABELS]
    assert len(set(names)) == len(names) and names[:5] == ["owner-approval-needed", "merge-needed", "patch-needed", "rerun-needed", "review-start-needed"]
    assert names[5] == "move-issue-to-todo" and dict((n, t) for n, _, t in setup.LABELS)["move-issue-to-todo"] == "No session took the fix. Move the issue to Todo: the orchestrator starts a new session", "OWL-246"
    assert {"decide", "owner-approved", "apply-workflow-patch", "recheck"} <= set(names) and "merge" not in names
    assert all(len(t) <= setup.LABEL_TEXT_MAX and re.fullmatch(r"[0-9a-f]{6}", c) for _, c, t in [*setup.LABELS, *setup.area_labels({})])
    assert [n for n, _, _ in setup.area_labels({})] == ["backend", "frontend", "workflow", "infra", "orchestrator", "docs", "business"]


def test_a_products_areas_come_from_the_file_that_linear_py_reads(tmp_path, monkeypatch, capsys) -> None:
    areas = tmp_path / "areas.json"
    areas.write_text(json.dumps({"backend": "A long text " * 20, "billing": "x" * 300}))
    got = setup.area_labels({"LINEAR_AREAS_FILE": str(areas)})
    assert [n for n, _, _ in got] == ["backend", "billing"] and all(len(t) <= setup.LABEL_TEXT_MAX for _, _, t in got)
    assert got[0][1] == "26b5ce" and got[1][1] == setup.AREA_COLOR, "a default area keeps its color"
    areas.write_text(json.dumps({"backend": "My server"}))
    assert setup.area_labels({"LINEAR_AREAS_FILE": str(areas)}) == [("backend", "26b5ce", "My server")], "the file's text, also for a default name"
    areas.write_text("[]")
    with pytest.raises(setup.Failed, match="no JSON object"):
        setup.area_labels({"LINEAR_AREAS_FILE": str(areas)})


def test_no_environment_step_and_no_secret_flag() -> None:
    """The loop's keys stay repository secrets: the review workflow runs on `pull_request` and reads them there."""
    text = SCRIPT.read_text()
    assert "environment" not in text and "--no-environment" not in text and "secret set" not in text


@pytest.mark.skipif(not Path("/usr/bin/python3").exists() or not shutil.which("git"), reason="the Mac's Python")
def test_the_script_runs_on_the_macs_python() -> None:
    done = subprocess.run(["/usr/bin/python3", "-I", str(SCRIPT), "--help"], capture_output=True, text=True, check=False)
    assert done.returncode == 0 and "OWNER/REPO" in done.stdout


def test_gh_reads_a_404_only_when_allowed_and_names_the_paid_plan(monkeypatch) -> None:
    """`gh` itself, with `subprocess.run` replaced: the steps that read a missing variable or repository rely on its 404 rule."""
    replies: list[subprocess.CompletedProcess[str]] = []
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return replies.pop(0)

    monkeypatch.setattr(setup.subprocess, "run", fake_run)
    missing = '{"message": "Not Found", "status": "404"}'
    replies.append(subprocess.CompletedProcess([], 1, missing, ""))
    assert setup.gh(f"repos/{NAME}/actions/variables/A", allow_404=True) is None
    replies.append(subprocess.CompletedProcess([], 1, missing, ""))
    with pytest.raises(setup.Failed, match=r"failed: .*Not Found"):
        setup.gh(f"repos/{NAME}/actions/variables/A")
    replies.append(subprocess.CompletedProcess([], 1, '{"message": "Upgrade to GitHub Pro or make this repository public"}', ""))
    with pytest.raises(setup.Failed, match="paid plan"):
        setup.gh(f"repos/{NAME}/rulesets", "--method", "POST", body={"name": "main"})
    assert calls[-1][-2:] == ["--input", "-"], "a body goes on stdin"
    replies.append(subprocess.CompletedProcess([], 0, '{"value": "1"}', ""))
    assert setup.gh(f"repos/{NAME}/actions/variables/A") == {"value": "1"}


def _workflows(files: dict[str, str]) -> dict[str, Any]:
    import base64
    replies: dict[str, Any] = {f"repos/{NAME}/contents/.github/workflows": [{"path": p, "type": "file"} for p in files]}
    for p, text in files.items():
        replies[f"repos/{NAME}/contents/{p}"] = {"content": base64.b64encode(text.encode()).decode()}
    return replies


TWO = {".github/workflows/a.yml": PRT, ".github/workflows/b.yml": "name: b\n'on': [pull_request_target, push]\n",
       ".github/workflows/c.yml": "on:\n  pull_request:\n# pull_request_target in a comment\n", ".github/workflows/d.yml": "on: push\n"}
PATHS = [".github/workflows/a.yml", ".github/workflows/b.yml"]


def policy_run(monkeypatch, capsys, extra: dict[str, Any], *args: str, private: bool = False):
    replies = {f"repos/{NAME}": {**MERGES, "private": private}, **_workflows(TWO), **extra}
    return run(monkeypatch, capsys, replies, "--no-browser", *args)


def _policy(name: str, include: list[str], event: str = "pull_request_target") -> dict[str, Any]:
    return {"id": 4, "name": name, "enforcement": "active", "conditions": {"workflow_path": {"include": include}},
            "rules": [{"type": "restrict_action_events", "parameters": {"allowed_events": [event]}}]}


def test_a_public_repository_with_two_event_workflows_gets_one_policy_with_the_two_paths(monkeypatch, capsys) -> None:
    fake, said, code = policy_run(monkeypatch, capsys, {})
    assert code == 0 and "actions policy: creating 'allow pull_request_target' for " in said
    [(method, path, body)] = [w for w in fake.writes if "policies" in w[1]]
    assert (method, path) == ("POST", f"repos/{NAME}/actions/policies")
    assert body["name"] == "allow pull_request_target" and body["enforcement"] == "active"
    assert body["rules"] == [{"type": "restrict_action_events", "parameters": {"allowed_events": ["pull_request_target"]}}]
    assert body["conditions"] == {"workflow_path": {"include": PATHS}}


def test_a_policy_that_matches_sends_nothing(monkeypatch, capsys) -> None:
    extra = {f"repos/{NAME}/actions/policies": [{"id": 4}], f"repos/{NAME}/actions/policies/4": _policy("mine", PATHS)}
    fake, said, _ = policy_run(monkeypatch, capsys, extra)
    assert not [w for w in fake.writes if "policies" in w[1]] and "actions policy: unchanged ('mine'" in said


def test_a_policy_with_other_files_is_updated_and_one_with_another_target_is_left(monkeypatch, capsys) -> None:
    extra = {f"repos/{NAME}/actions/policies": [{"id": 4}], f"repos/{NAME}/actions/policies/4": _policy("mine", PATHS[:1])}
    fake, _, _ = policy_run(monkeypatch, capsys, extra)
    [(method, path, body)] = [w for w in fake.writes if "policies" in w[1]]
    assert (method, path) == ("PUT", f"repos/{NAME}/actions/policies/4")
    assert body["name"] == "mine" and body["conditions"]["workflow_path"]["include"] == PATHS
    other = {f"repos/{NAME}/actions/policies": [{"id": 4}], f"repos/{NAME}/actions/policies/4": _policy("other", ["x.yml"], "push")}
    fake, _, _ = policy_run(monkeypatch, capsys, other)
    [(method, path, body)] = [w for w in fake.writes if "policies" in w[1]]
    assert method == "POST" and body["name"] == "allow pull_request_target"


def test_a_private_repository_or_no_event_workflow_sends_nothing(monkeypatch, capsys) -> None:
    fake, said, _ = policy_run(monkeypatch, capsys, {}, private=True)
    assert not [w for w in fake.writes if "policies" in w[1]] and "a private repository needs no policy" in said
    fake, said, _ = policy_run(monkeypatch, capsys, _workflows({".github/workflows/d.yml": "on: push\n"}))
    assert not [w for w in fake.writes if "policies" in w[1]] and "no workflow of the default branch runs on pull_request_target" in said


def test_the_dry_run_prints_the_policy_and_sends_nothing(monkeypatch, capsys) -> None:
    fake, said, _ = policy_run(monkeypatch, capsys, {}, "--dry-run")
    assert "actions policy: would create" in said and not [w for w in fake.writes if "policies" in w[1]]


def test_every_policy_call_sends_the_api_version_header(monkeypatch, capsys) -> None:
    extra = {f"repos/{NAME}/actions/policies": {"policies": [{"id": 4}]},
             f"repos/{NAME}/actions/policies/4": {**_policy("mine", PATHS[:1]), "enforcement": "disabled"}}
    fake, _, _ = policy_run(monkeypatch, capsys, extra)
    calls = [(p, a) for p, a in fake.calls if "actions/policies" in p]
    assert len(calls) == 3 and [a[a.index("--method") + 1] for p, a in calls if "--method" in a] == ["PUT"]
    assert all("-H" in a and "X-GitHub-Api-Version: 2026-03-10" in a for _, a in calls)


def test_an_unknown_reply_shape_of_the_policy_list_stops_with_failed(monkeypatch, capsys) -> None:
    for reply in ({}, {"message": "odd"}, {"policies": None}, "text", [{"message": "odd"}], ["x"]):
        fake, _said, code = policy_run(monkeypatch, capsys, {f"repos/{NAME}/actions/policies": reply})
        assert code != 0 and not [w for w in fake.writes if "policies" in w[1]]


def test_an_update_keeps_the_exclude_and_a_disabled_policy_is_enabled(monkeypatch, capsys) -> None:
    current = _policy("mine", PATHS)
    current["enforcement"] = "disabled"
    current["conditions"]["workflow_path"]["exclude"] = ["z.yml"]
    extra = {f"repos/{NAME}/actions/policies": {"policies": [{"id": 4}]}, f"repos/{NAME}/actions/policies/4": current}
    fake, said, _ = policy_run(monkeypatch, capsys, extra, "--dry-run")
    assert "actions policy: would update" in said and not [w for w in fake.writes if "policies" in w[1]]
    fake, _, _ = policy_run(monkeypatch, capsys, extra)
    [(_, _, body)] = [w for w in fake.writes if "policies" in w[1]]
    assert body["enforcement"] == "active" and body["conditions"]["workflow_path"] == {"include": PATHS, "exclude": ["z.yml"]}


def test_a_yaml_file_counts_and_a_directory_does_not(monkeypatch, capsys) -> None:
    replies = _workflows({".github/workflows/e.yaml": PRT})
    replies[f"repos/{NAME}/contents/.github/workflows"].append({"path": ".github/workflows/sub", "type": "dir"})
    fake, _, _ = policy_run(monkeypatch, capsys, replies)
    [(_, _, body)] = [w for w in fake.writes if "policies" in w[1]]
    assert body["conditions"]["workflow_path"]["include"] == [".github/workflows/e.yaml"]
