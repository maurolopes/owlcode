"""The adapters of the agents' guards: Claude Code's (.claude/hooks/adapter.py: a refusal is the message on stderr and exit
status 2) and agy's (.agents/guards/agy.py: a refusal is `{"decision": "deny", ...}` on stdout). Each turns a tool call into
an action of the guards' contract (.agents/guards/guard.py)."""

import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
ADAPTER = REPO / ".claude" / "hooks" / "adapter.py"


def call(event: object, python: str = sys.executable) -> subprocess.CompletedProcess[str]:
    text = event if isinstance(event, str) else json.dumps(event)
    return subprocess.run([python, str(ADAPTER)], input=text, capture_output=True, text=True, check=False)


@pytest.fixture
def main_checkout(tmp_path: Path) -> Path:
    """A main checkout of a repository on this workflow: the edit guard refuses its files."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "core.hooksPath", ".githooks"], check=True)
    return tmp_path


@pytest.mark.parametrize(("tool", "key"), [("Edit", "file_path"), ("Write", "file_path"), ("NotebookEdit", "notebook_path")])
def test_an_edit_in_the_main_checkout_is_refused(main_checkout: Path, tool: str, key: str) -> None:
    done = call({"tool_name": tool, "tool_input": {key: str(main_checkout / "app.py")}, "cwd": str(main_checkout)})
    assert done.returncode == 2 and "mise run start NAME" in done.stderr


def test_a_relative_path_is_read_from_the_calls_folder(main_checkout: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    assert call({"tool_name": "Write", "tool_input": {"file_path": "app.py"}, "cwd": str(main_checkout)}).returncode == 2
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    assert call({"tool_name": "Write", "tool_input": {"file_path": "app.py"}, "cwd": str(elsewhere)}).returncode == 0


def test_a_kill_by_name_is_refused_and_a_kill_by_pid_passes() -> None:
    done = call({"tool_name": "Bash", "tool_input": {"command": "pkill -f vite"}, "cwd": "/tmp"})
    assert done.returncode == 2 and "by their PID" in done.stderr
    assert call({"tool_name": "Bash", "tool_input": {"command": "kill 1234"}, "cwd": "/tmp"}).returncode == 0


@pytest.mark.parametrize("event", [
    "not json",
    [1],
    {"tool_input": {"command": "pkill x"}},  # no tool name
    {"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts", "command": "pkill x"}},
    {"tool_name": "Bash", "tool_input": {}},
    {"tool_name": "Bash"},
    {"tool_name": "Edit", "tool_input": {"file_path": 3}},
])
def test_a_call_no_guard_reads_passes(event: object) -> None:
    done = call(event)
    assert done.returncode == 0 and done.stderr == "", event


def test_the_adapter_runs_on_the_macs_own_python() -> None:
    """settings.json runs `python3` from PATH, which can be macOS's 3.9."""
    if not Path("/usr/bin/python3").exists():
        pytest.skip("platform: no /usr/bin/python3 here")
    assert call({"tool_name": "Bash", "tool_input": {"command": "pkill x"}}, "/usr/bin/python3").returncode == 2


def test_claude_codes_settings_send_every_guarded_tool_to_the_adapter() -> None:
    hooks = json.loads((REPO / ".claude" / "settings.json").read_text())["hooks"]["PreToolUse"]
    commands = {entry["matcher"]: [hook["command"] for hook in entry["hooks"]] for entry in hooks}
    adapter = 'python3 "$CLAUDE_PROJECT_DIR/.claude/hooks/adapter.py"'
    assert commands == {"Edit|Write|NotebookEdit": [adapter], "Bash": [adapter]}


AGY = REPO / ".agents" / "guards" / "agy.py"


def agy(event: object, python: str = sys.executable) -> dict[str, object]:
    """agy's adapter (.agents/guards/agy.py): the payload of agy's hooks.md on stdin, the decision on stdout."""
    text = event if isinstance(event, str) else json.dumps(event)
    done = subprocess.run([python, "-I", str(AGY)], input=text, capture_output=True, text=True, check=False)
    assert done.returncode == 0 and done.stderr == "", done
    reply: dict[str, object] = json.loads(done.stdout)
    return reply


def agy_call(name: str, args: dict[str, object], cwd: Path | str) -> dict[str, object]:
    return agy({"toolCall": {"name": name, "args": args}, "cwd": str(cwd), "workspacePaths": [str(cwd)], "hookEventName": "PreToolUse"})


@pytest.mark.parametrize(("tool", "args"), [
    ("write_file", {"Path": "app.py", "Content": "x"}),
    ("edit_file", {"Path": "app.py", "Target": "a", "Replacement": "b"}),
])
def test_agy_refuses_an_edit_in_the_main_checkout(main_checkout: Path, tool: str, args: dict[str, object]) -> None:
    for path in (str(main_checkout / "app.py"), "app.py"):  # an absolute path, and a relative one read from `cwd`
        reply = agy_call(tool, {**args, "Path": path}, main_checkout)
        assert reply["decision"] == "deny" and "mise run start NAME" in str(reply["reason"]), (tool, path)


def test_agy_allows_an_edit_in_a_worktree(main_checkout: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    subprocess.run(["git", "-C", str(main_checkout), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "commit", "-q", "--allow-empty", "-m", "first"], check=True)
    worktree = tmp_path_factory.mktemp("worktrees") / "abc-1-change"
    subprocess.run(["git", "-C", str(main_checkout), "worktree", "add", "-q", "-b", "abc-1-change", str(worktree)], check=True)
    assert agy_call("write_file", {"Path": "app.py", "Content": "x"}, worktree) == {"decision": "allow"}
    assert agy_call("edit_file", {"Path": str(worktree / "app.py")}, main_checkout) == {"decision": "allow"}


def test_agy_expands_a_home_path(main_checkout: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(main_checkout))
    assert agy_call("write_file", {"Path": "~/app.py"}, "/tmp")["decision"] == "deny"


def test_agy_refuses_a_kill_by_name_and_allows_a_kill_by_pid() -> None:
    reply = agy_call("run_command", {"CommandLine": "pkill -f x"}, "/tmp")
    assert reply["decision"] == "deny" and "by their PID" in str(reply["reason"])
    assert agy_call("run_command", {"CommandLine": "kill 123"}, "/tmp") == {"decision": "allow"}


@pytest.mark.parametrize("event", [
    "not json",
    "",
    [1],
    {"hookEventName": "PreToolUse"},
    {"toolCall": {"name": "view_file", "args": {"Path": "/etc/hosts", "CommandLine": "pkill x"}}, "cwd": "/tmp"},  # an unknown tool
    {"toolCall": {"name": "run_command", "args": {}}, "cwd": "/tmp"},
    {"toolCall": {"name": "run_command"}},
    {"toolCall": {"name": "write_file", "args": {"Path": 3}}},
    {"toolCall": "write_file"},
])
def test_agy_allows_a_call_no_guard_reads(event: object) -> None:
    assert agy(event) == {"decision": "allow"}, event


def test_agy_reads_a_cwd_that_is_no_text_as_no_folder() -> None:
    reply = agy({"toolCall": {"name": "run_command", "args": {"CommandLine": "pkill x"}}, "cwd": 3})
    assert reply["decision"] == "deny"


def test_agy_allows_when_the_guards_crash(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """A crash of the adapter refuses nothing: the hook prints `allow`, as Claude Code's adapter lets the call pass."""
    spec = importlib.util.spec_from_file_location("agy_under_test", AGY)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.guard, "decide", lambda action: 1 / 0)
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"toolCall": {"name": "run_command"}}'))
    assert module.main() == 0
    assert json.loads(capsys.readouterr().out) == {"decision": "allow"}


def test_agy_runs_on_the_macs_own_python() -> None:
    if not Path("/usr/bin/python3").exists():
        pytest.skip("platform: no /usr/bin/python3 here")
    assert agy({"toolCall": {"name": "run_command", "args": {"CommandLine": "pkill x"}}}, "/usr/bin/python3")["decision"] == "deny"


def test_agys_hooks_send_every_guarded_tool_to_the_adapter() -> None:
    hooks = json.loads((REPO / ".agents" / "hooks.json").read_text())
    assert hooks == {"owl-guards": {"PreToolUse": [{
        "matcher": "write_file|edit_file|run_command",
        "hooks": [{"type": "command", "command": "python3 -I .agents/guards/agy.py", "timeout": 10}],
    }]}}
    assert (REPO / ".agents/guards/agy.py").is_file()
    listed = (REPO / ".workflow" / "loop-files.txt").read_text().splitlines()
    assert ".agents/hooks.json" in listed and ".agents/guards/" in listed


def test_agys_hook_command_runs_from_the_workspace_root(main_checkout: Path) -> None:
    """The documented command is relative to the workspace root: run it there, with the payload of a refused call."""
    done = subprocess.run(["python3", "-I", ".agents/guards/agy.py"], cwd=REPO, check=False, capture_output=True, text=True,
                          input=json.dumps({"toolCall": {"name": "write_file", "args": {"Path": str(main_checkout / "a.py")}}, "cwd": str(main_checkout)}))
    assert json.loads(done.stdout)["decision"] == "deny", done
