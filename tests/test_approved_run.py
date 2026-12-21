"""The owner's launcher for the scripts the owner runs (.workflow/approved_run.py): it runs only on a checkout that is
`origin/main` (OWL-242), shows one line for each pull request that changed a guarded file since the owner's last yes (the
full diff on `--diff` or `d`), runs only after a yes, runs with no question when nothing changed, records the yes in a
file that only root can write, and never runs bytes other than the ones it showed. Each test works in a git repository of
its own, with a bare `origin` beside it; the run is a fake `execv`, and the record is the real WRITE_STATE step with no
sudo."""

import ast
import importlib.util
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("approved_run", REPO / ".workflow" / "approved_run.py")
assert SPEC and SPEC.loader
launcher = importlib.util.module_from_spec(SPEC)
sys.modules["approved_run"] = launcher
SPEC.loader.exec_module(launcher)

INSTALL, SERVICE, AGENT = "orchestrator/deploy/install.py", "orchestrator/deploy/service.py", ".workflow/agent_user.py"
TODAY = "2026-11-23"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def commit(repo: Path, message: str, push: bool = True, **files: str) -> str:
    """A commit on the checked-out branch, pushed to `origin` unless `push` is False (a checkout that is ahead of main)."""
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
        git(repo, "add", path)
    git(repo, "commit", "-q", "-m", message)
    if push:
        git(repo, "push", "-q", "-u", "origin", "HEAD:main")
    return git(repo, "rev-parse", "HEAD")


def merge_pull_request(repo: Path, number: int, title: str, **files: str) -> str:
    """What GitHub's merge commit looks like: `Merge pull request #N from acme/BRANCH`, the title in the body, on main's own
    line; the branch's commit is the second parent."""
    branch = f"abc-{number}-change"
    git(repo, "switch", "-q", "-c", branch)
    commit(repo, f"{branch}: the work", push=False, **files)
    git(repo, "switch", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", f"Merge pull request #{number} from acme/{branch}", "-m", title, branch)
    git(repo, "push", "-q", "origin", "HEAD:main")
    return git(repo, "rev-parse", "HEAD")


class Run:
    """One launcher run with fakes: what it printed, what it asked, and what it ran."""

    def __init__(self, repo: Path, state: Path, answer: str = "y", on_ask=None) -> None:
        self.repo, self.state, self.answer, self.on_ask = repo, state, answer, on_ask
        self.lines: list[str] = []
        self.asked: list[str] = []
        self.ran: list[list[str]] = []

    def ask(self, prompt: str) -> str:
        self.asked.append(prompt)
        if self.on_ask:
            self.on_ask()
        return self.answer

    def __call__(self, *argv: str) -> int:
        return launcher.main(list(argv), repo=self.repo, state_path=self.state, uid=os.getuid(), ask=self.ask,
                             out=self.lines.append, record=self.record,
                             execv=lambda python, args: self.ran.append([python, *args]), today=TODAY)

    def record(self, path: Path, state: dict) -> None:
        launcher.record_state(path, state, python=sys.executable, sudo=[])

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    bare = tmp_path / "origin.git"
    bare.mkdir()
    git(bare, "init", "-q", "--bare", "-b", "main")
    root = tmp_path / "checkout"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "remote", "add", "origin", str(bare))
    commit(root, "the first version", **{INSTALL: "print('install v1')\n", SERVICE: "print('service v1')\n",
                                         AGENT: "print('agent v1')\n"})
    return root


@pytest.fixture
def state(tmp_path: Path) -> Path:
    folder = tmp_path / "db"
    folder.mkdir(mode=0o755)
    return folder / "approved-runs.json"


def test_the_first_run_lists_each_file_with_its_line_count_asks_once_and_a_yes_records_head_and_runs(repo, state):
    run = Run(repo, state)
    assert run(INSTALL, "--", "check") == 0
    head = git(repo, "rev-parse", "HEAD")
    for path in (INSTALL, SERVICE, AGENT):
        assert f"{path}: no yes recorded yet: 1 lines at HEAD ({head[:7]})" in run.lines
    assert "install v1" not in run.text and "service v1" not in run.text, "the whole files are for `d` and `--diff`"
    assert run.asked == ["Run this version as root? [y/N] "], "install runs root's steps: one question for its three files"
    assert json.loads(state.read_text()) == {p: {"commit": head, "date": TODAY} for p in (INSTALL, SERVICE, AGENT)}
    assert oct(state.stat().st_mode & 0o777) == "0o644"
    assert run.ran == [["/usr/local/bin/python3", "/usr/local/bin/python3", "-I", str(repo / INSTALL), "check"]]


def test_a_no_runs_nothing_and_records_nothing(repo, state):
    for answer in ("n", "", "no", "maybe"):
        run = Run(repo, state, answer=answer)
        assert run(INSTALL, "--") == 1
        assert run.ran == [] and not state.exists(), answer
        assert run.lines[-1] == "No: nothing ran, and your last yes stays as it was."


def test_with_no_change_since_the_last_yes_it_runs_with_no_question(repo, state):
    assert Run(repo, state)(INSTALL, "--") == 0
    commit(repo, "a change elsewhere", **{"app/x.py": "x = 1\n"})  # HEAD moves, the guarded files do not
    run = Run(repo, state, on_ask=lambda: pytest.fail("asked with no change"))
    assert run(INSTALL, "--", "restart") == 0
    assert run.lines == [] and run.ran[0][-1] == "restart"


def test_a_change_shows_one_line_for_each_pull_request_and_a_yes_records_the_new_head(repo, state):
    Run(repo, state)(INSTALL, "--")
    first = git(repo, "rev-parse", "HEAD")
    state.write_text(json.dumps({**json.loads(state.read_text()), INSTALL: {"commit": first, "date": "2026-11-20"}}))
    merge_pull_request(repo, 210, "ABC-1210: halt new sessions when run setup fails", **{INSTALL: "print('install v2')\n"})
    merge_pull_request(repo, 211, "ABC-1211: one more step", **{INSTALL: "print('install v2')\nprint('v3')\n",
                                                               SERVICE: "print('service v1')\nprint('s2')\n"})
    merge_pull_request(repo, 212, "ABC-1212: no covered file", **{"app/x.py": "x = 1\n"})
    head = git(repo, "rev-parse", "HEAD")
    run = Run(repo, state)
    assert run(INSTALL, "--") == 0
    assert run.lines == [
        f"HEAD ({head[:7]}) is origin/main. Merged into main since your last yes, one line for each pull request:",
        "#210 ABC-1210: halt new sessions when run setup fails (install.py +1 -1)",
        "#211 ABC-1211: one more step (install.py +1 -0, service.py +1 -0)",
        "Type d at the question for the full diff.",
    ], "one line for each pull request that changed a covered file, the oldest first; none for the pull request of app/x.py"
    assert json.loads(state.read_text())[INSTALL] == {"commit": head, "date": TODAY}
    commit(repo, "ABC-1213: one line", **{AGENT: "print('agent v2')\n"})
    run = Run(repo, state, answer="n")
    assert run(INSTALL, "--") == 1
    assert [line for line in run.lines if "agent_user.py" in line][-1].endswith("(agent_user.py +1 -1)")
    assert not any(line.startswith("#") for line in run.lines), "a commit that no pull request made has no number"


def test_a_pull_request_that_changed_two_files_is_one_line_and_each_file_counts_from_its_own_last_yes(repo, state):
    Run(repo, state)(INSTALL, "--")
    old = git(repo, "rev-parse", "HEAD")
    merge_pull_request(repo, 300, "ABC-300: both files", **{INSTALL: "print('install v2')\n", AGENT: "print('agent v2')\n"})
    mid = git(repo, "rev-parse", "HEAD")
    state.write_text(json.dumps({INSTALL: {"commit": old, "date": "2026-11-01"}, SERVICE: {"commit": old, "date": "2026-11-01"},
                                 AGENT: {"commit": mid, "date": "2026-11-02"}}))  # agent_user.py's yes is newer than #300
    merge_pull_request(repo, 301, "ABC-301: agent only", **{AGENT: "print('agent v3')\n"})
    run = Run(repo, state, answer="n")
    run(INSTALL, "--")
    lines = [line for line in run.lines if line.startswith("#")]
    assert lines == ["#300 ABC-300: both files (install.py +1 -1)", "#301 ABC-301: agent only (agent_user.py +1 -1)"], \
        "#300 shows no count for agent_user.py: the owner said yes to that file after it"


def test_a_file_that_changed_with_no_commit_on_mains_own_line_says_so_and_points_to_the_diff(repo, state):
    """The last yes names a commit of a side branch that main never merged: the file differs, but no commit of main's own
    line since that commit changed it. The owner still gets a line, never a silent question."""
    root = git(repo, "rev-parse", "HEAD")
    git(repo, "switch", "-q", "-c", "side")
    side = commit(repo, "a side branch that main never merged", push=False, **{AGENT: "print('agent side')\n"})
    git(repo, "switch", "-q", "main")
    commit(repo, "a change elsewhere", **{"app/x.py": "x = 1\n"})
    state.write_text(json.dumps({AGENT: {"commit": side, "date": "2026-11-01"}}))
    assert root != side
    run = Run(repo, state, answer="n")
    assert run(AGENT, "--") == 1
    assert (f"{AGENT}: changed since your last yes ({side[:7]}, 2026-11-01) with no commit of main's own line: "
            "`d` shows the diff") in run.lines


def test_a_pull_request_title_is_cut_and_shows_each_control_character_as_an_escape(repo, state):
    Run(repo, state)(AGENT, "--")
    merge_pull_request(repo, 400, "ABC-400: hide\x1b[2K a line " + "x" * 120, **{AGENT: "print('agent v2')\n"})
    run = Run(repo, state, answer="n")
    run(AGENT, "--")
    line = next(line for line in run.lines if line.startswith("#400"))
    assert "\x1b" not in line and "\\x1b[2K" in line and "..." in line and line.endswith("(agent_user.py +1 -1)")
    assert len(line) < 130


def test_the_full_diff_comes_with_the_option_diff_or_with_d_at_the_question(repo, state):
    Run(repo, state)(INSTALL, "--")
    first = git(repo, "rev-parse", "HEAD")
    merge_pull_request(repo, 210, "ABC-1210: halt new sessions", **{INSTALL: "print('install v2')\n"})
    merge_pull_request(repo, 211, "ABC-1211: one more step", **{INSTALL: "print('install v3')\n"})
    head = git(repo, "rev-parse", "HEAD")
    run = Run(repo, state, answer="n")
    assert run("--diff", INSTALL, "--") == 1
    text = run.text
    assert text.startswith(f"{INSTALL}: 2 commits since your last yes ({first[:7]}, {TODAY})\n"), "as before: git's own count"
    assert "abc-210-change: the work" in text and "abc-211-change: the work" in text
    assert "-print('install v1')\n+print('install v3')" in text
    assert "Type d" not in text and not any(line.startswith("#") for line in run.lines), "the diff takes the summary's place"
    answers = iter(["d", "d", "y"])
    run = Run(repo, state)
    run.ask = lambda prompt: (run.asked.append(prompt), next(answers))[1]  # type: ignore[method-assign]
    assert run(INSTALL, "--") == 0
    assert run.asked == ["Run this version as root? [y/N] "] * 3, "after d it asks again, and a second d asks again"
    assert run.text.count("-print('install v1')\n+print('install v3')") == 1, "the diff prints once"
    assert run.lines.index("Type d at the question for the full diff.") < run.text.index(f"{INSTALL}: 2 commits") and run.ran
    assert json.loads(state.read_text())[INSTALL]["commit"] == head


def test_a_file_that_changes_after_its_diff_is_shown_does_not_run(repo, state):
    run = Run(repo, state, on_ask=lambda: (repo / SERVICE).write_text("print('swapped')\n"))
    assert run(INSTALL, "--") == 1
    assert run.ran == [] and run.lines[-1] == f"{SERVICE} changed after its diff was shown: nothing ran. Run the command again"


def test_a_file_that_differs_from_head_is_refused_before_any_diff(repo, state):
    (repo / AGENT).write_text("print('not committed')\n")
    run = Run(repo, state, on_ask=lambda: pytest.fail("asked about code that is not committed"))
    assert run(AGENT, "--", "models") == 1
    head = git(repo, "rev-parse", "HEAD")
    assert run.lines == [f"{AGENT} differs from HEAD ({head[:7]}): commit it or restore it. Only committed code is shown and "
                         "run: nothing ran"]
    assert run.ran == [] and not state.exists()


def test_agent_user_covers_only_itself_and_asks_as_the_caller(repo, state):
    run = Run(repo, state)
    assert run(AGENT, "--", "models") == 0
    assert INSTALL not in run.text and SERVICE not in run.text
    expected = ["Run this version? [y/N] "] if os.geteuid() else ["Run this version as root? [y/N] "]
    assert run.asked == expected
    assert run.ran == [["/usr/bin/python3", "/usr/bin/python3", "-I", str(repo / AGENT), "models"]]
    assert list(json.loads(state.read_text())) == [AGENT]
    # install still shows its own two files, and not agent_user.py, which the yes above covers
    run = Run(repo, state, answer="n")
    run(INSTALL, "--")
    assert INSTALL in run.text and SERVICE in run.text and AGENT not in run.text


def test_a_last_yes_on_a_commit_the_clone_lacks_shows_the_whole_file(repo, state):
    state.write_text(json.dumps({AGENT: {"commit": "a" * 40, "date": "2026-11-01"}}))
    run = Run(repo, state, answer="n")
    assert run(AGENT, "--") == 1
    assert run.lines[0] == (f"{AGENT}: your last yes (aaaaaaa, 2026-11-01) names a commit that this clone lacks: 1 lines at HEAD "
                            f"({git(repo, 'rev-parse', 'HEAD')[:7]})")
    assert "print('agent v1')" not in run.text
    run = Run(repo, state, answer="n")
    assert run("--diff", AGENT, "--") == 1
    assert run.text.startswith(f"{AGENT}: your last yes (aaaaaaa, 2026-11-01) names a commit that this clone lacks") \
        and "print('agent v1')" in run.text


def test_control_and_invisible_characters_print_as_escapes(repo, state):
    Run(repo, state)(AGENT, "--")
    commit(repo, "hide\x1b[2K a line", **{AGENT: "print('agent v1')\nx = 1  # \x1b[1A\x1b[2K\r‮​\n"})
    run = Run(repo, state, answer="n")
    run("--diff", AGENT, "--")
    assert "\x1b" not in run.text and "‮" not in run.text and "\r" not in run.text and "​" not in run.text
    assert "+x = 1  # \\x1b[1A\\x1b[2K\\x0d\\u202e\\u200b" in run.text
    assert launcher.visible("a\tb\nc é ✓".encode()) == "a\tb\nc é ✓", "tab, newline and printable text stay"
    assert launcher.visible(b"\xff") == "\\xff", "bytes that are not UTF-8 show as escapes too"



def test_no_program_from_the_checkouts_git_config_runs(repo, state, tmp_path):
    """R1-1: with `log.showSignature` on, `git log` runs `gpg.program` for a signed commit, as root under sudo, before the
    question. Code that runs as the owner can write .git/config: the launcher's git calls run no such program."""
    Run(repo, state)(AGENT, "--")
    touched = tmp_path / "gpg-ran"
    program = tmp_path / "gpg.sh"
    program.write_text(f"#!/bin/sh\ntouch {touched}\nexit 1\n")
    program.chmod(0o755)
    git(repo, "config", "log.showSignature", "true")
    git(repo, "config", "gpg.program", str(program))
    commit(repo, "a signed change", **{AGENT: "print('agent v2')\n"})
    raw = git(repo, "cat-file", "commit", "HEAD") + "\n"
    head, body = raw.split("\n\n", 1)
    signed = (head + "\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n iQ==\n -----END PGP SIGNATURE-----\n\n" + body)
    new = subprocess.run(["git", "-C", str(repo), "hash-object", "-t", "commit", "-w", "--stdin"], input=signed, text=True,
                         check=True, capture_output=True).stdout.strip()
    git(repo, "update-ref", "HEAD", new)
    git(repo, "push", "-q", "-f", "origin", "HEAD:main")
    git(repo, "log", "--oneline", "-1")  # the control: plain git runs the program
    assert touched.exists(), "the test's set-up runs gpg.program"
    touched.unlink()
    run = Run(repo, state, answer="n")
    assert run("--diff", AGENT, "--") == 1
    assert "1 commit since your last yes" in run.text and "a signed change" in run.text
    assert not touched.exists(), "the launcher ran gpg.program"
    run = Run(repo, state, answer="n")
    assert run(AGENT, "--") == 1
    assert "a signed change" in run.text and not touched.exists(), "the summary reads the log too"


def test_an_attribute_that_marks_a_guarded_file_binary_does_not_hide_its_diff(repo, state):
    """R1-2: `-diff` in a committed .gitattributes (it merges on the verdict) would make git print only `Binary files ...
    differ`: the launcher prints the lines."""
    Run(repo, state)(AGENT, "--")
    commit(repo, "hide the diff", **{".gitattributes": f"{AGENT} -diff\n", AGENT: "print('agent v2')\n"})
    run = Run(repo, state, answer="n")
    run("--diff", AGENT, "--")
    assert "Binary files" not in run.text
    assert "-print('agent v1')\n+print('agent v2')" in run.text
    run = Run(repo, state, answer="n")
    run(AGENT, "--")
    assert "(agent_user.py +1 -1)" in run.text, "the line counts ignore the attribute too"

@pytest.mark.parametrize("damage", ["file mode", "folder mode", "link", "owner", "commit", "shape"])
def test_a_state_file_that_another_user_could_write_or_that_is_damaged_is_refused(repo, state, tmp_path, damage):
    Run(repo, state)(AGENT, "--")
    uid = os.getuid()
    if damage == "file mode":
        state.chmod(0o664)
    elif damage == "folder mode":
        state.parent.chmod(0o775)
    elif damage == "link":
        real = tmp_path / "elsewhere.json"
        shutil.move(state, real)
        state.symlink_to(real)
    elif damage == "owner":
        uid += 1  # the file is the test user's, and the launcher expects another owner (root in a real run)
    elif damage == "commit":
        state.write_text(json.dumps({AGENT: {"commit": "--output=/tmp/x", "date": TODAY}}))
    else:
        state.write_text("[]")
    lines: list[str] = []
    ran: list[list[str]] = []
    code = launcher.main([AGENT, "--"], repo=repo, state_path=state, uid=uid, ask=lambda _: pytest.fail("asked"),
                         out=lines.append, record=lambda *_: pytest.fail("recorded"),
                         execv=lambda python, args: ran.append(args))
    assert code == 1 and ran == [] and len(lines) == 1
    assert ("only root can write" in lines[0] or "without following a link" in lines[0]
            or "is not a record of yes answers" in lines[0]), lines


def test_a_missing_state_folder_or_bad_arguments_run_nothing(repo, tmp_path):
    lines: list[str] = []
    code = launcher.main([AGENT, "--"], repo=repo, state_path=tmp_path / "none" / "x.json", uid=os.getuid(),
                         ask=lambda _: "y", out=lines.append, execv=lambda *_: pytest.fail("ran"))
    assert code == 1 and lines == [f"cannot read the folder {tmp_path / 'none'} of the record of your yes answers: nothing ran"]
    for argv in ([], ["app/cli.py", "--"], [AGENT, "models"]):
        lines = []
        assert launcher.main(argv, repo=repo, out=lines.append, execv=lambda *_: pytest.fail("ran")) == 2
        assert lines[0].startswith("usage: approved_run.py [--diff] FILE [-- ARGS...]"), argv


def test_the_record_step_writes_a_whole_file_that_the_owner_can_read(state):
    launcher.record_state(state, {AGENT: {"commit": "b" * 40, "date": TODAY}}, python=sys.executable, sudo=[])
    assert oct(state.stat().st_mode & 0o777) == "0o644"
    assert launcher.read_state(state, os.getuid()) == {AGENT: {"commit": "b" * 40, "date": TODAY}}
    assert [p.name for p in state.parent.iterdir()] == [state.name], "no temporary file is left"
    with pytest.raises(launcher.Refused, match="could not record your yes"):
        launcher.record_state(state.parent / "missing" / "x.json", {}, python=sys.executable, sudo=[])


def test_a_head_that_is_not_origin_main_is_refused_with_the_fix_and_runs_nothing(repo, state, tmp_path):
    """OWL-242: the merge check read the change that the owner runs only when HEAD is what main merged."""
    Run(repo, state)(AGENT, "--")
    where = shlex.quote(str(repo))

    def refused(*words: str) -> str:
        run = Run(repo, state, on_ask=lambda: pytest.fail("asked on a checkout that is not main"))
        assert run(AGENT, "--", "models") == 1 and run.ran == [], words
        assert len(run.lines) == 1 and run.lines[0].endswith(". Nothing ran")
        return run.lines[0]

    other = tmp_path / "other"  # a second clone pushes to main: the checkout is behind
    git(tmp_path, "clone", "-q", str(tmp_path / "origin.git"), str(other))
    commit(other, "ABC-9: elsewhere", **{AGENT: "print('agent v2')\n"})
    behind = git(repo, "rev-parse", "HEAD")
    main = git(other, "rev-parse", "HEAD")
    assert refused("behind") == f"HEAD ({behind[:7]}) is 1 commit behind origin/main ({main[:7]}): run `git -C {where} pull --ff-only`. Nothing ran"
    commit(other, "ABC-10: more", **{AGENT: "print('agent v3')\n"})
    assert " is 2 commits behind origin/main" in refused("two behind")
    git(repo, "pull", "-q", "--ff-only")
    commit(repo, "a local commit that no pull request merged", push=False, **{"app/x.py": "x = 1\n"})
    ahead = refused("ahead")
    assert ahead.startswith(f"HEAD ({git(repo, 'rev-parse', 'HEAD')[:7]}) has 1 commit that origin/main (") and "lacks, so no pull request merged it" in ahead
    assert ahead.endswith(f"keep them on a branch (`git -C {where} branch NAME`) or merge them through a pull request, then run "
                          f"`git -C {where} switch main && git -C {where} reset --hard origin/main`. Nothing ran")
    assert "pull --ff-only" not in ahead, "it would do nothing for a local commit on main"
    commit(other, "ABC-11: diverges", **{"app/y.py": "y = 1\n"})
    assert "has 1 commit that origin/main" in refused("diverged")
    git(repo, "reset", "-q", "--hard", "origin/main")  # the fetch above moved origin/main
    run = Run(repo, state)
    assert run(AGENT, "--", "models") == 0 and run.ran, "a checkout that is main runs again (it asks: agent_user.py changed)"


def test_a_failed_fetch_refuses_because_the_launcher_cannot_show_that_the_checkout_is_main(repo, state):
    Run(repo, state)(AGENT, "--")
    git(repo, "remote", "set-url", "origin", str(repo / "no-such-origin"))
    run = Run(repo, state, on_ask=lambda: pytest.fail("asked"))
    assert run(AGENT, "--", "models") == 1
    assert run.ran == [] and len(run.lines) == 1
    assert run.lines[0].startswith("git fetch origin failed (fatal: ") and "no-such-origin" in run.lines[0] and "cannot show that this checkout is main, so nothing ran" in run.lines[0]
    git(repo, "remote", "remove", "origin")
    run = Run(repo, state)
    assert run(AGENT, "--", "models") == 1 and run.ran == [] and run.lines[0].startswith("git fetch origin failed (")


def test_a_fetch_that_takes_too_long_refuses(repo, state, monkeypatch):
    real = subprocess.run

    def slow(cmd, **kwargs):
        if "fetch" in cmd:
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
        return real(cmd, **kwargs)

    monkeypatch.setattr(launcher.subprocess, "run", slow)
    run = Run(repo, state)
    assert run(AGENT, "--") == 1 and run.ran == []
    assert run.lines[0].startswith("git fetch origin took over 60 seconds: the launcher cannot show that this checkout is main")


def test_as_root_the_fetch_runs_as_the_owner_of_the_checkout():
    """A program that the checkout's `.git/config` names (an ssh command) must not run as root: the owner's code writes
    that file. As another user, or as root on a root's checkout, nothing changes."""
    assert launcher.fetch_identity(0, 501, 20) == {"user": 501, "group": 20, "extra_groups": []}
    assert launcher.fetch_identity(0, 0, 0) == {}
    assert launcher.fetch_identity(501, 501, 20) == {}


def test_the_fetch_runs_with_a_clean_environment_and_no_prompt(repo, state, monkeypatch):
    seen: dict = {}
    real = subprocess.run

    def spy(cmd, **kwargs):
        if "fetch" in cmd:
            seen.update(kwargs["env"], cmd=cmd, stdin=kwargs["stdin"], session=kwargs.get("start_new_session"))
        return real(cmd, **kwargs)

    monkeypatch.setattr(launcher.subprocess, "run", spy)
    monkeypatch.setenv("GIT_SSH_COMMAND", "touch /tmp/abc-242-never")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/owl-242-agent.sock")
    assert Run(repo, state)(AGENT, "--") == 0
    assert seen["SSH_AUTH_SOCK"] == "/tmp/owl-242-agent.sock", "the owner's key agent still reaches an ssh remote"
    assert "GIT_SSH_COMMAND" not in seen and seen["GIT_TERMINAL_PROMPT"] == "0"
    assert seen["session"] is True, "the fetch has no controlling terminal, so it cannot use the owner's sudo ticket"
    assert seen["stdin"] == subprocess.DEVNULL and seen["cmd"][-2:] == ["origin", "+refs/heads/main:refs/remotes/origin/main"]


def test_a_fetch_that_cannot_start_refuses_and_a_user_with_no_entry_in_the_password_file_still_fetches(repo, state, monkeypatch):
    real = subprocess.run

    def no_git(cmd, **kwargs):
        if "fetch" in cmd:
            raise FileNotFoundError(2, "No such file or directory")
        return real(cmd, **kwargs)

    monkeypatch.setattr(launcher.subprocess, "run", no_git)
    run = Run(repo, state)
    assert run(AGENT, "--") == 1 and run.ran == []
    assert run.lines[0].startswith("cannot run git fetch origin (No such file or directory): the launcher cannot show that this checkout is main")
    monkeypatch.undo()
    monkeypatch.setattr(launcher.pwd, "getpwuid", lambda uid: (_ for _ in ()).throw(KeyError(uid)))
    monkeypatch.setenv("HOME", str(repo.parent))
    assert Run(repo, state)(AGENT, "--") == 0, "the fetch falls back to HOME"


def test_the_summary_of_a_root_commit_and_of_a_merge_with_no_body(repo):
    root = git(repo, "rev-list", "--max-parents=0", "HEAD")
    assert launcher.Git(repo).lines_changed(root, [], [INSTALL, AGENT]) == {INSTALL: (1, 0), AGENT: (1, 0)}
    assert launcher.title_of("Merge pull request #5 from acme/abc-5-x", "") == ("#5", "Merge pull request #5 from acme/abc-5-x")
    assert launcher.title_of("Merge pull request #5 from acme/abc-5-x", "\n  ABC-5: the title  \n") == ("#5", "ABC-5: the title")
    assert launcher.title_of("a plain commit on main", "its body") == ("", "a plain commit on main")


def test_the_guarded_files_and_the_state_are_the_issues():
    assert launcher.GUARDED == tuple(sorted((INSTALL, SERVICE, AGENT)))
    assert REPO not in launcher.STATE.parents, "the record is outside the repository"
    # install.py copies these two into root's installed folder: its run shows them too
    installed = {source for source in ast.literal_eval(
        (REPO / INSTALL).read_text().split("FILES = ", 1)[1].split("\n}\n", 1)[0] + "\n}") if source in launcher.GUARDED}
    assert installed <= set(launcher.SCRIPTS[INSTALL].covers)


def test_the_launcher_parses_as_python_3_9():
    """`/usr/bin/python3` is 3.9 on the Mac and runs the launcher: Ruff and mypy check 3.14 only."""
    ast.parse((REPO / ".workflow" / "approved_run.py").read_text(), feature_version=(3, 9))


def test_a_whole_run_on_the_systems_python(repo, state):
    """The flow end to end on `/usr/bin/python3` (3.9 on the Mac): a first yes, then a run with no question."""
    if not Path("/usr/bin/python3").exists():
        pytest.skip("no /usr/bin/python3 here")
    code = f"""
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("approved_run", {str(REPO / '.workflow' / 'approved_run.py')!r})
m = importlib.util.module_from_spec(spec); sys.modules["approved_run"] = m; spec.loader.exec_module(m)
from pathlib import Path
ran = []
answers = iter(["y"])
for _ in range(2):
    code = m.main([{AGENT!r}, "--", "models"], repo=Path({str(repo)!r}), state_path=Path({str(state)!r}), uid=os.getuid(),
                  ask=lambda p: next(answers), out=lambda s: None, execv=lambda p, a: ran.append(a),
                  record=lambda path, st: m.record_state(path, st, sudo=[]))
    assert code == 0, code
assert len(ran) == 2, ran
print(sys.version_info[:2])
"""
    done = subprocess.run(["/usr/bin/python3", "-I", "-c", code], check=False, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_a_missing_interpreter_or_no_terminal_runs_nothing(repo, state, monkeypatch):
    Run(repo, state)(AGENT, "--")
    lines: list[str] = []

    def no_python(python: str, args: list[str]) -> None:
        raise FileNotFoundError(2, "No such file or directory")

    assert launcher.main([AGENT, "--"], repo=repo, state_path=state, uid=os.getuid(), out=lines.append, execv=no_python) == 1
    assert lines == [f"cannot run /usr/bin/python3 (No such file or directory): {AGENT} needs it"]
    # a change with no terminal to answer at: no question, nothing recorded, nothing run
    commit(repo, "a change", **{AGENT: "print('agent v2')\n"})
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))  # not a terminal
    lines = []
    assert launcher.main([AGENT, "--"], repo=repo, state_path=state, uid=os.getuid(), out=lines.append,
                         record=lambda *_: pytest.fail("recorded"), execv=lambda *_: pytest.fail("ran")) == 1
    assert lines[-1] == ("a guarded file changed since your last yes: run the command at a terminal, read what changed and answer: "
                         "nothing ran")


def test_the_record_is_named_after_the_repository_or_agent_user(tmp_path: Path) -> None:
    """The record's file is /var/db/NAME-approved-runs.json: NAME is AGENT_USER, else the name of the repository that
    `origin` names, read from git's config, also in a worktree. A checkout with neither stops the launcher."""
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    (checkout / ".git" / "config").write_text('[core]\n\tbare = false\n[remote "origin"]\n\turl = git@github.com:acme/widget-app.git\n')
    assert launcher.state_path({}, checkout) == Path("/var/db/widget-app-approved-runs.json")
    assert launcher.state_path({"AGENT_USER": "other"}, checkout) == Path("/var/db/other-approved-runs.json")
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (checkout / ".git" / "worktrees" / "w").mkdir(parents=True)
    (checkout / ".git" / "worktrees" / "w" / "commondir").write_text("../..\n")
    (worktree / ".git").write_text(f"gitdir: {checkout / '.git' / 'worktrees' / 'w'}\n")
    assert launcher.state_path({}, worktree) == Path("/var/db/widget-app-approved-runs.json")
    bare = tmp_path / "none"
    (bare / ".git").mkdir(parents=True)
    (bare / ".git" / "config").write_text("[core]\n\tbare = false\n")
    with pytest.raises(SystemExit, match="no name for the record"):
        launcher.state_path({}, bare)
    for refused in ("a/b", "Proj_C"):
        with pytest.raises(SystemExit, match="cannot name the record"):
            launcher.state_path({"AGENT_USER": refused}, checkout)


def test_the_launcher_names_the_record_as_agent_user_names_its_user(tmp_path: Path) -> None:
    """The launcher copies agent_user.py's name rule and its reading of `origin` (it never imports the file it guards):
    the two copies must agree, or the launcher would name another record."""
    saved = os.environ.get("AGENT_USER")
    os.environ["AGENT_USER"] = "acme-agent"
    try:
        spec = importlib.util.spec_from_file_location("agent_user_copy", REPO / ".workflow" / "agent_user.py")
        assert spec and spec.loader
        agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agent)
    finally:
        if saved is None:
            del os.environ["AGENT_USER"]
        else:
            os.environ["AGENT_USER"] = saved
    assert launcher.NAME_RULE.pattern == agent.NAME_RULE.pattern
    assert launcher.NAME_RULE_TEXT == agent.NAME_RULE_TEXT
    plain = tmp_path / "plain"
    (plain / ".git").mkdir(parents=True)
    (plain / ".git" / "config").write_text('[remote "origin"]\n\turl = https://github.com/acme/widget-app.git/\n')
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (plain / ".git" / "worktrees" / "w").mkdir(parents=True)
    (plain / ".git" / "worktrees" / "w" / "commondir").write_text("../..\n")
    (worktree / ".git").write_text(f"gitdir: {plain / '.git' / 'worktrees' / 'w'}\n")
    none = tmp_path / "none"
    (none / ".git").mkdir(parents=True)
    (none / ".git" / "config").write_text("[core]\n\tbare = false\n")
    for checkout in (plain, worktree, none):
        assert launcher.origin_name(checkout) == agent.origin_name(checkout), checkout
    assert launcher.origin_name(plain) == "widget-app" and launcher.origin_name(none) == ""
