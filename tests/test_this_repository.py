"""This repository's own set-up, which a product does not copy (.workflow/loop-files.txt leaves this file out): its guards
(.github/CODEOWNERS), its gates workflow and its scripts, and the rows of its README.md and the tasks of its mise.toml
that a product writes in its own words (OWL-45)."""

import glob
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.test_attribution import CHECK, commit, env_for_git
from tests.test_verdict import verdict

REPO = Path(__file__).resolve().parents[1]
OWNER = "@maurolopes"

_spec = importlib.util.spec_from_file_location("leak_guard", REPO / ".github" / "leak_guard.py")
assert _spec and _spec.loader
leak_guard = importlib.util.module_from_spec(_spec)
sys.modules["leak_guard"] = leak_guard
_spec.loader.exec_module(leak_guard)


def owners_lines(name: str = "CODEOWNERS") -> list[list[str]]:
    text = (REPO / ".github" / name).read_text()
    return [line.split() for line in text.splitlines() if line.strip() and not line.startswith("#")]


# CODEOWNERS before OWL-124 (the owner's call, 2026-12-06): each pattern with the owner, and each pattern alone
OLD_OWNED = ("/.github/", "/.githooks/", "/.workflow/", "/.claude/", "/.agents/", "/.agents/skills/*/SKILL.md", "/.pi/", "/agents/",
             "/mise.toml", "/bin/", "/pyproject.toml", "/uv.lock", "/.python-version", "/.gitleaks.toml", "/tests/conftest.py")
# OWL-242: "/.workflow/agent_user.py" is no longer alone (it is guarded with the rest of .workflow/), and "/orchestrator/deploy/" is guarded
OLD_ALONE = ("/.agents/skills/", "/agents/README.md", "/agents/implementer.md", "/agents/implementer-cases.md", "/agents/planner.md")
# the owner's files of the call: the workflows and the guard's own files
OWNERS_FILES = ("/.github/workflows/", "/.github/CODEOWNERS", "/.github/guarded", "/.github/verdict.py", "/agents/reviewer.md",
                "/agents/verdict.schema.json")


@pytest.mark.parametrize(("name", "word"), [("CODEOWNERS", OWNER), ("guarded", "guarded")])
def test_every_line_of_both_lists_names_a_path_of_this_repository(name: str, word: str) -> None:
    """A line is a path with the owner (CODEOWNERS) or the word `guarded` (the list), or a path alone (a file that merges
    on the verdict inside a folder of the list). A path that names nothing here guards nothing: a product's path (its code,
    its deploy files) has no place in it."""
    lines = owners_lines(name)
    assert lines and all(len(l) == 1 or (len(l) == 2 and l[1] == word) for l in lines), lines
    for path in (l[0] for l in lines):
        assert path.startswith("/"), path
        assert glob.glob(str(REPO / path.strip("/")), include_hidden=True), f"{path} names no file of this repository"


def test_codeowners_holds_only_the_owners_files_and_the_list_the_rest() -> None:
    """OWL-124: CODEOWNERS names only the workflows and the guard's own files, among them the list .github/guarded. Each
    pattern that CODEOWNERS held before is in one of the two lists, as it was: with its owner or its word, or alone."""
    owned = [l[0] for l in owners_lines() if len(l) == 2]
    assert owned == list(OWNERS_FILES) and not [l for l in owners_lines() if len(l) == 1]
    guarded = {l[0] for l in owners_lines("guarded") if len(l) == 2}
    alone = [l[0] for l in owners_lines("guarded") if len(l) == 1]
    for path in OLD_OWNED:
        assert path in guarded or path in owned, path
    assert alone == list(OLD_ALONE)
    assert "/AGENTS.md" not in owned and "/AGENTS.md" not in guarded, "verdict.py holds its section Autonomous runs"
    rules, guards = verdict.read_owners((REPO / ".github" / "CODEOWNERS").read_text()), verdict.read_list(REPO / ".github" / "CODEOWNERS")
    assert guards is not None
    assert verdict.owned(rules, [".github/guarded", ".github/CODEOWNERS"]) == [".github/guarded", ".github/CODEOWNERS"]
    # each old owner's path is the owner's or guarded now, and each old path alone is neither
    samples = [".github/linear.py", ".github/workflows/gates.yml", ".githooks/pre-push", ".workflow/start.py", ".claude/settings.json",
               ".agents/guards/kill_by_pid.py", ".agents/skills/queue/SKILL.md", ".pi/x", "agents/reviewer.md", "agents/new.md",
               "mise.toml", "bin/owlcode", "pyproject.toml", "uv.lock", ".python-version", ".gitleaks.toml", "tests/conftest.py",
               ".workflow/agent_user.py", "orchestrator/deploy/install.py"]
    changes = [{"filename": name} for name in samples]
    assert sorted(verdict.owned_changes(rules, changes, "", listed=True) + verdict.guarded_changes(rules, guards, changes, "")) == sorted(samples)
    free = [{"filename": name} for name in (".agents/skills/queue/queue.py", "agents/README.md",
                                            "agents/implementer.md", "agents/implementer-cases.md",
                                            "agents/planner.md")]
    assert verdict.owned_changes(rules, free, "", listed=True) == [] and verdict.guarded_changes(rules, guards, free, "") == []


def test_the_gates_run_every_gate_on_githubs_runner_with_the_whole_history() -> None:
    """The job `python` is the required check (AGENTS.md "Rules"): it runs `mise run gates` (gitleaks reads every commit,
    so the checkout has the whole history) on a pull request and on main. The job never skips as a whole (OWL-30: GitHub counts
    a skipped required check as passed, so a skipped job would stand for a gate that did not run): on a docs-only change the job
    `changes` finds, its steps are skipped and the job passes, and a failed `changes` fails the job in its first step."""
    flow = yaml.safe_load((REPO / ".github" / "workflows" / "gates.yml").read_text())
    on = flow[True]  # YAML 1.1 reads the key `on` as true
    assert set(on) == {"pull_request", "push", "workflow_dispatch"} and on["push"] == {"branches": ["main"]}
    assert set(on["pull_request"]["types"]) == {"opened", "synchronize", "reopened", "labeled"}, "`labeled`: the watchdog's `recheck` (OWL-164)"
    assert flow["permissions"] == {"contents": "read"} and set(flow["jobs"]) == {"changes", "python"}
    plan = flow["jobs"]["changes"]
    assert [s["run"] for s in plan["steps"] if "run" in s] == ["sh .github/gates-plan.sh", "sh .github/gates-attribution.sh"]
    job = flow["jobs"]["python"]
    assert job["needs"] == "changes" and job["if"] == "${{ !cancelled() }}", "it runs also when `changes` failed, never skips"
    assert job["runs-on"] == "ubuntu-latest" and job["timeout-minutes"] <= 20
    assert job["permissions"] == {"contents": "read", "actions": "read"}, "the mirror step reads the runs of the workflow"
    refuse, mirror, *work = job["steps"]
    assert refuse["if"] == "needs.changes.result != 'success'" and refuse["run"].endswith("exit 1"), "a failed `changes` fails the gate"
    assert mirror["if"] == "needs.changes.outputs.needed == 'mirror'" and "uses" not in mirror, "a label run: no checkout, no mise"
    assert mirror["env"] == {"GH_TOKEN": "${{ github.token }}", "DEFAULT_BRANCH": "${{ github.event.repository.default_branch }}",
                             "HEAD": "${{ github.event.pull_request.head.sha }}"}
    assert 'contents/.github/gates_mirror.py?ref=$DEFAULT_BRANCH' in mirror["run"], "main's copy of the script, never the branch's"
    assert mirror["run"].rstrip().endswith('python3 "$RUNNER_TEMP/gates_mirror.py" python "$HEAD" gates.yml')
    assert plan["outputs"]["needed"].startswith("${{ (github.event.action == 'labeled' && github.event.label.name != 'recheck') && 'mirror' ||")
    mirror_spec = importlib.util.spec_from_file_location("gates_mirror", REPO / ".github" / "gates_mirror.py")
    assert mirror_spec and mirror_spec.loader
    gates_mirror = importlib.util.module_from_spec(mirror_spec)
    mirror_spec.loader.exec_module(gates_mirror)
    prefix = flow["run-name"].split("format('", 1)[1].split("{0}", 1)[0]
    assert prefix == gates_mirror.LABEL_RUN, "the run-name's prefix is the script's LABEL_RUN"
    assert all(s["if"] == "needs.changes.outputs.needed == 'python'" for s in work), "a docs-only change skips the steps, not the job"
    checkout = work[0]
    assert checkout["uses"].startswith("actions/checkout@") and checkout["with"]["fetch-depth"] == 0
    assert checkout["with"]["persist-credentials"] is False
    assert [s["run"] for s in work if "run" in s] == ["uv sync --frozen", "mise run gates"]
    gates = (REPO / "mise.toml").read_text().split('[tasks.gates]', 1)[1].split("\n[", 1)[0]
    assert "gitleaks git" in gates and "uv run pytest" in gates


def test_a_docs_only_change_needs_no_gate_and_any_other_change_needs_python(tmp_path: Path) -> None:
    import subprocess

    def plan(names: str) -> str:
        return subprocess.run(["sh", str(REPO / ".github" / "gates-needed.sh")], input=names, capture_output=True, text=True,
                              check=True).stdout.strip()

    assert plan("README.md\nagents/README.md\n") == "none"
    assert plan("README.md\ntests/test_ci.py\n") == "python"
    assert plan("orchestrator/README.md\n") == "python", "a doc in a folder of code is code"


def test_the_readme_gives_the_owners_admin_row_through_the_launcher() -> None:
    text = (REPO / "README.md").read_text()
    assert "`owlcode admin`" in text
    assert "sudo /usr/bin/python3 -I .workflow/agent_user.py" not in text


# -- .github/gates-attribution.sh: this repository's own script (a product has its own, with another interface) ----------

GATES = REPO / ".github" / "gates-attribution.sh"


@pytest.fixture
def gates_repo(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """A clone with the pattern file and the gates' script at their places, and no hooks: the commits come in as with
    `--no-verify`."""
    where, env = tmp_path / "repo", env_for_git(tmp_path)
    subprocess.run(["git", "init", "-q", "-b", "work", str(where)], env=env, check=True)
    (where / ".github").mkdir()
    for path in (CHECK, GATES):
        (where / ".github" / path.name).write_bytes(path.read_bytes())
    subprocess.run(["git", "-C", str(where), "config", "core.hooksPath", "/dev/null"], env=env, check=True)
    subprocess.run(["git", "-C", str(where), "config", "commit.gpgsign", "false"], env=env, check=True)
    return where, env


def gates_run(where: Path, env: dict[str, str], base: str | None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["sh", ".github/gates-attribution.sh"], cwd=where, env={**env, **({"BASE": base} if base else {})},
                          capture_output=True, text=True, check=False)


def head(where: Path, env: dict[str, str]) -> str:
    return subprocess.run(["git", "-C", str(where), "rev-parse", "HEAD"], env=env, capture_output=True, text=True, check=True).stdout.strip()


def test_the_gates_refuse_a_pull_request_commit_with_an_attribution_line(gates_repo: tuple[Path, dict[str, str]]) -> None:
    """The job `changes` runs the branch's `gates-attribution.sh` with BASE: a commit that the hook did not see (made with
    `--no-verify`) fails there, and a commit of main before BASE does not count."""
    where, env = gates_repo
    assert commit(gates_repo, "ABC-0: old\n\nClaude-Session: https://claude.ai/code/session_01old\n").returncode == 0
    base = head(where, env)
    assert gates_run(where, env, None).returncode == 0, "no BASE: a push to main checks nothing"
    assert commit(gates_repo, "ABC-1: clean\n\nNo such line.\n").returncode == 0
    assert gates_run(where, env, base).returncode == 0, "the commit before BASE is not the pull request's"
    assert commit(gates_repo, "ABC-2: a change\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n").returncode == 0
    refused = gates_run(where, env, base)
    assert refused.returncode == 1, refused.stdout + refused.stderr
    assert "line 3: Co-Authored-By: Claude <noreply@anthropic.com>" in refused.stdout and "commit " in refused.stdout
    assert "ABC-0" not in refused.stdout and 'AGENTS.md "Rules"' in refused.stdout


def test_the_gates_check_fails_on_an_unknown_base_and_skips_merge_commits(gates_repo: tuple[Path, dict[str, str]]) -> None:
    where, env = gates_repo
    assert commit(gates_repo, "ABC-0: first\n").returncode == 0
    base = head(where, env)
    unknown = gates_run(where, env, "0" * 40)
    assert unknown.returncode == 2, unknown.stdout + unknown.stderr
    subprocess.run(["git", "-C", str(where), "switch", "-q", "-c", "side"], env=env, check=True)
    assert commit(gates_repo, "ABC-1: side\n").returncode == 0
    subprocess.run(["git", "-C", str(where), "switch", "-q", "work"], env=env, check=True)
    (where / "other.txt").write_text("x")
    subprocess.run(["git", "-C", str(where), "add", "-A"], env=env, check=True)
    subprocess.run(["git", "-C", str(where), "commit", "-q", "-m", "ABC-2: work"], env=env, check=True)
    merged = subprocess.run(["git", "-C", str(where), "merge", "--no-ff", "-m", "Merge side\n\nClaude-Session: https://claude.ai/code/session_01abc", "side"],
                            env=env, capture_output=True, text=True, check=False)
    assert merged.returncode == 0, merged.stdout + merged.stderr
    passed = gates_run(where, env, base)
    assert passed.returncode == 0, "git writes a merge commit's message: the check leaves it out\n" + passed.stdout + passed.stderr


# -- this repository's README.md row and mise.toml task of owlcode profile (a product writes its own) -----------------


def test_the_readme_row_of_the_pi_profiles_switches_with_the_profile_command_not_a_hand_edit() -> None:
    row = next(line for line in (REPO / "README.md").read_text().splitlines() if line.startswith("| Ollama Cloud and other pi profiles |"))
    for name in ("pi-ollama", "pi-chatgpt", "pi-lithosai"):
        assert f"`owlcode profile {name}`" in row
    assert "set `inference_profile" not in row and "Set `inference_profile" not in row, "no hand edit of the config's line"
    assert "owlcode restart" not in row, "the command restarts the service itself"
    assert "the command does not change it: `owlcode set session_host=paseo`" in row, "the host stays the owner's"


# -- the Mac's tools stay out of a product's copy (OWL-46) ---------------------------------------------------------------

MAC_TOOLS = ("orchestrator/", ".workflow/agent_user.py", ".workflow/approved_run.py", ".workflow/model-catalog.json",
             "tests/test_orchestrator.py", "tests/test_orchestrator_service.py", "tests/test_orchestrator_teams.py",
             "tests/test_agent_user.py", "tests/test_approved_run.py")


def test_the_copied_tests_pass_collection_in_a_folder_with_only_the_listed_files(tmp_path: Path) -> None:
    """A product copies the files of `.workflow/loop-files.txt` and nothing else of the Mac's tools: no listed file is one
    of them, and the copied tests collect in a folder that holds only the listed files (with the test set-up that a
    product writes itself: `tests/__init__.py`, `tests/conftest.py`, `pyproject.toml`, `uv.lock`)."""
    files, stale = leak_guard.listed(REPO / ".workflow" / "loop-files.txt", REPO)
    assert not stale, stale
    for path in MAC_TOOLS:
        assert not any(f == path or f.startswith(path) for f in files if path.endswith("/") or f == path), f"{path} is copied"
    own = ["tests/__init__.py", "tests/conftest.py", "pyproject.toml", "uv.lock", ".python-version"]
    for name in [*files, *own]:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / name, target)
    ran = subprocess.run([sys.executable, "-I", "-m", "pytest", "--collect-only", "-q", "-n", "0", "-p", "no:cacheprovider", "tests"],
                         check=False, cwd=tmp_path, capture_output=True, text=True, timeout=300, env={**os.environ, "PYTHONPATH": str(tmp_path)})
    assert ran.returncode == 0, ran.stdout[-3000:] + ran.stderr[-2000:]


def test_the_waiting_line_names_a_command_that_this_repositorys_bin_defines() -> None:
    """The line's text is a product's too (tests/test_orchestrator_service.py); only this repository holds the command."""
    assert '"unlock":' in (REPO / "bin" / "owlcode").read_text()


def test_the_docs_name_owlcode_not_the_old_tasks() -> None:
    """OWL-54: no `mise run orchestrator:...`, `mise run models` or `models:check` is left in a tracked doc, script or test."""
    old = re.compile(r"mise run (orchestrator:|models\b)|\borchestrator:(install|check|restart|set|profile|pause|resume|unlock)\b|models:check")
    tracked = subprocess.run(["git", "ls-files"], cwd=REPO, check=True, capture_output=True, text=True).stdout.split()
    here = "tests/test_this_repository.py"
    for name in tracked:
        if name != here and (REPO / name).is_file() and name.endswith((".md", ".py", ".toml", ".txt", ".sh")):
            assert not old.search((REPO / name).read_text()), name


def test_the_scripts_the_owner_runs_as_root_are_guarded_at_the_merge_and_not_the_owners_files():
    """The owner's call 2026-12-20 (OWL-242; it replaces the call of 2026-11-23): `orchestrator/deploy/` and
    `.workflow/agent_user.py` merge on the reviewer's approve only when its guard check passes, as the launcher
    `.workflow/approved_run.py` and every other file of `.workflow/` do. The owner did not read the diff that the launcher
    printed, so the merge is the check. They are no code owner's files (CODEOWNERS): the owner's label is not needed."""
    rules, guards = verdict.read_owners((REPO / ".github" / "CODEOWNERS").read_text()), verdict.read_list(REPO / ".github" / "guarded")
    run_time = ["orchestrator/deploy/install.py", "orchestrator/deploy/service.py", ".workflow/agent_user.py"]
    assert verdict.owned_changes(rules, [{"filename": n} for n in run_time]) == [], "the owner's label is not the guard"
    assert verdict.guarded_changes(rules, guards, [{"filename": n} for n in run_time]) == run_time
    kept = [".workflow/approved_run.py", ".workflow/start.py", ".workflow/new.py", ".workflow/github_setup.py"]
    assert verdict.guarded_changes(rules, guards, [{"filename": n} for n in kept]) == kept
    rest = ["orchestrator/orchestrator.py", "orchestrator/README.md", "orchestrator/orchestrator.example.toml"]
    assert verdict.guarded_changes(rules, guards, [{"filename": n} for n in rest]) == [], "the rest of orchestrator/ merges on the verdict"


def test_this_repositorys_agents_md_holds_both_blocks_as_their_files_have_them() -> None:
    """OWL-97: the blocks that a product's AGENTS.md copies (`loop_sync.py` BLOCKS) are this repository's rules too, so the
    loop ships the text that it runs on. A change to a block's file updates AGENTS.md here in the same commit."""
    spec = importlib.util.spec_from_file_location("loop_sync", REPO / ".workflow" / "loop_sync.py")
    assert spec and spec.loader
    loop_sync = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loop_sync)
    text = (REPO / "AGENTS.md").read_text()
    blocks = [(source, name, (REPO / source).read_text()) for source, name in loop_sync.BLOCKS]
    assert loop_sync.write_blocks(text, blocks) == text
    names = leak_guard.listed(REPO / ".workflow" / "loop-files.txt", REPO)[0]
    assert all(source in names for source, _, _ in blocks), "each block's file is a loop file"


def test_the_header_of_gates_yml_names_the_steps_of_the_task_gates() -> None:
    """OWL-215: the comment lists the steps of `mise run gates`: it names each tool of the task `gates` in mise.toml."""
    import tomllib

    task = tomllib.loads((REPO / "mise.toml").read_text())["tasks"]["gates"]["run"]
    lines = (REPO / ".github" / "workflows" / "gates.yml").read_text().splitlines()
    header = "\n".join(line for line in lines[: next(i for i, line in enumerate(lines) if not line.startswith("#"))])
    names = {
        "uv run ruff": "Ruff",
        "uv run mypy": "mypy",
        "uv run pytest": "pytest",
        "uv run python .workflow/product_check.py": "product check",
        "gitleaks": "gitleaks",
    }
    for command in task:
        (name,) = [name for start, name in names.items() if command.startswith(start)]
        assert name in header, f"the header of gates.yml does not name the step `{command}`"
    for start, name in names.items():
        assert (name in header) == any(command.startswith(start) for command in task), (
            f"the header of gates.yml and the task gates disagree on `{name}`"
        )
