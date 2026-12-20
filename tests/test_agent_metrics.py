"""Check the run's speed lines and the Claude Code transcript fallback."""

import json
from pathlib import Path
import re
import runpy
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / ".agents/metrics/report.py"
REPORT = runpy.run_path(str(SCRIPT))


def test_speed_lines_from_jsonl(tmp_path):
    path = tmp_path / "run.jsonl"
    base = dict(provider="pi-ollama", model="deepseek", input=100, cached=75, output=50, cost=0.015)
    calls = [dict(base, role="run", ttft_s=t, tokens_per_s=100 / t) for t in (1, 2, 4)]
    calls += [dict(base, role="review", ttft_s=1, tokens_per_s=50, cost=None)]
    path.write_text("\n".join(map(json.dumps, calls)) + "\n{\n")
    assert list(REPORT["summary"](REPORT["entries"](path))) == [
        "Speed: pi-ollama/deepseek, 3 calls, TTFT median 2.00 s (p90 4.00 s), "
        "throughput median 50.0 tok/s, tokens 300/225/150 in/cached/out, cost $0.045000",
        "Local review speed: pi-ollama/deepseek, 1 calls, TTFT median 1.00 s (p90 1.00 s), "
        "throughput median 50.0 tok/s, tokens 100/75/50 in/cached/out, cost n/a",
    ]


def test_a_review_invocation_marks_its_throughput_approximate():
    rows = [dict(role="review", provider="claude-code", model="m", input=100, cached=80, output=100,
                 cost=0.5, ttft_s=None, tokens_per_s=50, timing="invocation")]
    assert list(REPORT["summary"](rows)) == [
        "Local review speed: claude-code/m, 1 calls, TTFT median n/a (p90 n/a), "
        "throughput median ~50.0 tok/s, tokens 100/80/100 in/cached/out, cost $0.500000",
    ]


def test_a_claude_session_finds_the_transcript_in_its_project_folder(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    projects = tmp_path / "claude" / "projects"
    folder = projects / re.sub(r"[^A-Za-z0-9]", "-", str(Path.cwd()))
    folder.mkdir(parents=True)
    transcript = folder / "mine.jsonl"
    transcript.write_text("")
    environ = {"CLAUDE_CONFIG_DIR": str(tmp_path / "claude"), "CLAUDE_CODE_SESSION_ID": "mine"}
    assert REPORT["session_transcript"](environ) == transcript


def test_a_claude_session_reads_only_its_own_transcript(tmp_path, monkeypatch):
    prompt = "/implement ABC-123 start 20261122T123456Z-test"

    def rows(model, request):
        return [
            dict(type="user", timestamp="2026-11-22T12:34:56Z", message=dict(content=prompt)),
            dict(type="assistant", requestId=request, timestamp="2026-11-22T12:34:58Z", effort="high",
                 message=dict(model=model, content="private reply",
                              usage=dict(input_tokens=10, cache_read_input_tokens=80,
                                         cache_creation_input_tokens=10, output_tokens=100))),
        ]

    projects = tmp_path / "claude" / "projects"
    (projects / "-work").mkdir(parents=True)
    (projects / "-other").mkdir(parents=True)
    (projects / "-work" / "mine.jsonl").write_text("\n".join(map(json.dumps, rows("mine-model", "mine"))))
    (projects / "-other" / "other.jsonl").write_text("\n".join(map(json.dumps, rows("other-model", "other"))))
    run = "ABC-123-20261122T123456Z-test"
    state = tmp_path / ".local/state/agent-metrics" / f"{run}.jsonl"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "mine")
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), run])
    for _ in range(2):
        runpy.run_path(str(SCRIPT), run_name="__main__")
    found = list(REPORT["entries"](state))
    assert len(found) == 1, "a second report of the same run reads no transcript again"
    assert {row["model"] for row in found} == {"mine-model"}, "the other session's calls stay out"
    assert "private" not in state.read_text()


def test_claude_counts_each_request_once_and_does_not_claim_ttft(tmp_path, monkeypatch, capsys):
    prompt = "/implement ABC-123 start 20261122T123456Z-test"
    usage = dict(input_tokens=10, cache_read_input_tokens=80, cache_creation_input_tokens=10, output_tokens=100)
    call = dict(type="assistant", requestId="same", effort="high",
                message=dict(model="model", usage=usage, content="private reply"))
    rows = [
        dict(type="user", timestamp="2026-11-22T12:34:56Z", message=dict(content=prompt)),
        dict(call, timestamp="2026-11-22T12:34:57Z"),
        dict(call, timestamp="2026-11-22T12:34:58Z"),
        dict(type="assistant", timestamp="2026-11-22T12:34:59Z", uuid="failure", isApiErrorMessage=True,
             message=dict(model="model", content="private error")),
    ]
    assert REPORT["claude_rows"](rows, "different run", "anthropic") == []
    success, failed = REPORT["claude_rows"](rows, prompt, "anthropic")
    assert success["ttft_s"] is None and success["tokens_per_s"] == 50
    assert (success["input"], success["cached"], success["output"]) == (100, 80, 100)
    assert failed["error"] == "api_error" and failed["tokens_per_s"] is None
    assert "private" not in json.dumps([success, failed])
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("\n".join(map(json.dumps, rows)))
    run = "ABC-123-20261122T123456Z-test"
    state = tmp_path / ".local/state/agent-metrics" / f"{run}.jsonl"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), run, "--claude-transcript", str(transcript)])
    for _ in range(2):
        runpy.run_path(str(SCRIPT), run_name="__main__")
        assert list(REPORT["entries"](state)) and len(list(REPORT["entries"](state))) == 2
        assert "TTFT median n/a (p90 n/a), throughput median ~50.0 tok/s" in capsys.readouterr().out
    state.write_text(json.dumps(dict(success, role="review")) + "\n")
    transcript.unlink()
    runpy.run_path(str(SCRIPT), run_name="__main__")
    captured = capsys.readouterr()
    assert captured.out.startswith("Local review speed:")
    assert captured.err == "Cannot read the Claude Code transcript.\n"


PROMPT = "/implement ABC-123 start 20261122T123456Z-test"


def call(request, tokens, *uses):
    return dict(type="assistant", requestId=request, timestamp="2026-11-22T12:35:00Z",
                message=dict(model="m", content=[dict(type="tool_use", id=i, name=n, input=x) for i, n, x in uses],
                             usage=dict(input_tokens=1, cache_read_input_tokens=tokens - 1, output_tokens=5)))


def result(use, text):
    return dict(type="user", timestamp="2026-11-22T12:35:01Z",
                message=dict(content=[dict(type="tool_result", tool_use_id=use, content=text)]))


def read(request, tokens, use, path, text):
    return [call(request, tokens, (use, "Read", dict(file_path=path))), result(use, text)]


def test_the_reads_before_the_first_edit_are_counted(tmp_path):
    root = tmp_path / "main"
    work = root / ".claude" / "worktrees" / "abc-123-x"
    rows = [dict(type="user", timestamp="2026-11-22T12:34:56Z", message=dict(content=PROMPT))]
    rows += read("a", 1000, "r1", str(root / "AGENTS.md"), "a" * 300)
    rows += read("b", 2000, "r2", str(work / "agents/README.md"), [dict(type="text", text="b" * 500)])
    rows += read("c", 3000, "r3", str(work / "agents/README.md"), "b" * 100)
    rows += [call("d", 4000, ("e1", "Edit", dict(file_path=str(work / "x.py"))))]
    rows += read("e", 5000, "r4", str(work / "after.md"), "c" * 900)
    reads, tokens, edited, shell = REPORT["claude_reads"](rows, PROMPT, REPORT["worktree_roots"](work))
    assert (tokens, edited) == (4000, True)
    assert REPORT["read_lines"](reads, tokens, edited, shell) == [
        "Read before the first edit: 900 bytes in 2 files (read tool), 0 bytes of shell output, 4,000 input tokens at the first edit",
        "Largest reads: agents/README.md 600; AGENTS.md 300",
    ], "a read after the first edit is not counted, and a path is relative to the worktree or its main checkout"


def test_the_shell_output_before_the_first_edit_is_counted_and_no_command_is_read(tmp_path):
    rows = [dict(type="user", timestamp="2026-11-22T12:34:56Z", message=dict(content=PROMPT))]
    rows += [call("a", 1000, ("b1", "Bash", dict(command="cat secret-name.md"))), result("b1", "x" * 70)]
    rows += [call("b", 2000, ("b2", "Bash", dict(command="head x"))),
             dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id="b2", is_error=True,
                                                          content=[dict(type="text", text="y" * 5)])]))]
    rows += [call("c", 3000, ("e1", "Write", dict(file_path=str(tmp_path / "x.py"))))]
    rows += [call("d", 4000, ("b3", "Bash", dict(command="cat after"))), result("b3", "z" * 900)]
    reads, tokens, edited, shell = REPORT["claude_reads"](rows, PROMPT, [tmp_path])
    lines = REPORT["read_lines"](reads, tokens, edited, shell)
    assert lines == [
        "Read before the first edit: 0 bytes in 0 files (read tool), 75 bytes of shell output, 3,000 input tokens at the first edit",
        "Largest reads: none",
    ], "a shell result after the first edit is not counted; an error result counts as output"
    assert "secret-name" not in "".join(lines)


def test_a_run_with_no_edit_prints_the_whole_run(tmp_path):
    rows = [dict(type="user", timestamp="2026-11-22T12:34:56Z", message=dict(content=PROMPT))]
    rows += read("a", 1000, "r1", str(tmp_path / "a.md"), "a" * 10)
    rows += read("b", 3000, "r2", str(tmp_path / "bad name.md"), "b" * 20)
    rows += read("c", 2000, "r3", "/elsewhere/c.md", "c" * 30)
    rows += read("d", 2500, "r4", str(tmp_path / "../../home/u/x.md"), "d" * 40)
    rows += [call("e", 500, ("b1", "Bash", dict(command="cat a"))), result("b1", "s" * 7)]
    reads, tokens, edited, shell = REPORT["claude_reads"](rows, PROMPT, [tmp_path])
    assert REPORT["read_lines"](reads, tokens, edited, shell) == [
        "Read in the whole run (no file edit): 100 bytes in 4 files (read tool), 7 bytes of shell output, 3,000 input tokens at the largest call",
        "Largest reads: a.md 10",
    ], "a path that fails NAME, or is outside the roots (also through `..`), is counted but not printed"


def test_records_with_no_file_reads_print_the_input_tokens_only(tmp_path, monkeypatch, capsys):
    run = "ABC-123-20261122T123456Z-test"
    state = tmp_path / ".local/state/agent-metrics" / f"{run}.jsonl"
    state.parent.mkdir(parents=True)
    state.write_text("\n".join(json.dumps(dict(role="run", provider="p", model="m", input=n)) for n in (700, 1500)))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), run])
    runpy.run_path(str(SCRIPT), run_name="__main__")
    assert capsys.readouterr().out.splitlines()[1:] == [
        "Read before the first edit: n/a (the call records hold no file reads or edits), "
        "1,500 input tokens at the largest call",
        "Largest reads: n/a",
    ]


def test_a_claude_report_prints_the_read_lines(tmp_path, monkeypatch, capsys):
    rows = [dict(type="user", timestamp="2026-11-22T12:34:56Z", message=dict(content=PROMPT))]
    rows += read("a", 1000, "r1", str(tmp_path / "a.md"), "private file text")
    rows += [call("b", 2000, ("e1", "Write", dict(file_path=str(tmp_path / "b.md"))))]
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("\n".join(map(json.dumps, rows)))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "ABC-123-20261122T123456Z-test", "--claude-transcript", str(transcript)])
    runpy.run_path(str(SCRIPT), run_name="__main__")
    out = capsys.readouterr().out
    assert out.splitlines()[1:] == [
        "Read before the first edit: 17 bytes in 1 file (read tool), 0 bytes of shell output, 2,000 input tokens at the first edit",
        "Largest reads: a.md 17",
    ]
    assert "private" not in out


def test_a_skill_prompt_after_its_command_message_starts_the_run():
    text = ("<command-message>implement</command-message>\n<command-name>/implement</command-name>\n"
            "<command-args>ABC-123 start 20261122T123456Z-test</command-args>")
    rows = [dict(type="user", timestamp="2026-11-22T12:34:56Z", message=dict(content=text)), call("a", 100)]
    assert [row["type"] for row in REPORT["run_rows"](rows, PROMPT)] == ["user", "assistant"]


@pytest.mark.parametrize("tool", REPORT["EDITS"])
def test_each_edit_tool_ends_the_count_and_an_error_read_is_no_file(tmp_path, tool):
    rows = [dict(type="user", timestamp="2026-11-22T12:34:56Z", message=dict(content=PROMPT))]
    rows += [call("a", 100, ("r1", "Read", dict(file_path=str(tmp_path / "missing.md")))),
             dict(result("r1", "File does not exist."), message=dict(content=[
                 dict(type="tool_result", tool_use_id="r1", is_error=True, content="File does not exist.")]))]
    rows += read("b", 200, "r2", str(tmp_path / "bad name.md"), "b" * 20)
    rows += [dict(call("c", 300, (tool, tool, dict(file_path="x"))), message=dict(content=[
        dict(type="tool_use", id="e1", name=tool, input=dict(file_path="x"))]))]
    reads, tokens, edited, shell = REPORT["claude_reads"](rows, PROMPT, [tmp_path])
    assert REPORT["read_lines"](reads, tokens, edited, shell) == [
        "Read before the first edit: 20 bytes in 1 file (read tool), 0 bytes of shell output, n/a input tokens at the first edit",
        "Largest reads: none",
    ], "a call with no usage prints n/a, and a run whose only read fails NAME prints none"
