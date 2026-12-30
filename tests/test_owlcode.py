"""bin/owlcode: each command maps to its script and arguments (OWL-54)."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
BIN = REPO / "bin" / "owlcode"
_loader = importlib.machinery.SourceFileLoader("owlcode_bin", str(BIN))
_spec = importlib.util.spec_from_loader("owlcode_bin", _loader)
assert _spec
owlcode = importlib.util.module_from_spec(_spec)
_loader.exec_module(owlcode)

PY = ["/usr/bin/python3", "-I", ".workflow/approved_run.py"]
INSTALL, AGENT = "orchestrator/deploy/install.py", ".workflow/agent_user.py"


def test_each_command_maps_to_its_script_and_arguments(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "orchestrator.toml"
    config.write_text('[service]\nuser = "acme-agent"\n')
    monkeypatch.setattr(owlcode, "CONFIG", config)
    argv = owlcode.argv_for
    assert argv(["install"]) == [*PY, INSTALL, "--"]
    assert argv(["install", "--config", "x.toml"]) == [*PY, INSTALL, "--", "--config", "x.toml"]
    for name in ("check", "restart", "pause", "resume", "unlock", "up"):
        assert argv([name]) == [*PY, INSTALL, "--", name]
    assert argv(["login-start", "on"]) == [*PY, INSTALL, "--", "login-start", "on"]
    assert argv(["set", "max_runs=2", "dry_run=false"]) == [*PY, INSTALL, "--", "set", "max_runs=2", "dry_run=false"]
    assert argv(["profile"]) == [*PY, INSTALL, "--", "profile"]
    assert argv(["profile", "pi-ollama"]) == [*PY, INSTALL, "--", "profile", "pi-ollama"]
    assert argv(["models"]) == [*PY, AGENT, "--", "models"]
    # models-check runs as the agents' user only: it skips the launcher
    assert argv(["models-check"]) == ["/usr/bin/python3", "-I", AGENT, "models-check"]
    # github-setup is a guarded file that runs as the owner: no launcher, no sudo
    assert argv(["github-setup", "acme/product", "--dry-run"]) == ["/usr/bin/python3", "-I", ".workflow/github_setup.py",
                                                                   "acme/product", "--dry-run"]
    assert argv(["admin"]) == ["sudo", "AGENT_USER=acme-agent", *PY, AGENT, "--", "admin"]


def test_admin_takes_the_user_from_the_service_table_only(tmp_path: Path) -> None:
    config = tmp_path / "orchestrator.toml"
    config.write_text('user = "top"\n[github]\nuser = "other"\n[service]\n# a comment\nuser = "acme-agent"  # the agents\' user\n[x]\nuser = "late"\n')
    assert owlcode.service_user(config) == "acme-agent"
    config.write_text('[github]\nuser = "other"\n')
    with pytest.raises(owlcode.Refused, match=r"no \[service\] user"):
        owlcode.service_user(config)
    with pytest.raises(owlcode.Refused, match="cannot read"):
        owlcode.service_user(tmp_path / "missing.toml")
    config.write_text('[service]\nuser = "Bad User"\n')
    with pytest.raises(owlcode.Refused, match="not a user name"):
        owlcode.service_user(config)


def test_every_command_has_a_line_in_the_list_and_the_readme() -> None:
    text = owlcode.help_text()
    readme = (REPO / "README.md").read_text()
    for name in owlcode.COMMANDS:
        assert any(line.startswith(f"owlcode {name}") for line in text.splitlines()), name
    for line in text.splitlines()[2:]:
        assert line in readme, line


def test_no_command_and_help_print_the_list_and_an_unknown_one_exits_2() -> None:
    for args in ([], ["help"]):
        ran = subprocess.run([str(BIN), *args], check=False, capture_output=True, text=True)
        assert ran.returncode == 0 and "owlcode install    " in ran.stdout and "owlcode admin" in ran.stdout, ran.stderr
    ran = subprocess.run([str(BIN), "nope"], check=False, capture_output=True, text=True)
    assert ran.returncode == 2 and "unknown command 'nope'" in ran.stderr and "owlcode install" in ran.stderr


def test_the_file_is_executable_and_runs_on_the_macs_python() -> None:
    assert BIN.stat().st_mode & 0o111
    assert BIN.read_text().startswith("#!/usr/bin/python3 -I\n")


PROJECTS = '''agent_user = "acme-abc"   # the first product's user
paseo_port = 6768
run_cwd = "~/product"
[linear]
team = "ABC"
[github]
repo = "acme/product"
[[product]]
team = "DEF"
repo = "owner/def"
areas = [
  "backend",
]
paseo_port = 6769
[[product]]
team = "XYZ"
repo = "owner/xyz"
agent_user = 'acme-xyz'   # TOML's literal string
[[product]]
team = "QRS"
repo = "owner/qrs"
agent_user = "acme-agent"
[service]
user = "acme-agent"
'''


def test_admin_of_a_project_takes_the_user_the_repository_and_the_port_from_the_team_s_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "orchestrator.toml"
    config.write_text(PROJECTS)
    monkeypatch.setattr(owlcode, "CONFIG", config)
    assert owlcode.products(config) == [
        {"agent_user": "acme-abc", "paseo_port": 6768, "team": "ABC", "repo": "acme/product"},
        {"team": "DEF", "repo": "owner/def", "paseo_port": 6769}, {"team": "XYZ", "repo": "owner/xyz", "agent_user": "acme-xyz"},
        {"team": "QRS", "repo": "owner/qrs", "agent_user": "acme-agent"}]
    tail = ["--orchestrator-user", "acme-agent"]
    assert owlcode.argv_for(["admin", "--project", "abc"]) == [
        "sudo", "AGENT_USER=acme-abc", *PY, AGENT, "--", "admin", "--team", "ABC", "--repo", "acme/product", "--paseo-port", "6768", *tail]
    for team in ("DEF", "QRS"):  # the orchestrator's own user never becomes one project's user: its tokens would reach one repository
        with pytest.raises(owlcode.Refused, match=f"the table of team {team} names no agent_user of its own: set agent_user"):
            owlcode.argv_for(["admin", "--project", team])
    assert owlcode.argv_for(["admin", "--project", "XYZ"]) == [
        "sudo", "AGENT_USER=acme-xyz", *PY, AGENT, "--", "admin", "--team", "XYZ", "--repo", "owner/xyz", *tail]
    assert owlcode.argv_for(["admin"]) == ["sudo", "AGENT_USER=acme-agent", *PY, AGENT, "--", "admin"]
    # OWL-76: with [service] install_dir, the project file names the install folder (a project's user has no plist of its own)
    config.write_text(PROJECTS.replace('[service]\nuser = "acme-agent"\n', '[service]\nuser = "acme-agent"\ninstall_dir = "/usr/local/lib/orch"\n'))
    assert owlcode.argv_for(["admin", "--project", "abc"])[-4:] == ["--orchestrator-user", "acme-agent", "--install-dir", "/usr/local/lib/orch"]


@pytest.mark.parametrize(("args", "text", "fault"), [
    (["admin", "--project"], PROJECTS, "name the team"),
    (["admin", "--project", "QQQ"], PROJECTS, "has no table for the team 'QQQ': its teams are ABC, DEF, XYZ, QRS"),
    (["admin", "--project", "ABC"], PROJECTS.replace('"acme-abc"', '"Acme"'), "the agent_user 'Acme' of team ABC is not a user name"),
    (["admin", "--project", "ABC"], PROJECTS.replace("6768", "80"), "the paseo_port of team ABC must be a whole number from 1024 to 65535"),
    (["admin", "--project", "ABC"], PROJECTS.replace('[service]\nuser = "acme-agent"\n', ""), r"has no \[service\] user"),
])
def test_admin_of_a_project_refuses_a_table_it_cannot_use(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], text: str,
                                                          fault: str) -> None:
    config = tmp_path / "orchestrator.toml"
    config.write_text(text)
    monkeypatch.setattr(owlcode, "CONFIG", config)
    with pytest.raises(owlcode.Refused, match=fault):
        owlcode.argv_for(args)


WATCH = '''[service]
user = "acme-orch"
install_dir = "/usr/local/lib/orchestrator"   # the installed copy
python = "/usr/local/bin/python3"
'''


def test_watch_runs_the_installed_watch_as_the_service_s_user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "orchestrator.toml"
    config.write_text(PROJECTS.replace('[service]\nuser = "acme-agent"\n', WATCH))
    monkeypatch.setattr(owlcode, "CONFIG", config)
    monkeypatch.delenv("NO_COLOR", raising=False)
    run = ["sudo", "-u", "acme-orch", "-H", "/usr/local/bin/python3", "-I", "/usr/local/lib/orchestrator/orchestrator.py",
           "--config", str(config), "--watch"]
    assert owlcode.argv_for(["watch"]) == run
    assert owlcode.argv_for(["watch", "--once"]) == [*run, "--once"]
    monkeypatch.setenv("NO_COLOR", "1")  # sudo clears the environment: the owner's choice goes through as an assignment
    assert owlcode.argv_for(["watch"]) == [*run[:4], "NO_COLOR=1", *run[4:]]
    assert "watch" in owlcode.FROM_ROOT  # the service's user cannot open the owner's checkout
    monkeypatch.delenv("NO_COLOR")
    assert owlcode.argv_for(["watch", "--graph", "--once"]) == [*run, "--graph", "--once"]
    assert owlcode.argv_for(["graph", "ABC-201"]) == [*run[:-1], "--graph-of", "ABC-201"]  # OWL-263: as the service's user, like watch
    assert "graph" in owlcode.FROM_ROOT
    for bad in (["graph"], ["graph", "201"], ["graph", "ABC-1", "ABC-2"], ["graph", "--once"], ["watch", "--graph", "--graph"]):
        with pytest.raises(owlcode.Refused):
            owlcode.argv_for(bad)
    config.write_text(WATCH.replace('"acme-orch"', "'acme-orch'").replace('"/usr/local/lib/orchestrator"', "'/usr/local/lib/orchestrator'"))
    assert owlcode.argv_for(["watch"]) == run, "TOML's literal strings, as products() reads them"


@pytest.mark.parametrize(("args", "text", "fault"), [
    (["watch", "--all"], WATCH, r"owlcode watch \[--once\] \[--graph\]: --once prints the plan one time, --graph draws the blocked-by tree; no other argument"),
    (["watch"], WATCH.replace('install_dir = "/usr/local/lib/orchestrator"', ""), r"has no \[service\] install_dir"),
    (["watch"], "[github]\nuser = \"x\"\n", r"has no \[service\] user or install_dir"),
    (["watch"], WATCH.replace('"/usr/local/lib/orchestrator"', '"lib/orchestrator"'), "install_dir 'lib/orchestrator' is not an absolute path"),
    (["watch"], WATCH.replace('"acme-orch"', '"Acme Orch"'), "user 'Acme Orch' is not a user name"),
])
def test_watch_refuses_a_config_it_cannot_use(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], text: str, fault: str) -> None:
    config = tmp_path / "orchestrator.toml"
    config.write_text(text)
    monkeypatch.setattr(owlcode, "CONFIG", config)
    with pytest.raises(owlcode.Refused, match=fault):
        owlcode.argv_for(args)
    monkeypatch.setattr(owlcode, "CONFIG", tmp_path / "missing.toml")
    with pytest.raises(owlcode.Refused, match=r"cannot read .*`owlcode watch` takes the orchestrator's user"):
        owlcode.argv_for(["watch"])


ITEMS = PROJECTS.replace('[linear]\nteam = "ABC"\n', '[linear]\nteam = "ABC"\nlinear_key_env = "LINEAR_API_KEY"\n').replace(
    'paseo_port = 6768\n', 'paseo_port = 6768\npaseo_host = "100.101.102.103:6768"\npaseo_password_item = "acme-orch-agent.abc-paseo-password"\n'
).replace('paseo_port = 6769\n', 'paseo_port = 6769\nlinear_key_env = "DEF_LINEAR_API_KEY"\npaseo_password_item = "acme-orch-agent.def-paseo-password"\n')


def test_admin_of_the_orchestrator_passes_each_item_that_the_service_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """OWL-61: the orchestrator's own user. Its name comes from the command, and each table's linear_key_env and
    paseo_password_item go to agent_user.py, which prints a `security` command for each."""
    config = tmp_path / "orchestrator.toml"
    config.write_text(ITEMS)
    monkeypatch.setattr(owlcode, "CONFIG", config)
    assert owlcode.argv_for(["admin", "--orchestrator", "acme-orch"]) == [
        "sudo", "AGENT_USER=acme-orch", *PY, AGENT, "--", "admin", "--orchestrator",
        "--linear-env", "LINEAR_API_KEY", "--linear-env", "DEF_LINEAR_API_KEY",
        "--paseo-item", "acme-orch-agent.abc-paseo-password", "--paseo-item", "acme-orch-agent.def-paseo-password"]
    config.write_text(PROJECTS)
    assert owlcode.argv_for(["admin", "--orchestrator", "acme-orch"]) == [
        "sudo", "AGENT_USER=acme-orch", *PY, AGENT, "--", "admin", "--orchestrator"]


@pytest.mark.parametrize(("args", "fault"), [
    (["admin", "--orchestrator"], "name the orchestrator's user, and nothing else"),
    (["admin", "--orchestrator", "acme-orch", "--project", "ABC"], "name the orchestrator's user, and nothing else"),
    (["admin", "--orchestrator", "Acme Orch"], "'Acme Orch' is not a user name"),
    (["admin", "--orchestrator", "acme-xyz"], "acme-xyz is the agent_user of team XYZ: sessions run there"),
])
def test_admin_of_the_orchestrator_refuses_a_wrong_name_and_a_project_s_user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                             args: list[str], fault: str) -> None:
    config = tmp_path / "orchestrator.toml"
    config.write_text(PROJECTS)
    monkeypatch.setattr(owlcode, "CONFIG", config)
    with pytest.raises(owlcode.Refused, match=fault):
        owlcode.argv_for(args)


def test_admin_of_the_orchestrator_refuses_the_service_user_while_a_table_has_no_agent_user(tmp_path: Path,
                                                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    """OWL-66 (R2-1 of PR #7): a table with no agent_user runs its sessions in [service] user, so that user is no
    orchestrator's user yet. When every table has its own agent_user, the service user is the right name."""
    config = tmp_path / "orchestrator.toml"
    base = PROJECTS.replace('agent_user = "acme-agent"\n', '').replace('agent_user = \'acme-xyz\'', 'agent_user = "acme-xyz"')
    config.write_text(base)
    monkeypatch.setattr(owlcode, "CONFIG", config)
    with pytest.raises(owlcode.Refused, match=r"acme-agent is \[service\] user, and team DEF.* names no agent_user"):
        owlcode.argv_for(["admin", "--orchestrator", "acme-agent"])
    config.write_text(base.replace('paseo_port = 6769\n', 'paseo_port = 6769\nagent_user = "acme-def"\n').replace(
        'repo = "owner/qrs"\n', 'repo = "owner/qrs"\nagent_user = "acme-qrs"\n').replace(
        'paseo_port = 6768\n', 'paseo_port = 6768\nagent_user = "acme-abc"\n', 1))
    assert owlcode.argv_for(["admin", "--orchestrator", "acme-agent"])[:2] == ["sudo", "AGENT_USER=acme-agent"]


def _clone_with_commits(tmp_path: Path, count: int) -> tuple[Path, list[str]]:
    """A checkout with `origin/main` of `count` commits (a bare remote), and the hashes."""
    remote, clone = tmp_path / "remote.git", tmp_path / "clone"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True, capture_output=True)
    hashes = []
    for n in range(count):
        subprocess.run([*git, "-C", str(clone), "commit", "-q", "--allow-empty", "-m", f"Merge pull request #{n}"], check=True)
        hashes.append(subprocess.run(["git", "-C", str(clone), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip())
    subprocess.run(["git", "-C", str(clone), "push", "-q", "origin", "HEAD:main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(clone), "fetch", "-q", "origin"], check=True)
    return clone, hashes


def _version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, commit: str | None, count: int = 3) -> list[str]:
    clone, hashes = _clone_with_commits(tmp_path, count)
    install = tmp_path / "install"
    install.mkdir()
    if commit is not None:
        (install / "COMMIT").write_text((hashes[int(commit)] if commit.isdigit() else commit) + "\n")
    config = tmp_path / "orchestrator.toml"
    config.write_text(f'[service]\ninstall_dir = "{install}"\n')
    monkeypatch.setattr(owlcode, "REPO", clone)
    return owlcode.version_lines(config)


def test_version_two_commits_behind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lines = _version(tmp_path, monkeypatch, "0")
    assert re.fullmatch(r"installed: [0-9a-f]+ \(\d{4}-\d\d-\d\d, Merge pull request #0\)", lines[0])
    assert lines[1:] == ["origin/main: 2 commits after it: run owlcode install"]


def test_version_at_main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lines = _version(tmp_path, monkeypatch, "2")
    assert lines[0].startswith("installed: ") and lines[1:] == ["origin/main: no commit after it"]


def test_version_without_commit_and_with_an_unknown_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _version(tmp_path, monkeypatch, None) == ["not installed: run owlcode install"]
    unknown = "a" * 40
    (tmp_path / "b").mkdir()
    assert _version(tmp_path / "b", monkeypatch, unknown) == [f"installed {unknown}: not a commit of this checkout"]


def test_version_says_a_failed_fetch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clone, hashes = _clone_with_commits(tmp_path, 2)
    install = tmp_path / "install"
    install.mkdir()
    (install / "COMMIT").write_text(hashes[0])
    config = tmp_path / "orchestrator.toml"
    config.write_text(f'[service]\ninstall_dir = "{install}"\n')
    monkeypatch.setattr(owlcode, "REPO", clone)

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        done = owlcode.git_out(*args)
        return subprocess.CompletedProcess(done.args, 1, "", "no network") if args[0] == "fetch" else done
    lines = owlcode.version_lines(config, git)
    assert lines[1] == "fetch failed: the count uses the last origin/main" and "1 commit after it" in lines[2]


def test_version_is_in_the_list_and_takes_no_argument(capsys: pytest.CaptureFixture[str]) -> None:
    assert "owlcode version " in owlcode.help_text()
    assert owlcode.main(["version", "x"]) == 2


def test_version_refuses_when_origin_main_cannot_be_counted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clone, hashes = _clone_with_commits(tmp_path, 1)
    install = tmp_path / "install"
    install.mkdir()
    (install / "COMMIT").write_text(hashes[0])
    config = tmp_path / "orchestrator.toml"
    config.write_text(f'[service]\ninstall_dir = "{install}"\n')
    monkeypatch.setattr(owlcode, "REPO", clone)

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        done = owlcode.git_out(*args)
        return subprocess.CompletedProcess(done.args, 128, "", "bad revision") if args[0] == "rev-list" else done
    with pytest.raises(owlcode.Refused, match=r"cannot count the commits of origin/main.*bad revision"):
        owlcode.version_lines(config, git)


def test_notify_test_runs_the_installed_notify_test_as_the_service_s_user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "orchestrator.toml"
    config.write_text(PROJECTS.replace('[service]\nuser = "acme-agent"\n', WATCH))
    monkeypatch.setattr(owlcode, "CONFIG", config)
    assert owlcode.argv_for(["notify-test"]) == ["sudo", "-u", "acme-orch", "-H", "/usr/local/bin/python3", "-I",
                                                 "/usr/local/lib/orchestrator/orchestrator.py", "--config", str(config), "--notify-test"]
    assert "notify-test" in owlcode.FROM_ROOT
    with pytest.raises(owlcode.Refused, match="takes no argument"):
        owlcode.argv_for(["notify-test", "now"])


def test_up_in_an_account_outside_admin_stops_before_the_launcher_with_the_line_and_exit_1(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    execs: list[list[str]] = []
    monkeypatch.setattr(owlcode.os, "execvp", lambda f, argv: execs.append(list(argv)))
    monkeypatch.setattr(owlcode.os, "chdir", lambda path: None)
    monkeypatch.setattr(owlcode, "account_groups", lambda: ("agents", ["staff"]))
    assert owlcode.main(["up"]) == 1
    assert capsys.readouterr().err == ("owlcode up: agents is not an admin, and owlcode up needs sudo: "
                                       "run it in your own account, at the Mac\n")
    assert execs == []
    monkeypatch.setattr(owlcode, "account_groups", lambda: ("owner", ["staff", "admin"]))
    owlcode.main(["up"])
    assert execs == [[*PY, INSTALL, "--", "up"]]
    owlcode.main(["check"])  # only `up` is checked
    assert len(execs) == 2


def test_the_launcher_reads_the_account_name_and_every_group(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace
    monkeypatch.setattr(owlcode.pwd, "getpwuid", lambda uid: SimpleNamespace(pw_name="owner", pw_gid=20))
    monkeypatch.setattr(owlcode.os, "getgrouplist", lambda name, gid: [20, 80, 999])
    monkeypatch.setattr(owlcode.grp, "getgrgid", lambda gid: SimpleNamespace(gr_name={20: "staff", 80: "admin"}[gid]))
    assert owlcode.account_groups() == ("owner", ["staff", "admin"])
