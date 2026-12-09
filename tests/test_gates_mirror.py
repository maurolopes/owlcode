"""The copy of a head's last full gates result (.github/gates_mirror.py, OWL-176). A run of the gates for a label other than
`recheck` runs each gate job on GitHub's runner and copies the result of the head's last full run: it passes only when that run
passed, so the newest check run of `python` never shows a red gate as green (OWL-164). The script runs with `gh` and the clock
faked, never the network."""

import importlib.util
import json
import sys
from types import ModuleType
from typing import Any

import pytest

from tests.conftest import REAL_REPO

HEAD = "a" * 40
LABEL = "gates label run: escalated"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("github_gates_mirror", REAL_REPO / ".github" / "gates_mirror.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


mirror = load()


def wf(ident: int, status: str = "completed", title: str = "ABC-7: a change", event: str = "pull_request",
       started: str | None = None) -> dict[str, Any]:
    """One run as the runs endpoint reads it; a higher id starts later, unless `started` says otherwise."""
    return {"id": ident, "status": status, "event": event, "display_title": title, "html_url": f"https://run/{ident}",
            "run_started_at": started or f"2026-12-09T01:{ident:02d}:00Z"}


def jobs(**conclusions: str | None) -> dict[str, Any]:
    return {"jobs": [{"name": name, "status": "completed" if value else "in_progress", "conclusion": value}
                     for name, value in conclusions.items()]}


class Tools:
    """`gh` and the clock faked. `runs` is a list of replies of the runs endpoint (the last one repeats), `by_run` the jobs of
    each run by its id. The clock moves by the poll time at each sleep, so a wait ends without a real one."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, runs: list[list[dict[str, Any]]], by_run: dict[int, dict[str, Any]] | None = None,
                 fail_reads: int = 0, fail_at: tuple[int, ...] = ()):
        self.calls: list[str] = []
        self.now = 0.0
        self.runs, self.by_run, self.fail_reads = list(runs), by_run or {}, fail_reads
        self.reads, self.fail_at = 0, fail_at  # the reads of the runs that fail, by their number
        monkeypatch.setattr(mirror, "gh", self.gh)
        monkeypatch.setattr(mirror.time, "sleep", self.sleep)
        monkeypatch.setattr(mirror.time, "monotonic", lambda: self.now)

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def gh(self, *args: str) -> Any:
        self.calls.append(" ".join(args))
        path = args[1]
        if "/jobs" in path:
            ident = int(path.split("/runs/")[1].split("/")[0])
            return mirror.Result(0, json.dumps(self.by_run[ident])) if ident in self.by_run else mirror.Result(1, "")
        self.reads += 1
        if self.reads in self.fail_at:
            return mirror.Result(1, "")
        if self.fail_reads:
            self.fail_reads -= 1
            return mirror.Result(1, "")
        reply = self.runs.pop(0) if len(self.runs) > 1 else self.runs[0]
        return mirror.Result(0, json.dumps({"workflow_runs": reply}))


def copy(capsys: pytest.CaptureFixture[str], timeout: float = 600, appear: float = 30, poll: float = 10) -> tuple[int, str]:
    code = mirror.mirror("o/r", "python", HEAD, "gates.yml", timeout, appear, poll)
    return code, capsys.readouterr().out


def test_a_passed_full_run_gives_a_pass(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    tools = Tools(monkeypatch, [[wf(5)]], {5: jobs(changes="success", python="success")})
    code, out = copy(capsys)
    assert code == 0 and "passed" in out
    assert tools.calls[0] == f"api repos/o/r/actions/workflows/gates.yml/runs?head_sha={HEAD}&event=pull_request&per_page=100"


def test_a_failed_full_run_gives_a_failure(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    Tools(monkeypatch, [[wf(5)]], {5: jobs(changes="success", python="failure")})
    code, out = copy(capsys)
    assert code == 1 and "ended with failure" in out


def test_a_full_run_in_progress_is_waited_for_and_then_passes(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    tools = Tools(monkeypatch, [[wf(5, "in_progress")], [wf(5, "in_progress")], [wf(5)]], {5: jobs(python="success")})
    code, _ = copy(capsys)
    assert code == 0 and tools.now == 20, "two polls of 10 seconds"


def test_a_full_run_that_does_not_end_in_time_gives_a_failure(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    Tools(monkeypatch, [[wf(5, "queued")]])
    code, out = copy(capsys, timeout=60)
    assert code == 1 and "did not end, or its jobs could not be read, within 60 seconds" in out


def test_a_cancelled_full_run_gives_a_failure(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    Tools(monkeypatch, [[wf(5)]], {5: jobs(changes="success", python="cancelled")})
    code, out = copy(capsys)
    assert code == 1 and "ended with cancelled" in out


def test_a_skipped_job_and_a_run_without_the_job_give_a_failure(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """A skipped gate did not run, and a job that is not there did not run either."""
    Tools(monkeypatch, [[wf(5)]], {5: jobs(python="skipped")})
    assert copy(capsys)[0] == 1
    Tools(monkeypatch, [[wf(5)]], {5: jobs(changes="success")})
    code, out = copy(capsys)
    assert code == 1 and "has no job python" in out


def test_no_full_run_gives_a_failure_after_the_short_wait(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    tools = Tools(monkeypatch, [[]])
    code, out = copy(capsys, appear=30)
    assert code == 1 and "no full run of gates.yml exists" in out and tools.now == 30
    Tools(monkeypatch, [[wf(5, event="workflow_dispatch"), wf(6, event="push")]])
    assert copy(capsys)[0] == 1, "a run by hand and a push are no full run of a pull request"


def test_a_full_run_that_starts_in_the_same_second_as_the_label_run_is_found(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """A pull request that opens with its Area label starts the full run and the label run together."""
    Tools(monkeypatch, [[], [], [wf(5)]], {5: jobs(python="success")})
    assert copy(capsys)[0] == 0


def test_a_label_run_over_an_older_failed_full_run_gives_a_failure(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """The label run's own pass, and an earlier label run's, never stand for the full run: the head's newest check is red."""
    Tools(monkeypatch, [[wf(9, title=LABEL), wf(8, title=LABEL), wf(5)]],
          {5: jobs(python="failure"), 8: jobs(python="success"), 9: jobs(python="success")})
    code, out = copy(capsys)
    assert code == 1 and "https://run/5" in out


def test_a_label_run_over_an_older_passed_full_run_gives_a_pass(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    Tools(monkeypatch, [[wf(9, title=LABEL), wf(5)]], {5: jobs(python="success"), 9: jobs(python="failure")})
    assert copy(capsys)[0] == 0


def test_the_newest_full_run_decides_and_a_rerun_is_newer_than_a_later_run(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """The label `recheck` starts a full run (it has the title of the pull request), and it decides when it is the newest."""
    Tools(monkeypatch, [[wf(5), wf(7)]], {5: jobs(python="failure"), 7: jobs(python="success")})
    assert copy(capsys)[0] == 0
    # run 5 failed, then run 7 passed, then run 5 was rerun (the same id, a newer start) and failed again
    Tools(monkeypatch, [[wf(5, started="2026-12-09T02:00:00Z"), wf(7)]], {5: jobs(python="failure"), 7: jobs(python="success")})
    assert copy(capsys)[0] == 1


def test_a_failed_read_is_tried_again_and_fails_only_at_the_timeout(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """R1-1: a read that fails (a 5xx, a rate limit) is no verdict, also after the `appear` time, while the run is in progress."""
    Tools(monkeypatch, [[wf(5)]], {5: jobs(python="success")}, fail_reads=2)
    assert copy(capsys)[0] == 0
    # the run is in progress, the reads 4 to 7 fail after the `appear` time (30 s), then the run passes
    tools = Tools(monkeypatch, [[wf(5, "in_progress")]] * 8 + [[wf(5)]],
                  {5: jobs(python="success")}, fail_at=(4, 5, 6, 7))
    code, out = copy(capsys, appear=30, timeout=600)
    assert code == 0 and tools.now == 120, "13 reads (4 failed), a poll of 10 seconds between them, past the 30 seconds of `appear`"
    Tools(monkeypatch, [[wf(5)]], {5: jobs(python="success")}, fail_reads=999)
    code, out = copy(capsys, timeout=60)
    assert code == 1 and "could not be read within 60 seconds" in out
    Tools(monkeypatch, [[wf(5)]], {})  # the jobs of the run cannot be read
    code, out = copy(capsys, timeout=60)
    assert code == 1 and "jobs could not be read" in out


def test_a_reply_that_is_no_json_is_a_failed_read(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(mirror, "gh", lambda *args: mirror.Result(0, "<html>bad gateway</html>"))
    monkeypatch.setattr(mirror.time, "sleep", lambda seconds: None)
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(mirror.time, "monotonic", lambda: float(next(clock)))
    code, out = copy(capsys, timeout=60)
    assert code == 1 and "could not be read" in out


def test_a_jobs_reply_that_is_no_json_is_tried_again_until_the_timeout(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """R2-1: a jobs read with exit code 0 and no JSON is no traceback: it is tried again, as a failed read is."""
    replies = iter(["<html>bad gateway</html>", json.dumps(jobs(python="success"))])

    def gh(*args: str) -> Any:
        if "/jobs" in args[1]:
            return mirror.Result(0, next(replies, "<html>bad gateway</html>"))
        return mirror.Result(0, json.dumps({"workflow_runs": [wf(5)]}))

    monkeypatch.setattr(mirror, "gh", gh)
    monkeypatch.setattr(mirror.time, "sleep", lambda seconds: None)
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(mirror.time, "monotonic", lambda: float(next(clock)))
    assert copy(capsys, timeout=600)[0] == 0, "the second read of the jobs is JSON and passes"
    monkeypatch.setattr(mirror, "gh", lambda *args: mirror.Result(0, json.dumps({"workflow_runs": [wf(5)]}) if "/jobs" not in args[1] else "x"))
    clock = iter(range(0, 1000, 10))
    code, out = copy(capsys, timeout=60)
    assert code == 1 and "jobs could not be read" in out


def test_the_command_line_reads_the_repository_from_the_environment(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    seen: list[tuple[Any, ...]] = []

    def fake(*args: Any) -> int:
        seen.append(args)
        return 0

    monkeypatch.setattr(mirror, "mirror", fake)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    assert mirror.main(["python", HEAD, "gates.yml"]) == 0
    assert seen == [("o/r", "python", HEAD, "gates.yml", 1100, 60, 15)]
    monkeypatch.delenv("GITHUB_REPOSITORY")
    assert mirror.main(["python", HEAD, "gates.yml"]) == 2
