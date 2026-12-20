"""Print speed lines for a run, then what it read before its first file edit. The output contains no prompt, reply,
error or file text: only numbers, names and the paths that pass NAME.

A Claude Code run reads its own session transcript: `CLAUDE_CODE_SESSION_ID` names the file under the harness's
`projects` folder, and no other session is opened. `--claude-transcript` overrides that path.
"""

import argparse
from collections import defaultdict
from datetime import datetime
import json
import math
import os
from pathlib import Path
import re
from statistics import median
import sys

RUN_ID = re.compile(r"([A-Z][A-Z0-9]{0,9}-[0-9]{1,7})-([0-9]{8}T[0-9]{6}Z-[A-Za-z0-9.-]{1,63})")
NAME = re.compile(r"[A-Za-z0-9_./:@+-]{1,200}")
SESSION_ID = re.compile(r"[A-Za-z0-9-]{1,64}")
APPROXIMATE = ("transcript", "invocation")  # timing values whose throughput is approximate
STATE = Path.home() / ".local/state/agent-metrics"
EDITS = ("Edit", "MultiEdit", "Write", "NotebookEdit")  # Claude Code's tools that change a file


def entries(path):
    with path.open() as file:
        for line in file:
            try:
                row = json.loads(line)
            except ValueError:
                continue  # The last line can be incomplete when a session writes it.
            if isinstance(row, dict):
                yield row


def number(value):
    return value if type(value) in (int, float) and 0 <= value < math.inf else None


def name(value):
    return value if isinstance(value, str) and NAME.fullmatch(value) else "unknown"


def values(calls, field):
    return sorted(n for row in calls if (n := number(row.get(field))) is not None)


def summary(rows):
    groups = defaultdict(list)
    for row in rows:
        role = row.get("role")
        if role in ("run", "review"):
            groups[role, name(row.get("provider")), name(row.get("model"))].append(row)
    for (role, provider, model), calls in sorted(groups.items(), key=lambda item: (item[0][0] != "run", item[0])):
        ttft = values(calls, "ttft_s")
        tps = values(calls, "tokens_per_s")
        timing = f"{median(ttft):.2f} s (p90 {ttft[math.ceil(.9 * len(ttft)) - 1]:.2f} s)" if ttft else "n/a (p90 n/a)"
        speed = f"{median(tps):.1f} tok/s" if tps else "n/a"
        if tps and any(row.get("timing") in APPROXIMATE for row in calls):
            speed = f"~{speed}"
        tokens = "/".join(str(sum(v)) if (v := values(calls, field)) else "n/a" for field in ("input", "cached", "output"))
        cost = f"${sum(found):.6f}" if (found := values(calls, "cost")) else "n/a"
        prefix = "Speed" if role == "run" else "Local review speed"
        yield (f"{prefix}: {provider}/{model}, {len(calls)} calls, TTFT median {timing}, "
               f"throughput median {speed}, tokens {tokens} in/cached/out, cost {cost}")


def session_transcript(environ):
    """The transcript of the Claude Code session that runs this, from its id, or None. It opens only that session."""
    session = environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    if not SESSION_ID.fullmatch(session):
        return None
    config = Path(environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    name = f"{session}.jsonl"
    direct = config / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(Path.cwd())) / name
    if direct.is_file():
        return direct
    found = [path for path in (config / "projects").glob(f"*/{name}") if path.is_file()]
    return max(found, key=lambda path: path.stat().st_mtime) if found else None


def run_rows(rows, prompt):
    """The session's own user and assistant entries from the run's start prompt on, with no subagent's entries."""
    active = False
    for row in rows:
        if row.get("isSidechain") or row.get("type") not in ("user", "assistant"):
            continue
        if not active:
            content = (row.get("message") or {}).get("content")
            texts = [block.get("text") for block in content if isinstance(block, dict)] if isinstance(content, list) else [content]
            command = "<command-name>/implement</command-name>"
            arguments = f"<command-args>{prompt.removeprefix('/implement ')}</command-args>"
            active = row["type"] == "user" and any(isinstance(text, str) and (
                text.strip() == prompt or (command in text and arguments in text)) for text in texts)
            if not active:
                continue
        yield row


def claude_rows(rows, prompt, provider):
    """Use Claude Code's reply times. Several transcript entries can share one request."""
    calls = {}
    start = None
    for row in run_rows(rows, prompt):
        message = row.get("message") or {}
        try:
            end = int(datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp() * 1000)
        except (KeyError, AttributeError, ValueError):
            continue
        if row["type"] == "user":
            start = end
            continue
        failed = row.get("isApiErrorMessage") or message.get("stop_reason") == "error"
        request = row.get("requestId") or message.get("id") or row.get("uuid")
        usage = message.get("usage")
        if not request or (not failed and not isinstance(usage, dict)):
            continue
        usage = usage if isinstance(usage, dict) else {}
        previous = calls.get(request)
        began = previous["started_ms"] if previous else start
        if previous and end < previous["ended_ms"]:
            continue
        read = number(usage.get("cache_read_input_tokens"))
        written = number(usage.get("cache_creation_input_tokens"))
        raw = number(usage.get("input_tokens"))
        output = number(usage.get("output_tokens"))
        details = usage.get("output_tokens_details") or {}
        calls[request] = dict(role="run", provider=name(provider), model=name(row.get("requestedModel") or message.get("model")),
                              effort=name(row.get("effort")), started_ms=began, first_ms=None, ended_ms=end,
                              ttft_s=None, timing="transcript",
                              tokens_per_s=output * 1000 / (end - began) if not failed and output and began and end > began else None,
                              input=None if raw is None else raw + (read or 0) + (written or 0),
                              cached=read, output=output, reasoning=number(details.get("reasoning_tokens")), cost=None,
                              error="api_error" if failed else None)
        start = end
    return list(calls.values())


def blocks(row):
    content = (row.get("message") or {}).get("content")
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


def input_tokens(usage):
    """The tokens a model call read: the uncached input, the cache reads and the cache writes."""
    usage = usage if isinstance(usage, dict) else {}
    raw = number(usage.get("input_tokens"))
    return None if raw is None else raw + (number(usage.get("cache_read_input_tokens")) or 0) + (
        number(usage.get("cache_creation_input_tokens")) or 0)


def relative(path, roots):
    """The path relative to the first root that holds it, when it passes NAME; else None, and it is not printed."""
    if not isinstance(path, str):
        return None
    for root in roots:
        try:
            found = str(Path(os.path.normpath(path)).relative_to(root))  # `..` cannot leave the root
        except ValueError:
            continue
        return found if NAME.fullmatch(found) else None
    return None


def worktree_roots(folder):
    """The worktree, then its main checkout when the worktree is under `.claude/worktrees`: a run reads there first."""
    roots = [folder]
    parts = folder.parts
    for index in range(len(parts) - 2):
        if parts[index:index + 2] == (".claude", "worktrees"):
            roots.append(Path(*parts[:index]))
    return roots


def claude_reads(rows, prompt, roots):
    """What the read tool returned before the run's first file edit, and the input tokens of the call that made it.

    It returns the reads (the path as the tool got it, the path to print or None, and the bytes of the result as the
    model got it), the input tokens, whether the run edited a file, and the bytes of the shell tool's results (`Bash`;
    only the output, no command is read). With no edit, the tokens are those of the run's largest call.
    """
    pending = {}
    shell = set()
    shell_bytes = 0
    reads = []
    largest = None
    for row in run_rows(rows, prompt):
        if row["type"] == "assistant":
            tokens = input_tokens((row.get("message") or {}).get("usage"))
            uses = [block for block in blocks(row) if block.get("type") == "tool_use"]
            if any(block.get("name") in EDITS for block in uses):
                return reads, tokens, True, shell_bytes
            if tokens is not None:
                largest = max(largest or 0, tokens)
            pending.update((block.get("id"), (block.get("input") or {}).get("file_path"))
                           for block in uses if block.get("name") == "Read" and isinstance(block.get("input"), dict))
            shell.update(block.get("id") for block in uses if block.get("name") == "Bash")
            continue
        for block in blocks(row):
            if block.get("type") != "tool_result" or block.get("tool_use_id") not in pending.keys() | shell:
                continue
            content = block.get("content")
            texts = [content] if isinstance(content, str) else [
                part.get("text") for part in content if isinstance(part, dict)] if isinstance(content, list) else []
            size = sum(len(text.encode()) for text in texts if isinstance(text, str))
            if block["tool_use_id"] in shell:
                shell.discard(block["tool_use_id"])
                shell_bytes += size  # a failed command's output is output too
                continue
            path = pending.pop(block["tool_use_id"])
            if block.get("is_error"):
                continue  # a missing file or a refused read: no file was opened
            reads.append((path, relative(path, roots), size))
    return reads, largest, False, shell_bytes


def read_lines(reads, tokens, edited, shell_bytes=0):
    """The two lines of what a run read. `reads` is None when the harness's records hold no file reads."""
    count = "n/a" if tokens is None else f"{tokens:,}"
    if reads is None:
        return [f"Read before the first edit: n/a (the call records hold no file reads or edits), "
                f"{count} input tokens at the largest call", "Largest reads: n/a"]
    if edited:
        head, at = "Read before the first edit", "at the first edit"
    else:
        head, at = "Read in the whole run (no file edit)", "at the largest call"
    sizes = defaultdict(int)
    printed = {}
    for path, shown, size in reads:
        sizes[path] += size
        printed[path] = shown
    named = sorted(((size, printed[path]) for path, size in sizes.items() if printed[path]),
                   key=lambda item: (-item[0], item[1]))
    files = f"{len(sizes)} file" + ("" if len(sizes) == 1 else "s")
    largest = "; ".join(f"{path} {size:,}" for size, path in named[:3]) or "none"
    return [f"{head}: {sum(size for _, _, size in reads):,} bytes in {files} (read tool), "
            f"{shell_bytes:,} bytes of shell output, {count} input tokens {at}",
            f"Largest reads: {largest}"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", help="KEY-STARTTOKEN")
    parser.add_argument("--claude-transcript", type=Path, help="the current Claude Code session's transcript")
    parser.add_argument("--claude-provider", default="unknown")
    args = parser.parse_args()
    match = RUN_ID.fullmatch(args.run)
    if not match:
        parser.error("expected KEY-STARTTOKEN")
    path = STATE / f"{args.run}.jsonl"
    rows = list(entries(path)) if path.exists() else []
    transcript = args.claude_transcript or session_transcript(os.environ)
    prompt = f"/implement {match[1]} start {match[2]}"
    reads = None
    added = []
    if transcript:
        try:
            reads = claude_reads(entries(transcript), prompt, worktree_roots(Path.cwd()))
            if not any(row.get("role") == "run" for row in rows):
                added = claude_rows(entries(transcript), prompt, args.claude_provider)
        except OSError:
            if args.claude_transcript:  # an automatic path that vanished is no transcript, not an error
                print("Cannot read the Claude Code transcript.", file=sys.stderr)
    if added:
        STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as file:
            file.writelines(f"{json.dumps(row)}\n" for row in added)
        rows.extend(added)
    lines = list(summary(rows)) or ["Speed: unavailable (no call records)"]
    if reads and (reads[0] or reads[1] is not None or reads[2] or reads[3]):
        lines += read_lines(*reads)
    elif calls := [row for row in rows if row.get("role") == "run"]:
        lines += read_lines(None, max(values(calls, "input"), default=None), False)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
