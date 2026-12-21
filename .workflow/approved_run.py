#!/usr/bin/python3 -I
"""Run a script of the owner's only on a checkout that is what main merged, and after the owner saw what changed in it.

The owner's call, 2026-12-20 (DECISIONS.md "Delivery"; it replaces the call of 2026-11-23): `orchestrator/deploy/` and
`.workflow/agent_user.py` are guarded files (.github/guarded). A change to them merges on the reviewer's approve only
when the reviewer's guard check says that it weakens no guard; else it waits for the owner. The merge is the check. The
owner did not read the diff that this launcher printed (29 pull requests changed `install.py` in a month), so it
keeps only the stop that no merge check can give: a checkout that differs from what main merged. This file is guarded
too (it merges only when the reviewer's guard check says that the change weakens no guard): it is the one file that
runs root's code, and `install.py` cannot check itself.

The steps, each one before the run, each refusal with nothing run:

1. It fetches `origin` and refuses to run when HEAD is not `origin/main`, and when the fetch fails: it cannot show then
   that the checkout is main. The one line of the refusal names the command that fixes it (`git pull --ff-only`).
2. Each covered file must equal HEAD's copy in the checkout (an edit that is not committed is refused, not run).
3. It prints one line for each pull request that merged into main since the owner's last yes and changed a covered
   file: its number, its title and the lines changed in each covered file. The first yes (no record) prints each file
   and its line count. Then it asks one yes. `--diff` before the file, or `d` at the question, prints the full diff
   (the commits and the diff of each changed file since the last yes, the whole file when there is none). With no change
   since the last yes it runs with no question. A no runs nothing and records nothing.
4. Right before the run it reads each covered file again and compares its SHA-256 with the copy at HEAD: a file that
   changed meanwhile runs nothing.

    /usr/bin/python3 -I .workflow/approved_run.py [--diff] orchestrator/deploy/install.py -- [check | restart | unlock | set | profile | pause | resume | --config F]
    sudo /usr/bin/python3 -I .workflow/approved_run.py [--diff] .workflow/agent_user.py -- admin | check
    /usr/bin/python3 -I .workflow/approved_run.py [--diff] .workflow/agent_user.py -- models

The owner types these through `owlcode` (bin/owlcode, OWL-54): `owlcode install`, `check`, `restart`, `set`, `profile`, `pause`,
`resume`, `unlock`, `models` and `admin`.

The record of the yes is STATE, a JSON file that only root can write, outside the repository: for each guarded file the
commit that the owner approved and the date. The launcher refuses a STATE (or a folder of it) that another user owns or
that its group or other users can write: code that runs as the owner (a merged npm script, a test) could otherwise
write a yes. A yes from the owner's account (no sudo) writes STATE through `sudo`, with WRITE_STATE, a constant of this
process: never a script of the checkout.

The fetch runs as the owner of the checkout, never as root: under `sudo` the launcher drops to that user for the one
`git fetch`, because code that runs as the owner can write `.git/config`, and a program that the config names (an ssh
command, a credential helper) would run as root. What the fetch cannot give: `origin`'s URL is in that config too, so
the check shows that the checkout is the main of the remote that the config names, not that the config is honest.

What runs is what was shown. The diff and the line counts come from git's objects, so each covered file must be equal to
HEAD's copy in the checkout before them. Right before the run the launcher reads each covered file again and compares its
SHA-256 with the shown copy. The script runs from the checkout (its `__file__` finds its sibling files there);
`install.py` then reads `service.py` and `agent_user.py` from the checkout to copy them, which is why SCRIPTS gives it all
three to show and check. That last read is the owner's own checkout, closed to the agents (the owner's home is 700).

The printed text shows each control character and each invisible format character (an escape sequence, a carriage
return, a bidi override) as a visible escape: a pull request's title or a diff that moves the cursor could hide a line from the owner.

Standard library only; Python 3.9 (`/usr/bin/python3`) and newer.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import pwd
import re
import shlex
import stat
import subprocess
import sys
import unicodedata
from pathlib import Path
from collections.abc import Callable, Mapping, Sequence
from typing import Any, NamedTuple

REPO = Path(__file__).resolve().parent.parent


NAME_RULE = re.compile(r"[a-z]([a-z0-9-]{0,30}[a-z0-9])?")
NAME_RULE_TEXT = "lowercase letters and digits, dashes between them, a letter first, 32 characters at most"


def origin_name(checkout: Path) -> str:
    """The name of the repository that the `origin` URL of `checkout` names, or "" when there is none. It reads git's files
    and runs no git: as root, this launcher runs nothing of the owner's checkout (its config can name a program). It is
    agent_user.py's rule for the agents' user name, written again here: the launcher never imports the file it guards."""
    git_path = checkout / ".git"
    try:
        if git_path.is_file():  # a worktree: `.git` names its own folder, and that folder's `commondir` the shared one
            folder = Path(git_path.read_text().split("gitdir:", 1)[1].strip())
            folder = folder if folder.is_absolute() else checkout / folder
            common = folder / "commondir"
            git_path = folder / common.read_text().strip() if common.is_file() else folder
        config = (git_path / "config").read_text()
    except (OSError, IndexError):
        return ""
    section = re.search(r'^\s*\[remote "origin"\]\s*$(.*?)(?=^\s*\[|\Z)', config, re.M | re.S)
    url = re.search(r"^\s*url\s*=\s*(\S+)", section.group(1), re.M) if section else None
    if not url:
        return ""
    path = url.group(1).rstrip("/")
    path = path[:-len(".git")] if path.endswith(".git") else path
    return re.split(r"[/:]", path)[-1]


def state_path(environ: Mapping[str, str], checkout: Path) -> Path:
    """The record's file is `/var/db/NAME-approved-runs.json`. NAME is AGENT_USER (with sudo: `sudo AGENT_USER=NAME ...`),
    else the name of the repository that the checkout's `origin` names: agent_user.py's name for the agents' user."""
    name = environ.get("AGENT_USER") or origin_name(checkout)
    if not name:
        sys.exit("approved_run.py: no name for the record: the checkout has no `origin` remote; set AGENT_USER")
    if not NAME_RULE.fullmatch(name):  # agent_user.py's rule: a name that it refuses names no record
        sys.exit(f"approved_run.py: {name!r} cannot name the record: {NAME_RULE_TEXT}")
    return Path(f"/var/db/{name}-approved-runs.json")


STATE = state_path(os.environ, REPO)
ROOT_UID = 0
COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
MAIN = "main"  # the branch that the pull requests merge into; the checkout must be its `origin` copy
FETCH_SECONDS = 60
PULL_REQUEST = re.compile(r"Merge pull request #(\d+) from ")
TITLE_WIDTH = 90


class Script(NamedTuple):
    python: str  # the interpreter the script needs
    covers: tuple[str, ...]  # the files of the checkout that a run of the script reads: each one is shown and checked
    as_root: bool  # the script runs root's steps (sudo) itself


# The guarded files and how each script runs. A change to this list is the owner's, as this file is.
SCRIPTS: dict[str, Script] = {
    # install copies service.py and agent_user.py into root's installed folder: their diffs come with install's own
    "orchestrator/deploy/install.py": Script("/usr/local/bin/python3", ("orchestrator/deploy/install.py",
                                                                        "orchestrator/deploy/service.py",
                                                                        ".workflow/agent_user.py"), True),
    ".workflow/agent_user.py": Script("/usr/bin/python3", (".workflow/agent_user.py",), False),
}
GUARDED = tuple(sorted({path for script in SCRIPTS.values() for path in script.covers}))

# The root step that records a yes, run as `[sudo] /usr/bin/python3 -I -c WRITE_STATE PATH` with the JSON on its standard
# input. It writes a new file beside PATH and renames it over PATH: a reader sees the old file or the new one. A file that
# root makes in a folder gets that folder's group (BSD), so it needs no chown; mode 644 lets the owner read it.
WRITE_STATE = """\
import json, os, sys, tempfile
path = sys.argv[1]
text = sys.stdin.read()
json.loads(text)
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".approved-runs-")
with os.fdopen(fd, "w") as f:
    f.write(text)
os.chmod(tmp, 0o644)
os.replace(tmp, path)
"""


class Refused(Exception):
    """A step that cannot go on: the message says why and what to do. Nothing ran."""


def visible(data: bytes) -> str:
    """The text with each control character (tab and newline apart) and each invisible format character as an escape."""
    out = []
    for ch in data.decode("utf-8", errors="backslashreplace"):
        if ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cf", "Zl", "Zp"):
            out.append(ch)
        else:
            out.append(f"\\x{ord(ch):02x}" if ord(ch) < 0x100 else f"\\u{ord(ch):04x}")
    return "".join(out)


def fetch_identity(euid: int, uid: int, gid: int) -> dict[str, Any]:
    """The `subprocess.run` arguments that make git fetch as the owner of the checkout (uid and gid), when the launcher runs
    as root: a program that the checkout's config names would otherwise run as root. As any other user, none: that user
    owns the checkout, or can write nothing of the checkout's config that it could not use already."""
    return {"user": uid, "group": gid, "extra_groups": []} if euid == 0 and uid != 0 else {}


class Git:
    """git in the checkout, read-only (but the one fetch of `fetch`). As root (under sudo) git refuses a repository that another user owns, so the
    checkout is named safe for this one command. No program that the checkout's config or attributes name runs: no pager,
    no fsmonitor, no external diff, no textconv, and no `gpg.program` (`log.showSignature` would run it as root before
    the question). `--text` prints the lines of a file that an attribute marks binary (`-diff`), so an
    attribute cannot hide a diff."""

    def __init__(self, repo: Path) -> None:
        self.repo = repo

    def run(self, *args: str, ok: Sequence[int] = (0,)) -> tuple[int, bytes]:
        cmd = ["git", "-C", str(self.repo), "-c", f"safe.directory={self.repo}", "-c", "core.fsmonitor=false",
               "-c", "log.showSignature=false", "--no-pager", *args]
        done = subprocess.run(cmd, capture_output=True, check=False)
        if done.returncode not in ok:
            raise Refused(f"git {' '.join(args)} failed: {done.stderr.decode(errors='replace').strip()}")
        return done.returncode, done.stdout

    def out(self, *args: str) -> bytes:
        return self.run(*args)[1]

    def head(self) -> str:
        return self.out("rev-parse", "--verify", "HEAD^{commit}").decode().strip()

    def fetch(self) -> None:
        """Bring `origin/main` up to date, as the owner of the checkout (`fetch_identity`), with a clean environment, no
        prompt and no controlling terminal (a new session: a program that the config names cannot use the owner's sudo
        ticket, which sudo ties to the terminal). A fetch that fails, or takes over FETCH_SECONDS, refuses: no fetch shows no main."""
        info = os.stat(self.repo)
        try:
            home = pwd.getpwuid(info.st_uid).pw_dir
        except KeyError:
            home = os.environ.get("HOME", "/")
        env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": home, "GIT_TERMINAL_PROMPT": "0"}
        if os.environ.get("SSH_AUTH_SOCK"):
            env["SSH_AUTH_SOCK"] = os.environ["SSH_AUTH_SOCK"]
        cmd = ["git", "-C", str(self.repo), "-c", "core.fsmonitor=false", "-c", "gc.auto=0", "-c", "maintenance.auto=false",
               "--no-pager", "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "origin",
               f"+refs/heads/{MAIN}:refs/remotes/origin/{MAIN}"]
        why = "the launcher cannot show that this checkout is main, so nothing ran. Check the network, then run the command again"
        try:
            done = subprocess.run(cmd, capture_output=True, check=False, env=env, stdin=subprocess.DEVNULL,
                                  start_new_session=True, timeout=FETCH_SECONDS, **fetch_identity(os.geteuid(), info.st_uid, info.st_gid))
        except subprocess.TimeoutExpired:
            raise Refused(f"git fetch origin took over {FETCH_SECONDS} seconds: {why}") from None
        except OSError as e:
            raise Refused(f"cannot run git fetch origin ({e.strerror}): {why}") from None
        if done.returncode:
            error = done.stderr.decode(errors="replace").strip().splitlines()
            raise Refused(f"git fetch origin failed ({error[0] if error else 'no message'}): {why}")

    def on_main(self, head: str) -> None:
        """Refuse a HEAD that is not `origin/main`, as fetched just now."""
        self.fetch()
        main = self.out("rev-parse", "--verify", f"refs/remotes/origin/{MAIN}^{{commit}}").decode().strip()
        if main == head:
            return
        ahead, behind = (int(n) for n in self.out("rev-list", "--left-right", "--count", f"{head}...{main}").decode().split())
        where = shlex.quote(str(self.repo))
        if ahead == 0:
            fix = f"run `git -C {where} pull --ff-only`"
            what = f"is {behind} commit{'' if behind == 1 else 's'} behind origin/{MAIN} ({main[:7]})"
        else:
            fix = (f"keep them on a branch (`git -C {where} branch NAME`) or merge them through a pull request, then run "
                   f"`git -C {where} switch {MAIN} && git -C {where} reset --hard origin/{MAIN}`")
            what = (f"has {ahead} commit{'' if ahead == 1 else 's'} that origin/{MAIN} ({main[:7]}) lacks, "
                    f"so no pull request merged {'it' if ahead == 1 else 'them'}")
        raise Refused(f"HEAD ({head[:7]}) {what}: {fix}. Nothing ran")

    def blob(self, commit: str, path: str) -> bytes:
        return self.out("cat-file", "blob", f"{commit}:{path}")

    def has(self, commit: str) -> bool:
        return self.run("cat-file", "-e", f"{commit}^{{commit}}", ok=(0, 1, 128))[0] == 0

    def changed(self, old: str, new: str, path: str) -> bool:
        return self.run("diff", "--quiet", "--no-ext-diff", "--no-textconv", old, new, "--", path, ok=(0, 1))[0] == 1

    def count(self, old: str, new: str, path: str) -> int:
        return int(self.out("rev-list", "--count", f"{old}..{new}", "--", path).decode().strip())

    def log(self, old: str, new: str, path: str) -> bytes:
        return self.out("log", "--oneline", "--no-decorate", "--no-color", "--no-show-signature", f"{old}..{new}", "--", path)

    def first_parent(self, old: str, new: str, path: str) -> list[str]:
        """The commits of main's own line (a pull request's merge commit, or a commit pushed to main) since `old` that
        changed `path`, the oldest first."""
        text = self.out("rev-list", "--first-parent", "--reverse", f"{old}..{new}", "--", path).decode()
        return text.split()

    def order(self, new: str) -> dict[str, int]:
        """The place of each commit of main's own line, the oldest first."""
        return {commit: n for n, commit in enumerate(self.out("rev-list", "--first-parent", "--reverse", new).decode().split())}

    def describe(self, commit: str) -> tuple[list[str], str, str]:
        """The parents, the subject and the body of one commit. A pull request's merge commit holds its title in the body."""
        parents, subject, body = self.out("log", "-n", "1", "--no-show-signature", "--format=%P%x00%s%x00%b", commit).decode(
            errors="replace").split("\0", 2)
        return parents.split(), subject, body

    def lines_changed(self, commit: str, parents: list[str], paths: Sequence[str]) -> dict[str, tuple[int, int]]:
        """The lines that `commit` added and removed in each of `paths` against its first parent (the empty tree for a root
        commit). It counts the lines of `diff --text`, not `--numstat`: an attribute that marks a file binary (`-diff`)
        makes `--numstat` print no counts, as it makes a plain diff print no lines."""
        base = parents[0] if parents else self.out("hash-object", "-t", "tree", "/dev/null").decode().strip()
        found: dict[str, tuple[int, int]] = {}
        for path in paths:
            text = self.out("diff", "--no-color", "--no-ext-diff", "--no-textconv", "--text", "--unified=0", base, commit, "--", path)
            added = removed = 0
            in_hunk = False
            for line in text.decode(errors="replace").splitlines():
                if line.startswith("@@"):
                    in_hunk = True
                elif line.startswith("diff --git "):
                    in_hunk = False
                elif in_hunk and line.startswith("+"):
                    added += 1
                elif in_hunk and line.startswith("-"):
                    removed += 1
            found[path] = (added, removed)
        return found

    def diff(self, old: str, new: str, path: str) -> bytes:
        return self.out("diff", "--no-color", "--no-ext-diff", "--no-textconv", "--text", old, new, "--", path)


def only_root_writes(st: os.stat_result, uid: int) -> bool:
    return st.st_uid == uid and not st.st_mode & 0o022


def read_state(path: Path, uid: int = ROOT_UID) -> dict[str, dict[str, str]]:
    """The last yes of each file, from a file that only `uid` (root) can write; {} when there is none yet."""
    try:
        folder = os.stat(path.parent)
    except OSError:
        raise Refused(f"cannot read the folder {path.parent} of the record of your yes answers: nothing ran") from None
    if not stat.S_ISDIR(folder.st_mode) or not only_root_writes(folder, uid):
        raise Refused(f"{path.parent} must be a folder that only root can write (owner uid {folder.st_uid}, "
                      f"mode {stat.S_IMODE(folder.st_mode):o}): nothing ran")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise Refused(f"cannot open {path} without following a link ({e.strerror}): remove it with sudo rm, then run "
                      "the command again and read each whole file") from None
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or not only_root_writes(st, uid):
            raise Refused(f"{path} must be a file that only root can write (owner uid {st.st_uid}, mode "
                          f"{stat.S_IMODE(st.st_mode):o}): remove it with sudo rm, then run the command again and read "
                          "each whole file")
        text = f.read()
    try:
        state = json.loads(text)
        assert isinstance(state, dict)
        for name, entry in state.items():
            assert isinstance(name, str) and isinstance(entry, dict) and COMMIT.fullmatch(entry.get("commit", ""))
            assert isinstance(entry.get("date"), str)
    except (ValueError, AssertionError, TypeError):
        raise Refused(f"{path} is not a record of yes answers: remove it with sudo rm, then run the command again "
                      "and read each whole file") from None
    return state


def record_state(path: Path, state: dict[str, dict[str, str]], python: str = "/usr/bin/python3",
                 sudo: Sequence[str] | None = None) -> None:
    """Write the state as root: directly under sudo, else through `sudo` (one password prompt)."""
    prefix = list(sudo) if sudo is not None else ([] if os.geteuid() == 0 else ["sudo"])
    done = subprocess.run([*prefix, python, "-I", "-c", WRITE_STATE, str(path)],
                          input=json.dumps(state, indent=2, sort_keys=True) + "\n", text=True, check=False)
    if done.returncode:
        raise Refused(f"could not record your yes in {path}: nothing ran")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Change(NamedTuple):
    """A covered file that the owner has not said yes to at HEAD."""

    path: str
    kind: str  # "new": no yes recorded; "lost": the last yes names a commit that this clone lacks; "changed"
    last: str  # the commit of the last yes ("" for "new")
    date: str


def find_change(git: Git, head: str, path: str, entry: dict[str, str] | None) -> Change | None:
    """The covered file's change since the last yes, or None when it did not change."""
    if entry is None:
        return Change(path, "new", "", "")
    last, date = entry["commit"], entry["date"]
    if not git.has(last):
        return Change(path, "lost", last, date)
    if not git.changed(last, head, path):
        return None
    return Change(path, "changed", last, date)


def full_diff(git: Git, head: str, change: Change) -> bytes:
    """What the owner reads for `--diff` and for `d`: the commits and the diff since the last yes, the whole file when there
    is no yes that the diff can start from."""
    path, last, date = change.path, change.last, change.date
    if change.kind == "new":
        return f"{path}: no yes recorded yet: the whole file at HEAD ({head[:7]})\n".encode() + git.blob(head, path)
    if change.kind == "lost":
        return (f"{path}: your last yes ({last[:7]}, {date}) names a commit that this clone lacks: the whole file at "
                f"HEAD ({head[:7]})\n").encode() + git.blob(head, path)
    n = git.count(last, head, path)
    log = b"".join(b"  " + line + b"\n" for line in git.log(last, head, path).splitlines())
    return (f"{path}: {n} commit{'' if n == 1 else 's'} since your last yes ({last[:7]}, {date})\n".encode() + log
            + git.diff(last, head, path))


def title_of(subject: str, body: str) -> tuple[str, str]:
    """The label and the title of one commit of main: a pull request's merge commit gives `#N` and the first line of its
    body (GitHub's merge commit holds the title there), any other commit its short subject with no number."""
    found = PULL_REQUEST.match(subject)
    if not found:
        return "", subject
    first = next((line.strip() for line in body.splitlines() if line.strip()), "")
    return f"#{found.group(1)}", first or subject


def pull_request_lines(git: Git, head: str, changes: Sequence[Change]) -> list[str]:
    """One line for each commit of main's own line since the last yes that changed a covered file: the pull request's
    number, its title and the lines it added and removed in each covered file (`#154 OWL-238: the title (install.py +40
    -12, service.py +2 -0)`). A commit that no pull request made has its short hash in place of a number. The file
    count of a commit holds only the files whose last yes is older than the commit. The oldest comes first."""
    since: dict[str, set[str]] = {}  # the covered file -> the commits of main since its last yes that changed it
    lines: list[str] = []
    for change in changes:
        commits = git.first_parent(change.last, head, change.path)
        if commits:
            since[change.path] = set(commits)
        else:
            lines.append(f"{change.path}: changed since your last yes ({change.last[:7]}, {change.date}) with no commit of "
                         f"main's own line: `d` shows the diff")
    if since:
        order = git.order(head)
        for commit in sorted({c for commits in since.values() for c in commits}, key=lambda c: order.get(c, len(order))):
            parents, subject, body = git.describe(commit)
            label, title = title_of(subject, body)
            counts = git.lines_changed(commit, parents, [path for path in since if commit in since[path]])
            files = ", ".join(f"{path.rsplit('/', 1)[-1]} +{add} -{gone}" for path, (add, gone) in sorted(counts.items()))
            title = title if len(title) <= TITLE_WIDTH else title[:TITLE_WIDTH - 3] + "..."
            lines.append(f"{label or commit[:7]} {title} ({files})")
    return lines


def summary(git: Git, head: str, changes: Sequence[Change]) -> list[str]:
    """What the owner reads before the question, one line for each pull request. A file with no yes to start from has one
    line with its size."""
    lines = []
    for change in changes:
        if change.kind != "changed":
            why = ("no yes recorded yet" if change.kind == "new"
                   else f"your last yes ({change.last[:7]}, {change.date}) names a commit that this clone lacks")
            size = len(git.blob(head, change.path).splitlines())
            lines.append(f"{change.path}: {why}: {size} lines at HEAD ({head[:7]})")
    merged = pull_request_lines(git, head, [c for c in changes if c.kind == "changed"])
    if merged:
        lines.append(f"HEAD ({head[:7]}) is origin/{MAIN}. Merged into {MAIN} since your last yes, one line for each pull request:")
        lines.extend(merged)
    return [visible(line.encode()) for line in lines]


def full_text(git: Git, head: str, changes: Sequence[Change]) -> list[str]:
    return [visible(full_diff(git, head, change)).rstrip("\n") for change in changes]


def ask_terminal(prompt: str) -> str:
    if not sys.stdin.isatty():
        raise Refused("a guarded file changed since your last yes: run the command at a terminal, read what changed and "
                      "answer: nothing ran")
    return input(prompt)


def main(argv: Sequence[str], repo: Path = REPO, state_path: Path = STATE, uid: int = ROOT_UID,
         ask: Callable[[str], str] = ask_terminal, out: Callable[[str], None] = print,
         record: Callable[[Path, dict[str, dict[str, str]]], None] = record_state,
         execv: Callable[[str, list[str]], None] = os.execv, today: str | None = None) -> int:
    usage = f"usage: approved_run.py [--diff] FILE [-- ARGS...], FILE one of: {', '.join(SCRIPTS)}"
    argv = list(argv)
    show_diff = bool(argv) and argv[0] == "--diff"
    if show_diff:
        argv.pop(0)
    if not argv or argv[0] not in SCRIPTS or (len(argv) > 1 and argv[1] != "--"):
        out(usage)
        return 2
    name, args = argv[0], list(argv[2:])
    script = SCRIPTS[name]
    try:
        git = Git(repo)
        head = git.head()
        git.on_main(head)
        shown = {}
        for path in script.covers:
            blob = git.blob(head, path)
            if (repo / path).read_bytes() != blob:
                raise Refused(f"{path} differs from HEAD ({head[:7]}): commit it or restore it. Only committed code is "
                              "shown and run: nothing ran")
            shown[path] = digest(blob)
        state = read_state(state_path, uid)
        changes = [c for c in (find_change(git, head, path, state.get(path)) for path in script.covers) if c]
        if changes:
            for text in (full_text(git, head, changes) if show_diff else summary(git, head, changes)):
                out(text)
            if not show_diff:
                out("Type d at the question for the full diff.")
            as_root = script.as_root or os.geteuid() == 0
            prompt = f"Run this version{' as root' if as_root else ''}? [y/N] "
            answer = ask(prompt).strip().lower()
            while answer in ("d", "diff"):
                if not show_diff:
                    show_diff = True
                    for text in full_text(git, head, changes):
                        out(text)
                answer = ask(prompt).strip().lower()
            if answer not in ("y", "yes"):
                out("No: nothing ran, and your last yes stays as it was.")
                return 1
            date = today or datetime.date.today().isoformat()
            record(state_path, {**state, **{path: {"commit": head, "date": date} for path in script.covers}})
        for path in script.covers:  # right before the run: the bytes on disk are the bytes shown
            if digest((repo / path).read_bytes()) != shown[path]:
                raise Refused(f"{path} changed after its diff was shown: nothing ran. Run the command again")
    except Refused as e:
        out(str(e))
        return 1
    sys.stdout.flush()
    try:
        execv(script.python, [script.python, "-I", str(repo / name), *args])
    except OSError as e:
        out(f"cannot run {script.python} ({e.strerror}): {name} needs it")
        return 1
    return 0  # only a test's execv returns


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
