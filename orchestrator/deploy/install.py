#!/usr/local/bin/python3
"""Install the orchestrator as a service. The owner runs it from the owner's account, with sudo.

The owner's calls, 2026-11-09 (DECISIONS.md "Our own orchestrator ..."): `orchestrator/` merges on the verdict, so the owner's
check is this install and, since 2026-12-20 (OWL-242), the reviewer's guard check at the merge: this folder is guarded
(.github/guarded). This file cannot check itself (a changed copy could skip its own diff), so the owner
runs it through the launcher `.workflow/approved_run.py`: it refuses a checkout that is not `origin/main`, prints one line
for each pull request that changed this file, `service.py` or `agent_user.py` since the owner's last yes and asks one yes first. Step (1) below stays: it shows
the commits of `orchestrator.py` and the other installed files too. The service runs a copy owned by root that the agents' user can read but not write,
never the checkout, from a plist owned by root. Never a plist in that user's home: the agents could edit it, and so point
the service at other code.

The service is a LaunchAgent (`/Library/LaunchAgents/LABEL.plist`) loaded into the agents' user domain, `user/UID`, with
`LimitLoadToSessionType` Background (the owner's call, 2026-11-18). macOS keeps a keychain's unlocked state per
security session. A LaunchDaemon (the system domain, with `UserName`) is in a session that no unlock reaches: the first
install's service waited for the keychain with no end (measured 2026-11-18). Without that session type, `launchctl bootstrap
user/UID` refuses the plist (`5: Input/output error`): the agents' user has no GUI session. The user domain exists with no
login, and root's `launchctl bootstrap user/UID PLIST` loads and starts the job in it with no login (measured 2026-11-27 on
macOS 27.2.1, on a hidden Standard user that never logged in; this replaces the note of 2026-11-19 that the domain exists
only after the first SSH login). With no bootstrap, launchd loads the job into the domain at the user's first SSH login
after a restart. Each SSH login (a herdr pane) has a security session of its own, so the password typed in a pane does not
reach the service (measured 2026-11-19 with `launchctl procinfo`). `unlock` (`owlcode unlock`, from the
owner's account after each restart) runs `security unlock-keychain` through `launchctl asuser UID`, in the domain's own
session. A job that root bootstrapped read its keychain item in every lock state, with no unlock (measured 2026-11-27); an
`asuser` session follows its own locks and unlocks. Whether the job reads it after a restart with no unlock is not measured
yet, so the service still waits on `keychain_check`, and `owlcode up` is the step after a restart (`owlcode unlock` is its first step).

The orchestrator's own user (`owlcode admin --orchestrator NAME`, `orchestrator_user`) has no SSH login on purpose, so no
login loads the job there after a restart. For that user, `install` and `restart` also write the boot job: a root
LaunchDaemon `/Library/LaunchDaemons/LABEL.boot.plist` (label `LABEL.boot`, RunAtLoad, no KeepAlive, `boot_plist_for`).
At each start of the Mac it runs one `launchctl bootstrap user/UID /Library/LaunchAgents/LABEL.plist`, or `launchctl
kickstart` when the job is loaded already. It never runs the orchestrator in the system domain. For the agents' user of an
older setup, which has an SSH login, there is no boot job: `install` removes one that is left.

The steps: (0) show the changes to the installed config as one diff: the retired keys that go (`RETIRED`), the values that the example owns (`EXAMPLE_VALUES`: `stop_patterns` and `decide_prompt` of each harness) and the keys that
the example has and the config lacks, (1) print the commits under
the installed files since the installed version (when that version is no commit of the checkout: the diff of each
installed file against the checkout's), (2) check the Python, (3) copy the new files to a staging folder and run
one `--once --dry-run` round of the installed code on the installed config and one of the new code on a staged copy of the
config that holds the changes (the installed code calls a new key unknown), side by side, (4) ask for one yes,
(5) after the yes write the changes to the installed config, swap the staging folder in, record the commit, write the
newsyslog entry and the LaunchAgent, remove the LaunchDaemon of an older install, load the agent again, and, for the
orchestrator's own user, write and load the boot job (else remove a boot job that is left). A no, or a
failed round, leaves the installed config as it was.

The log: launchd opens `StandardOutPath` once, at the start, and macOS's newsyslog renames a log and makes a new
one (no copytruncate). So service.py and orchestrator.py write the log themselves (`--log`), each line with the file opened
again, and launchd's own output (what a start that stops prints) goes to a second file, `crash_log`. The newsyslog entry
(`/etc/newsyslog.d/LABEL.conf`, root's) rotates both by size with the flag N (no signal: no process needs one).

Each team's Linear key: `agent_user.py run` gives the process LINEAR_API_KEY only. A team that names another
variable in `linear_key_env` (a team in another Linear workspace) gets its key in a second step: the plist and
`as_agent` run `service.py --env-from VAR=LOOKUP` inside `agent_user.py run`, where LOOKUP is the config's `keychain_check`
with the item of that variable (`key_item`: ABC_LINEAR_API_KEY is the item `abc-linear-key`). With no such team the plist
is as it was. `check` shows the orchestrator's `keys:` line of each team, and a line for the plist's lookup of each key.

The settings are the `[service]` table of the orchestrator's config file, outside the repository (the owner copies
`orchestrator.example.toml` there once). Standard library only; Python 3.11 or newer (tomllib).

    owlcode install [--config /usr/local/etc/orchestrator.toml]
    owlcode check     # the installed copy's `orchestrator.py --check`, then the install's own properties, then each
                      # product's agents' user: it exists, its home is mode 700, it holds no other team's clone, and
                      # each profile's key_check of the cells passes as that user; then, when the service's user is the
                      # one that `owlcode admin --orchestrator` made, that it holds no harness, clone, Paseo daemon or SSH login
    owlcode set KEY=VALUE ...   # a top-level key, checked on a copy (preflight, dry round), then a restart
    owlcode profile [NAME]   # the profiles with models and prices; the one you pick goes to `inference_profile`, as `set` does it
    owlcode pause     # no new starts until `owlcode resume`
    owlcode resume    # end the pause
    owlcode restart   # one dry round on the config as it is, then a restart of the service, then `check`
    owlcode up        # after a restart of the Mac: the service's unlock, each project's daemon, the unlock in your session, `check`
    owlcode login-start on|off   # a LaunchAgent in your home that opens a window with `owlcode up` at each login (OWL-220; no sudo)

Each owlcode command (bin/owlcode) runs `/usr/bin/python3 -I .workflow/approved_run.py orchestrator/deploy/install.py -- [install | check | restart | unlock | up | login-start on|off | set | profile | pause | resume]`,
which runs `/usr/local/bin/python3 -I orchestrator/deploy/install.py ...` after the yes.
"""

from __future__ import annotations

import argparse
import difflib
import fnmatch
import grp
import json
import os
import plistlib
import pwd
import re
import shlex
import subprocess
import sys
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# What the service runs, as paths in the checkout -> paths in the installed folder.
FILES = {
    "orchestrator/orchestrator.py": "orchestrator.py",
    "orchestrator/hosts.py": "hosts.py",  # orchestrator.py loads it from its own folder only (`sibling`)
    "orchestrator/model-catalog.json": "model-catalog.json",
    "orchestrator/deploy/service.py": "service.py",
    ".github/linear.py": ".github/linear.py",  # the config's `linear.script` is ".github/linear.py", from the installed folder
    ".workflow/agent_user.py": "agent_user.py",  # `run`: the Linear key from the keychain, bin/gh (GH_SHIM) first on PATH
}
# The installed copy's own gh shim, root's: `agent_user.py run` puts the `bin` beside it first on PATH, so the
# service's gh runs the installed agent_user.py, never the agent's ~/.local/bin/gh. `${0%/*}` is the shim's own folder (the
# kernel passes a script's full path), so the staged copy's dry round runs the staged agent_user.py.
GH_SHIM = '#!/bin/sh\nexec /usr/bin/python3 -I "${0%/*}/../agent_user.py" gh "$@"\n'
# The local review's model and effort level of each `[profiles.NAME]` table, as `.workflow/agent_user.py` reads them:
# that script builds LOCAL_REVIEW_COMMAND and runs on Python 3.9, which reads no TOML. `install` and `restart` write the file
# beside the installed copy, root's. The settings' one place is the config. Each profile's entry also lists the profiles that
# its cells run on, itself first (`cells`): `paseo-daemon` gives Paseo's daemon the keys of each.
REVIEW_FILE = "local-review.json"
# The config's `inference_profile`, for the same script: the service starts Paseo's daemon through `agent_user.py
# paseo-daemon`, which takes the profile from this file, and `install` and `restart` write it beside REVIEW_FILE.
PROFILE_FILE = "inference-profile.json"
# The orchestrator's own GitHub App (OWL-70): `[service] app_client_id`, `app_key_item` and each product's repository, for
# the installed `agent_user.py gh` (Python 3.9 reads no TOML). `install` and `restart` write it beside REVIEW_FILE.
APP_FILE = "service-app.json"
CELLS = ("neither", "intricate", "judgment", "both")  # the cells of each [profiles.NAME] table (the orchestrator's CELLS)
REVIEW_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:@-]{0,63}")  # as the orchestrator's SETTING_SHAPE: it reaches a shell command
PYTHON_CHECK = ("import sys, urllib.error, urllib.request\n"
                "assert sys.version_info >= (3, 11), sys.version\n"
                "try:\n    urllib.request.urlopen('https://api.linear.app/graphql', timeout=15)\n"
                "except urllib.error.HTTPError:\n    pass  # an answer: the TLS handshake passed\n")


# The root step that gives a file to a user, run as `sudo /usr/bin/python3 -I -c GIVE_FILE PATH USER`. It
# opens each folder of PATH from `/` without following a link (`O_NOFOLLOW | O_DIRECTORY`, each one relative to the one
# before), so a symlink in any folder of the path is refused, not only one at the end: the agents' user owns `~/Library` and
# can swap it for a link to another folder. It opens the log the same way, checks the open descriptor (a regular file with one
# link) and changes that descriptor's owner: the check and the change are on the same file, so a swap of the path in between
# changes nothing. A file with one link has no other name, so it cannot be a root file that the agents' user linked. It prints
# `missing`, `refused: WHY` or `done`.
GIVE_FILE = """\
import os, pwd, stat, sys
path, user = sys.argv[1:3]
parts = [p for p in path.split("/") if p]
if not path.startswith("/") or not parts:
    sys.exit(print("refused: the path is not absolute"))
fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)  # the process ends at once, so no descriptor is closed by hand
for part in parts[:-1]:
    try:
        fd = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=fd)
    except FileNotFoundError:
        sys.exit(print("missing"))
    except OSError as e:
        sys.exit(print("refused: a folder of the path is a link or not a folder (" + e.strerror + ")"))
try:
    log = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
except FileNotFoundError:
    sys.exit(print("missing"))
except OSError as e:
    sys.exit(print("refused: cannot open it without following a link (" + e.strerror + ")"))
st = os.fstat(log)
if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
    sys.exit(print("refused: not a regular file with one link"))
os.fchown(log, pwd.getpwnam(user).pw_uid, -1)
print("done")
"""


class Refused(Exception):
    """A step that cannot go on: the message says why and what to do."""


@dataclass(frozen=True)
class ProjectUser:
    """A product and the agents' user where its sessions run (OWL-62, design b2: one user for each project): the
    `agent_user` of its table, else `[service] user`."""

    team: str
    repo: str
    user: str
    run_cwd: str = ""  # where the product's sessions open: the folder is in `user`'s home, which the service's user cannot read


@dataclass(frozen=True)
class Service:
    user: str
    install_dir: Path
    python: Path
    label: str
    log_file: Path
    keychain_check: str
    config: Path
    keys: tuple[str, ...] = ()  # the variable of each team's Linear key besides LINEAR_API_KEY, in the config's order
    projects: tuple[ProjectUser, ...] = ()  # each product and its agents' user, the first product first
    clone: str = ""  # `[service] clone`: the clone of the loop's repository that `--check` fetches, the one clone that user may hold
    app_client_id: str = ""  # [service] app_client_id: the orchestrator's own GitHub App (OWL-70); "" when none is set
    notify_command: str = ""  # the config's top-level `notify_command`; service.py gets it as `--notify` (OWL-213); "" when none is set

    @property
    def stage(self) -> Path:
        return self.install_dir.with_name(self.install_dir.name + ".new")

    @property
    def old(self) -> Path:
        return self.install_dir.with_name(self.install_dir.name + ".old")

    @property
    def plist(self) -> Path:
        return Path("/Library/LaunchAgents") / f"{self.label}.plist"

    @property
    def daemon_plist(self) -> Path:
        """The LaunchDaemon of an older install, which ran in a session that no unlock reaches: the install removes it, and `check` fails while it is there.
        Its label is LABEL itself, so it is never the boot job (`boot_label`, `boot_plist`)."""
        return Path("/Library/LaunchDaemons") / f"{self.label}.plist"

    @property
    def boot_label(self) -> str:
        """The boot job's label: a label of its own, so the line on an older install's LaunchDaemon never reads it."""
        return f"{self.label}.boot"

    @property
    def boot_plist(self) -> Path:
        """The boot job of the orchestrator's own user: a root LaunchDaemon that only loads the LaunchAgent into
        `user/UID` at each start of the Mac (`boot_plist_for`)."""
        return Path("/Library/LaunchDaemons") / f"{self.boot_label}.plist"

    @property
    def crash_log(self) -> Path:
        """launchd's own output beside the log: what a start that stops prints (a config error, a traceback), as
        `orchestrator.crash.log`."""
        return self.log_file.with_name(f"{self.log_file.stem}.crash{self.log_file.suffix}")

    @property
    def rotation(self) -> Path:
        return Path("/etc/newsyslog.d") / f"{self.label}.conf"


DEFAULT_KEY_VARIABLE = "LINEAR_API_KEY"  # orchestrator.py DEFAULT_LINEAR_KEY_ENV: the key that `agent_user.py run` gives every process
KEY_VARIABLE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")


def team_keys(data: dict[str, Any], config: Path | None = None) -> list[tuple[str, str]]:
    """The (team, variable) of each team's Linear key: the config's own team first, then each `[[product]]`; a team
    with no `linear_key_env` has LINEAR_API_KEY. The same reading as `orchestrator.py` `load_config`."""
    first = data.get("linear")
    linear: dict[str, Any] = first if isinstance(first, dict) else {}
    tables: list[tuple[str, dict[str, Any]]] = [(str(linear.get("team") or "the first team"), linear)]
    tables += [(str(t.get("team") or "?"), t) for t in data.get("product") or [] if isinstance(t, dict)]
    out = []
    for team, table in tables:
        var = table.get("linear_key_env", DEFAULT_KEY_VARIABLE)
        if not isinstance(var, str) or not KEY_VARIABLE.fullmatch(var):
            raise Refused(f"{config or 'the config'}: team {team}: linear_key_env must be the name of an environment variable "
                          "(capital letters, digits and _, a letter first)")
        out.append((team, var))
    return out


USER_NAME = re.compile(r"[a-z]([a-z0-9-]{0,30}[a-z0-9])?")  # a macOS short name, as bin/owlcode USER_RULE


def project_users(data: dict[str, Any], config: Path) -> tuple[ProjectUser, ...]:
    """Each product of the config and its agents' user: the first product (`[linear] team`, `[github] repo` and the
    top-level `agent_user` and `paseo_port`), then each `[[product]]` table with its own. A product with no `agent_user`
    has `[service] user`. `agent_user.py admin` and `paseo-daemon` use these keys; the orchestrator reads only `agent_user` (key checks, and the `~` refusal that this function applies too).
    Two users whose daemons take one port are refused: the second daemon could not listen."""
    service = (data.get("service") or {}).get("user", "")
    linear, github = data.get("linear") or {}, data.get("github") or {}
    tables = [(linear.get("team"), github.get("repo"), data)]
    tables += [(t.get("team"), t.get("repo"), t) for t in data.get("product") or [] if isinstance(t, dict)]
    out: list[ProjectUser] = []
    ports: dict[int, str] = {}
    for team, repo, table in tables:
        if not isinstance(team, str) or not team or not isinstance(repo, str) or not repo:
            continue
        user = table.get("agent_user", service)
        if not isinstance(user, str) or not USER_NAME.fullmatch(user):
            raise Refused(f"{config}: the agent_user of team {team} must be a user name of a lowercase letter, digits and dashes")
        port = table.get("paseo_port")
        if port is not None:
            if not isinstance(port, int) or isinstance(port, bool) or not 1024 <= port <= 65535:
                raise Refused(f"{config}: the paseo_port of team {team} must be a whole number from 1024 to 65535")
            if ports.setdefault(port, user) != user:
                raise Refused(f"{config}: team {team} gives the user {user} the paseo_port {port} of the user {ports[port]}: "
                              "each user's daemon needs a port of its own")
        folder = str(table.get("run_cwd") or "")
        if user != service and folder.startswith("~"):  # OWL-90: the same refusal as the service's config load
            raise Refused(f"{config}: {team}: run_cwd {folder} starts with ~, which the service expands in its own home, not in "
                          f"{user}'s: write the full path of the clone in the home of {user}")
        out.append(ProjectUser(team, repo, user, folder))
    return tuple(out)


def key_item(variable: str) -> str:
    """The keychain item of a team's key (agent_user.py KEYS): the variable in lower case with dashes, and `-api-key` as `-key`:
    LINEAR_API_KEY is `linear-key` and ABC_LINEAR_API_KEY is `abc-linear-key`."""
    return variable.lower().replace("_", "-").replace("-api-key", "-key")


def key_lookup(svc: Service, variable: str) -> list[str]:
    """The keychain command that prints a team's key: the `keychain_check` of the config with that key's item in place of the
    first one, so the account, the keychain and the item prefix are the config's own (`-w` is there: `load_service`)."""
    words = shlex.split(svc.keychain_check)
    if "find-generic-password" not in words or "-s" not in words[:-1]:
        raise Refused(f"{svc.config}: [service] keychain_check must be a `security find-generic-password ... -s ITEM -w KEYCHAIN` line, "
                      f"so that the key {variable} has a lookup of its own")
    at = words.index("-s") + 1
    return [*words[:at], f"{words[at].rsplit('.', 1)[0]}.{key_item(variable)}", *words[at + 1:]]


def key_args(svc: Service) -> list[str]:
    """`service.py`'s `--env-from` options: one lookup for each team key besides LINEAR_API_KEY."""
    return [arg for var in svc.keys for arg in ("--env-from", f"{var}={shlex.join(key_lookup(svc, var))}")]


def with_keys(svc: Service, folder: Path, command: list[str], log: Path | None = None) -> list[str]:
    """`command`, run by `service.py` with each extra team key in its environment. It stands inside `agent_user.py run`, which
    clears the key variables of its caller. With no extra key the command is as it was."""
    if not svc.keys:
        return command
    return ["/usr/bin/python3", "-I", str(folder / "service.py"), *(["--log", str(log)] if log else []), *key_args(svc), "--", *command]


def load_service(config: Path) -> Service:
    try:
        data = tomllib.loads(config.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise Refused(f"cannot read {config} ({e}): copy orchestrator/orchestrator.example.toml there with sudo, then edit it") from None
    table = data.get("service") or {}
    missing = [k for k in ("user", "install_dir", "python", "label", "log_file", "keychain_check") if not table.get(k)]
    if missing:
        raise Refused(f"{config}: [service] needs {', '.join(missing)} (orchestrator.example.toml has them)")
    words = shlex.split(str(table["keychain_check"]))
    if "find-generic-password" in words and "-w" not in words:
        raise Refused(f"{config}: [service] keychain_check needs -w: without it a locked keychain passes the check, and the "
                      "service restarts every 30 s (orchestrator.example.toml has the line)")
    keys = tuple(dict.fromkeys(var for _, var in team_keys(data, config) if var != DEFAULT_KEY_VARIABLE))
    return Service(str(table["user"]), Path(table["install_dir"]), Path(table["python"]), str(table["label"]),
                   Path(table["log_file"]), str(table["keychain_check"]), config, keys, project_users(data, config),
                   str(table.get("clone") or ""),
                   str(table.get("app_client_id") or ""), str(data.get("notify_command") or ""))


Run = Callable[..., "subprocess.CompletedProcess[str]"]


def run_cmd(cmd: Sequence[str], stdin: str | bytes | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Run `cmd` here, in the owner's terminal. Never a new session: sudo keeps the owner's credential for each terminal,
    so a call in a new session cannot use it (OWL-117). `asks_nothing` takes the terminal from the command under sudo."""
    data = stdin.encode() if isinstance(stdin, str) else stdin
    done = subprocess.run(list(cmd), input=data, cwd=cwd, capture_output=True, check=False)
    return subprocess.CompletedProcess(done.args, done.returncode, done.stdout.decode(errors="replace"),
                                       done.stderr.decode(errors="replace"))


def must(run: Run, cmd: Sequence[str], **kw: Any) -> str:
    done = run(cmd, **kw)
    if done.returncode != 0:
        raise Refused(f"{shlex.join(cmd)} failed: {(done.stderr or done.stdout).strip()[:300]}")
    return str(done.stdout)


# The orchestrator's Python runs with -I: without it, Python adds the agents' user's own site-packages folder to sys.path and
# runs each .pth file there at start, so the agents could put code into the service, which holds the Linear key.
# -I also ignores PYTHONUNBUFFERED, so -u keeps the log lines prompt.


def as_agent(svc: Service, folder: Path, *args: str, config: Path | None = None, no_unlock: bool = False) -> list[str]:
    """A command as the agents' user, in `folder`, through that folder's `agent_user.py run` (its Linear key, its own gh shim),
    on `config` (the installed one by default). `no_unlock` adds the flag that makes `run` refuse on a locked keychain in
    place of the unlock's password prompt (OWL-118)."""
    inner = [str(svc.python), "-I", "-u", str(folder / "orchestrator.py"), "--config", str(config or svc.config), *args]
    if args != ("--preflight",):  # the offline preflight needs no Linear key or installed local review settings
        inner = ["/usr/bin/python3", "-I", str(folder / "agent_user.py"), "run",
                 *(["--no-unlock"] if no_unlock else []), "--", *with_keys(svc, folder, inner)]
    return ["sudo", "-u", svc.user, "-H", "/bin/sh", "-c", f"cd {shlex.quote(str(folder))} && exec {shlex.join(inner)}"]


# sudo keeps the caller's working folder, and the agents' user cannot read the owner's checkout: the shell would print
# "getcwd: cannot access parent directories" for each command. Each command of that user starts in `/`.
AGENT_CWD = Path("/")


def account_groups() -> tuple[str, list[str]]:
    """The name of the account that runs this process and the names of its groups: read in-process, so no `sudo` runs.
    `os.getgrouplist` has no limit of 16 groups, as `os.getgroups` has (OWL-218)."""
    entry = pwd.getpwuid(os.getuid())
    names: list[str] = []
    for gid in os.getgrouplist(entry.pw_name, entry.pw_gid):
        try:
            names.append(grp.getgrgid(gid).gr_name)
        except KeyError:
            pass
    return entry.pw_name, names


def not_admin_line(account: Callable[[], tuple[str, list[str]]]) -> str:
    """`owlcode up` needs sudo. For an account outside `admin` (the agents' account, which the phone reaches) this is
    the line that stops it before any `sudo` call: the command would wait with no output. "" for an admin (OWL-218)."""
    name, groups = account()
    if "admin" in groups:
        return ""
    return f"owlcode up: {name} is not an admin, and owlcode up needs sudo: run it in your own account, at the Mac"


def require_owner(svc: Service, run: Run) -> None:
    """Refuse to run as the agents' user or as a user that is not an admin: sudo then fails with a message that hides the cause."""
    who = run(["id", "-un"], cwd=AGENT_CWD).stdout.strip()
    groups = run(["id", "-Gn"], cwd=AGENT_CWD).stdout.split()
    if who == svc.user or "admin" not in groups:
        raise Refused(f"run this from your own admin account (not '{who or 'unknown'}'), in a clean checkout of main")


# The rotation: each file rotates at LOG_ROTATE_KB, and LOG_KEEP old files stay beside it, so the log takes at most
# (LOG_KEEP + 1) x LOG_ROTATE_KB plus what it grows between two newsyslog runs (launchd runs newsyslog once an hour).
LOG_ROTATE_KB = 1024
LOG_KEEP = 5


def rotation_for(svc: Service) -> str:
    """The newsyslog entry: owner the agents' user (it appends to the new file), mode 640, rotated by size, the flag N."""
    return "".join(f"{path}\t{svc.user}:\t640\t{LOG_KEEP}\t{LOG_ROTATE_KB}\t*\tN\n" for path in (svc.log_file, svc.crash_log))


# The waiting line's reason: only an unlock in the domain's own session reaches the service, and a pane has a
# session of its own after a restart.
WHY = ("the agent's keychain is locked in the service's session: from your account, run `owlcode up` "
       "(an unlock in a pane on the machine {user} does not reach the service)")


def plist_for(svc: Service) -> bytes:
    """The LaunchAgent: root's file, loaded into the agents' user domain (it runs as that user), in the Background session
    type, restarted whenever it ends. service.py and orchestrator.py append their lines to the log file themselves
    (`--log`); launchd's own output goes to the crash log."""
    service = ["/usr/bin/python3", "-I", str(svc.install_dir / "service.py"), "--period", "60", "--user", svc.user,
               "--why", WHY.format(user=svc.user), *(["--notify", svc.notify_command] if svc.notify_command else []),
               "--log", str(svc.log_file), "--check", svc.keychain_check, "--",
               "/usr/bin/python3", "-I", str(svc.install_dir / "agent_user.py"), "run", "--",
               *with_keys(svc, svc.install_dir, [str(svc.python), "-I", "-u", str(svc.install_dir / "orchestrator.py"),
                                                 "--config", str(svc.config), "--log", str(svc.log_file)], svc.log_file)]
    return plistlib.dumps({
        "Label": svc.label, "LimitLoadToSessionType": "Background", "ProgramArguments": service,
        "WorkingDirectory": str(svc.install_dir), "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30, "ProcessType": "Background",
        "StandardOutPath": str(svc.crash_log), "StandardErrorPath": str(svc.crash_log),
        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1", "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
    })


def boot_command(svc: Service, uid: str) -> str:
    """The boot job's one shell command: `kickstart` when the LaunchAgent is loaded in `user/UID` already, else
    `bootstrap` of the root plist into that domain. It runs as root in the system domain, and runs no orchestrator there."""
    job = shlex.quote(f"user/{uid}/{svc.label}")
    return (f"if /bin/launchctl print {job} >/dev/null 2>&1; then exec /bin/launchctl kickstart {job}; fi; "
            f"exec /bin/launchctl bootstrap {shlex.quote(f'user/{uid}')} {shlex.quote(str(svc.plist))}")


def boot_plist_for(svc: Service, uid: str) -> bytes:
    """The boot job of the orchestrator's own user, which has no SSH login: a root LaunchDaemon that runs once at each
    start of the Mac (RunAtLoad, no KeepAlive) and loads the LaunchAgent into `user/UID` (measured 2026-11-27: the domain
    exists with no login, and root's bootstrap starts the job there)."""
    return plistlib.dumps({
        "Label": svc.boot_label, "ProgramArguments": ["/bin/sh", "-c", boot_command(svc, uid)], "RunAtLoad": True,
    })


def write_root_file(run: Run, path: Path, content: str | bytes) -> None:
    """A file of root's, mode 644."""
    must(run, ["sudo", "tee", str(path)], stdin=content)
    must(run, ["sudo", "chown", "root:wheel", str(path)])
    must(run, ["sudo", "chmod", "644", str(path)])


def load_boot_job(svc: Service, run: Run, uid: str) -> None:
    """Write the boot job and load it into the system domain. Its first run is at the load (RunAtLoad): it finds the
    LaunchAgent loaded, or loads it."""
    write_root_file(run, svc.boot_plist, boot_plist_for(svc, uid))
    run(["sudo", "launchctl", "bootout", f"system/{svc.boot_label}"])  # not loaded yet on a first install: no error
    must(run, ["sudo", "launchctl", "bootstrap", "system", str(svc.boot_plist)])


def remove_boot_job(svc: Service, run: Run) -> None:
    """A boot job that is left from a time when `[service] user` was the orchestrator's own user: it would load the
    LaunchAgent into that user's domain at the next start of the Mac."""
    run(["sudo", "launchctl", "bootout", f"system/{svc.boot_label}"])  # not loaded: an error that changes nothing
    must(run, ["sudo", "rm", "-f", str(svc.boot_plist)])


TABLE_LINE = re.compile(r"^\[\[?([^\[\]]+)\]\]?\s*(#.*)?$")  # `[[product]]` ends a table too: a key added to the table before it must not land in it
KEY_LINE = re.compile(r"^([A-Za-z0-9_-]+)\s*=")


def example_blocks(text: str) -> dict[str, dict[str, list[str]]]:
    """The example's keys by table ("" is the top of the file): the comment lines of column 0 right above a key (no blank
    line between), the key's own line, and the comment lines under it that start with a space (the example's habit: a
    comment goes on the key's line and goes on below it, indented). `_own_lines` gives a block without its first lines."""
    tables: dict[str, dict[str, list[str]]] = {"": {}}
    table, last = "", None
    above: list[str] = []
    for line in text.splitlines():
        if header := TABLE_LINE.match(line):
            table, last, above = header.group(1).strip(), None, []
            tables.setdefault(table, {})
        elif key := KEY_LINE.match(line):
            last = tables[table].setdefault(key.group(1), [])
            last += above + [line]
            above = []
        elif last is not None and re.match(r"^\s+#", line):
            last.append(line)
        elif line.startswith("#"):
            last, above = None, above + [line]
        else:
            last, above = None, []
    return tables


def _own_lines(block: list[str]) -> list[str]:
    """A key's block without the comment lines above its own line: they stay in the config where they are."""
    return block[next(i for i, line in enumerate(block) if KEY_LINE.match(line)):]


def _section(data: dict[str, Any], table: str) -> dict[str, Any]:
    """The table's keys; a dotted name (`[profiles.claude]`) is a table inside a table."""
    found: Any = data
    for part in table.split(".") if table else ():
        found = found.get(part) if isinstance(found, dict) else None
    return found if isinstance(found, dict) else {}


def missing_keys(example: str, installed: str) -> dict[str, dict[str, list[str]]]:
    """The keys that the example has and the installed config lacks, by table, with their lines. A key that the installed
    config has is never in it, whatever its value, and nor is a key of `OWNER_ADDS`."""
    try:
        have = tomllib.loads(installed)
    except tomllib.TOMLDecodeError as e:
        raise Refused(f"cannot read the installed config as TOML ({e})") from None
    found: dict[str, dict[str, list[str]]] = {}
    for table, keys in example_blocks(example).items():
        for key, lines in keys.items():
            if key not in _section(have, table) and not any(table.startswith(t) and key == k for t, k in OWNER_ADDS):
                found.setdefault(table, {})[key] = lines
    return found


def different_values(example: str, installed: str) -> list[str]:
    """One line for each key that both files have with another value: printed for the owner, never changed here."""
    want, have = tomllib.loads(example), tomllib.loads(installed)
    rows: list[str] = []
    for table, keys in example_blocks(example).items():
        a, b = _section(want, table), _section(have, table)
        rows += [f"  {f'[{table}] ' if table else ''}{key}: installed {b[key]!r}, example {a[key]!r}"
                 for key in keys if key in b and a[key] != b[key]]
    return rows


def add_keys(installed: str, missing: dict[str, dict[str, list[str]]]) -> str:
    """The installed text with the missing keys added at the end of their table (a new table at the end of the file).
    Every other line stays as it is."""
    lines = installed.splitlines()
    for table, keys in missing.items():
        new = [line for block in keys.values() for line in block]
        heads = [i for i, line in enumerate(lines) if TABLE_LINE.match(line)]
        if table == "":
            at = heads[0] if heads else len(lines)
        else:
            start = next((i for i in heads if (m := TABLE_LINE.match(lines[i])) and m.group(1).strip() == table), None)
            if start is None:
                lines += ["", f"[{table}]"]
                at = len(lines)
            else:
                at = next((i for i in heads if i > start), len(lines))
        while at > 0 and not lines[at - 1].strip():  # after the section's last line, before the blank lines that follow it
            at -= 1
        lines[at:at] = new
        if table == "" and heads:
            lines.insert(at + len(new), "")
    return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class Retired:
    """A key (or, with an empty `key`, a whole table) that the orchestrator refuses as retired: the install removes it."""
    table: str  # "" is the top of the file; a dotted name is a table inside a table
    key: str
    ref: str


# The retired keys. A change that retires a config key adds it here, and the code that refuses it
# (`load_config` of orchestrator.py) names `owlcode install` as the fix: the install removes the key on the
# same yes that adds the new keys. The new keys that replace a retired one come from the example (`missing_keys`).
RETIRED = (
    Retired("", "run_command", "the harness and the host build the start command"),
    Retired("github", "conflict_marker", "conflict_comment and conflict_author replace it"),
    Retired("linear", "escalated", "owner_action replaces it: the state Escalated is now Owner action"),
    Retired("github", "escalated_label", "owner_action_labels replaces it: the label escalated is now one label for each action of the owner"),
    Retired("linear", "merge", "owner_action replaces it: the state Merge is now Owner action (OWL-239)"),
    Retired("github", "merge_label", "owner_action_labels replaces it: the label merge is now one label for each action of the owner (OWL-239)"),
    *(Retired("run_settings", cell, "the cells moved to the [profiles.NAME] tables") for cell in CELLS),
    Retired("profiles.ollama", "", "[profiles.pi-ollama] replaces it"),  # the new table comes from the example
    Retired("profiles.opencode-ollama", "", "OpenCode was dropped"),  # an older install holds both tables
    Retired("harnesses.opencode", "", "OpenCode was dropped"),
)
# A value that a retired name left behind: (key, old value, new value, the reason). The first one also needs session_host = "paseo":
# pi runs only in Paseo (README.md).
RENAMED = (("inference_profile", "ollama", "pi-ollama", "the profile ollama is now pi-ollama"),)


def _table_of(lines: list[str], index: int) -> str:
    """The name of the table that the line at `index` is in (an empty name for the top of the file)."""
    current = ""
    for line in lines[:index]:
        if header := TABLE_LINE.match(line):
            current = header.group(1).strip()
    return current


def _drop_key(lines: list[str], table: str, key: str) -> tuple[list[str], list[str]]:
    """The lines without the key's own line and the indented comment lines under it; and the lines that went."""
    current = ""
    for i, line in enumerate(lines):
        if header := TABLE_LINE.match(line):
            current = header.group(1).strip()
        elif current == table and (found := KEY_LINE.match(line)) and found.group(1) == key:
            end = i + 1
            while end < len(lines) and re.match(r"^\s+#", lines[end]):
                end += 1
            return lines[:i] + lines[end:], lines[i:end]
    return lines, []


def _replace_key(lines: list[str], table: str, key: str, new: list[str]) -> tuple[list[str], list[str]]:
    """The lines with the key's own line and the indented comment lines under it replaced by `new`; and the lines that went."""
    kept, gone = _drop_key(lines, table, key)
    if not gone:
        return lines, []
    at = next(i for i in range(len(lines)) if lines[:i] + lines[i + len(gone):] == kept and lines[i:i + len(gone)] == gone)
    return kept[:at] + new + kept[at:], gone


def _drop_table(lines: list[str], name: str) -> tuple[list[str], list[str]]:
    """The lines without the table and the tables inside it; and the lines that went. The blank lines and the comment lines
    at the end of the table's block stay: the example's habit puts the comment of a table above its header."""
    kept: list[str] = []
    gone: list[str] = []
    held: list[str] = []  # the blank and unindented comment lines since the last line of the dropped table
    dropping = False

    def release() -> None:
        while held and not held[0].strip() and kept and not kept[-1].strip():  # one blank line between two tables, not two
            held.pop(0)
        kept.extend(held)
        held.clear()

    for line in lines:
        if header := TABLE_LINE.match(line):
            release()
            found = header.group(1).strip()
            dropping = found == name or found.startswith(name + ".")
        if not dropping:
            kept.append(line)
        elif not line.strip() or line.startswith("#"):
            held.append(line)
        else:
            gone += held + [line]
            held.clear()
    release()
    return kept, gone


def _note(lines: list[str], mark: str, note: str) -> list[str]:
    """The lines with `mark` before each one and the note after the first."""
    return [f"{mark}{line}" + (f"{'':<{max(2, 32 - len(line))}}({note})" if i == 0 else "") for i, line in enumerate(lines)]


def retire_keys(installed: str) -> tuple[str, list[str], int]:
    """The installed text without the retired keys, the lines that show each edit (`-` and `+`, as a diff does), and
    the number of edits. A retired `inference_profile = "ollama"` becomes "pi-ollama", and `session_host` "paseo". Every other
    line stays. A `"Escalated"` or `"Merge"` in `[linear] read_states` becomes "Owner action" (or goes, when it is there). The result is parsed again, and only these edits differ: else nothing is written (a value on many lines)."""
    try:
        data = tomllib.loads(installed)
    except tomllib.TOMLDecodeError as e:
        raise Refused(f"cannot read the installed config as TOML ({e})") from None
    lines = installed.splitlines()
    shown: list[str] = []
    names: list[str] = []  # each retired key that the config holds, with its reason, for the refusal's message
    count = 0
    for item in RETIRED:
        parent = _section(data, item.table) if item.key else _section(data, item.table.rpartition(".")[0])
        name = item.key or item.table.rpartition(".")[2]
        if name not in parent:
            continue
        lines, gone = _drop_key(lines, item.table, item.key) if item.key else _drop_table(lines, item.table)
        del parent[name]
        names.append(f"[{item.table}] ({item.ref})" if not item.key else f"{f'[{item.table}] ' if item.table else ''}{item.key} ({item.ref})")
        shown += _note(gone, "-", f"retired: {item.ref}")
        count += 1
    for key, old, new, ref in RENAMED:
        if data.get(key) != old:
            continue
        names.append(f"{key} = {old!r} ({ref})")
        edits = [(key, f'"{new}"', ref)] + ([("session_host", '"paseo"', ref)] if data.get("session_host") != "paseo" else [])
        for edit, value, why in edits:
            pattern = re.compile(rf"^({edit}[ \t]*=[ \t]*)({VALUE})")
            head = next((i for i, line in enumerate(lines) if pattern.match(line)), None)
            if head is None or any(TABLE_LINE.match(line) for line in lines[:head]):
                continue  # a key that is not at the top of the file: the dry round names it
            before = lines[head]
            lines[head] = pattern.sub(lambda m, v=value: str(m.group(1)) + v, before, count=1)  # type: ignore[misc]
            data[edit] = tomllib.loads(f"v = {value}")["v"]
            shown += _note([before], "-", f"renamed: {why}") + [f"+{lines[head]}"]
        count += 1
    members = _section(data, "linear").get("read_states")
    members = members if isinstance(members, list) else []
    old_members = [m for m in members if m in ("Escalated", "Merge")]
    if old_members:  # OWL-128, OWL-240: the state's old names, members of a list, not keys
        ref = "the states Escalated and Merge are now Owner action"
        names.append(f"[linear] read_states names {' and '.join(old_members)} ({ref})")
        head = next((i for i, line in enumerate(lines) if (found := KEY_LINE.match(line)) and found.group(1) == "read_states"
                     and _table_of(lines, i) == "linear"), None)
        has_new = "Owner action" in members
        if head is not None:
            before = lines[head]
            after = before
            for old in old_members:
                if has_new:  # the new name is there: the old one goes, with its comma
                    after = re.sub(rf'[ \t]*"{old}"[ \t]*,|,[ \t]*"{old}"', "", after, count=1)
                else:
                    after = after.replace(f'"{old}"', '"Owner action"', 1)
                    has_new = True
            lines[head] = after  # a value on many lines stays: the parse check below stops it
            shown += _note([before], "-", f"renamed: {ref}") + [f"+{lines[head]}"]
        data["linear"]["read_states"] = list(dict.fromkeys("Owner action" if m in old_members else m for m in members))
        count += 1
    text = "\n".join(lines) + "\n" if count else installed
    try:
        parsed = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        parsed = None
    if parsed != data:
        raise Refused("cannot remove the retired keys safely (a value on many lines): nothing was written. Edit these "
                      f"retired keys out of the config by hand, then run the install again: {', '.join(names)}")
    return text, shown, count


# The keys that are the example's, not the owner's choice: when the installed value differs, the install puts the
# example's value in the diff and applies it on the same yes. (table prefix, key, why). An owner's choice (the user, the
# paths, the models, `session_host`) never goes here: it stays as the owner set it (`different_values` lists it).
EXAMPLE_VALUES = (
    ("harnesses.", "stop_patterns", "the measured error texts of a harness, no choice: a new pair needs the install"),
    ("harnesses.", "decide_prompt", "the text that starts the skill decide in the harness, no choice"),
)
# The keys of the example that the install never adds to an installed config: the owner's choice, a hand edit. (table prefix, key)
OWNER_ADDS = (("profiles.", "decide"),)  # the decider's cell: with none, no decider starts


def sync_example_values(example: str, text: str) -> tuple[str, list[str], int]:
    """The text with each key of `EXAMPLE_VALUES` set to the example's value (its own line and the indented comment
    lines under it), the diff lines that show each change, and the number of changes. A key that the config lacks is
    no change here (`missing_keys` adds it). The result is parsed again, and only these values differ: else nothing is
    written."""
    try:
        want, have = tomllib.loads(example), tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise Refused(f"cannot read the installed config as TOML ({e})") from None
    blocks = example_blocks(example)
    lines = text.splitlines()
    shown: list[str] = []
    names: list[str] = []
    count = 0
    for table, keys in blocks.items():
        for prefix, key, why in EXAMPLE_VALUES:
            a, b = _section(want, table), _section(have, table)
            if not table.startswith(prefix) or key not in keys or key not in b or a[key] == b[key]:
                continue
            lines, old = _replace_key(lines, table, key, _own_lines(keys[key]))
            b[key] = a[key]
            shown += _note(old[:1], "-", f"example's value: {why}") + [f"-{line}" for line in old[1:]]
            shown += [f"+{line}" for line in _own_lines(keys[key])]
            names.append(f"[{table}] {key}")
            count += 1
    out = "\n".join(lines) + "\n" if count else text
    try:
        ok = not count or tomllib.loads(out) == have
    except tomllib.TOMLDecodeError:
        ok = False
    if not ok:
        raise Refused("cannot change the values safely (a value on many lines): nothing was written. Set these keys by "
                      f"hand as orchestrator/orchestrator.example.toml has them: {', '.join(names)}")
    return out, shown, count


def plan_config(svc: Service, checkout: Path, out: Callable[[str], None]) -> tuple[str, str]:
    """Print the changes that the install makes to the installed config, as one diff: each retired
    key that goes (`retire_keys`), each value of `EXAMPLE_VALUES` that differs (`sync_example_values`), then each key that the example has and the config lacks. Returns the config text with the
    changes and their summary ("" when nothing changes, and the text is the installed one). It writes nothing: the install
    writes the text after its yes. A value that is neither retired nor in `EXAMPLE_VALUES` is never changed."""
    try:
        example = (checkout / "orchestrator" / "orchestrator.example.toml").read_text()
        installed = svc.config.read_text()
    except OSError as e:
        raise Refused(f"cannot read a config file ({e})") from None
    base, shown, retired = retire_keys(installed)
    base, synced, changed = sync_example_values(example, base)
    shown += synced
    differ = different_values(example, base)
    if differ:
        out("Values that differ from the example (kept: change one by hand when you want to):\n" + "\n".join(differ))
    missing = missing_keys(example, base)
    count = sum(len(keys) for keys in missing.values())
    if not retired and not changed and not count:
        return installed, ""
    for table, keys in missing.items():
        where = f"[{table}]" if table else "the top of the file"
        for block in keys.values():
            own = _own_lines(block)
            above = len(block) - len(own)
            shown += [f"+{line}" for line in block[:above]] + _note(own[:1], "+", f"new in {where}") + [f"+{line}" for line in own[1:]]
    out(f"the config's changes ({svc.config}):\n" + "\n".join(shown))
    text = add_keys(base, missing) if count else base
    try:  # the text goes over the only copy of root's file: it must parse, and hold every key (a multi-line value breaks it)
        left = missing_keys(example, text)
    except Refused:
        left = missing
    if left:
        names = ", ".join(f"[{table}] {key}" if table else key for table, keys in missing.items() for key in keys)
        raise Refused(f"cannot add the keys safely (a value on many lines, or a table written inline): nothing was written. "
                      f"Add these keys to {svc.config} by hand, each with its whole value as "
                      f"orchestrator/orchestrator.example.toml has it: {names}")
    parts = ([f"change {retired} retired key{'s' if retired != 1 else ''}"] if retired else []) + \
            ([f"set {changed} value{'s' if changed != 1 else ''} to the example's"] if changed else []) + \
            ([f"add {count} key{'s' if count != 1 else ''}"] if count else [])
    return text, " and ".join(parts)


def cell_profiles(name: str, table: dict[str, object], tables: dict[str, object]) -> list[str]:
    """The profile `name` first, then each other profile that its cells name (a cell is [model, effort, PROFILE], or
    [model, PROFILE] when the harness takes no effort level), in the order of the cells, the decider's cell (`decide`) last:
    Paseo's daemon holds the key of each."""
    found = [name]
    for cell in (*CELLS, "decide"):
        value = table.get(cell)
        other = name
        if isinstance(value, list) and len(value) == 3:
            other = value[2]
        elif isinstance(value, list) and len(value) == 2 and isinstance(value[1], str) and value[1] in tables:
            other = value[1]
        if isinstance(other, str) and other not in found:
            if other not in tables:
                raise Refused(f"[profiles.{name}] {cell} names {other!r}, which has no [profiles.{other}] table")
            found.append(other)
    return found


def review_settings(config_text: str) -> str:
    """The local review's model and effort level of each `[profiles.NAME]` table as JSON, for the installed `agent_user.py`,
    with the profiles that its cells run on (`cell_profiles`). A profile that names no review stops this
    here, before anything changes: the key-adding of `plan_config` reaches only the profiles that the example holds, and the
    script would refuse the file it does not match."""
    try:
        data = tomllib.loads(config_text)
    except tomllib.TOMLDecodeError as e:
        raise Refused(f"the config does not parse ({e})") from None
    tables = data.get("profiles")
    if not isinstance(tables, dict) or not tables:
        raise Refused("the config names no [profiles.NAME] table: each inference profile needs one (orchestrator.example.toml)")
    read: dict[str, dict[str, Any]] = {}
    for name, table in tables.items():
        where = f"[profiles.{name}]"
        if not isinstance(table, dict):
            raise Refused(f"{where} is not a table")
        values: dict[str, Any] = {}
        for key in ("review_model", "review_effort"):
            value = table.get(key)
            if not isinstance(value, str) or not REVIEW_NAME.fullmatch(value):
                raise Refused(f"{where} {key} is missing or is no name ({value!r}): the local review takes one model and one "
                              "effort level for each profile, as orchestrator.example.toml has them")
            values[key.split("_", 1)[1]] = value
        values["cells"] = cell_profiles(name, table, tables)
        read[name] = values
    return json.dumps(dict(sorted(read.items())), indent=2, sort_keys=True) + "\n"


def profile_setting(config_text: str) -> str:
    """The config's `inference_profile` as JSON, for the installed `agent_user.py paseo-daemon`. A profile with no
    `[profiles.NAME]` table stops this here, as `review_settings` stops a table with no review."""
    data = tomllib.loads(config_text)
    name = data.get("inference_profile")
    if not isinstance(name, str) or name not in (data.get("profiles") or {}):
        raise Refused(f"inference_profile {name!r} has no [profiles.NAME] table (orchestrator.example.toml)")
    return json.dumps({"inference_profile": name}) + "\n"


def app_setting(config_text: str) -> str:
    """The orchestrator's own app as JSON, for the installed `agent_user.py gh`: `[service] app_client_id`,
    `app_key_item` (both, or neither) and each product's repository, the first product's first (`--repo` names none in
    `gh api /installation/repositories`). With neither key the file holds empty values, and the shim uses the implementer
    key as before. The private key stays in the keychain: this file names only its item."""
    data = tomllib.loads(config_text)
    table = data.get("service") or {}
    client_id, item = table.get("app_client_id", ""), table.get("app_key_item", "")
    if not isinstance(client_id, str) or not isinstance(item, str) or bool(client_id) != bool(item):
        raise Refused("[service] app_client_id and app_key_item go together: set both, or neither (orchestrator.example.toml)")
    first = (data.get("github") or {}).get("repo")
    repos = [first, *((t or {}).get("repo") for t in data.get("product") or [] if isinstance(t, dict))]
    return json.dumps({"client_id": client_id, "key_item": item, "repos": [r for r in repos if isinstance(r, str) and r]},
                      indent=2) + "\n"


def side_by_side(left: str, right: str, width: int = 60) -> str:
    a, b = left.splitlines() or ["(nothing)"], right.splitlines() or ["(nothing)"]
    rows = [f"{'installed':<{width}} | new", f"{'-' * width}-+-{'-' * width}"]
    for i in range(max(len(a), len(b))):
        x, y = (a[i] if i < len(a) else ""), (b[i] if i < len(b) else "")
        rows.append(f"{x[:width]:<{width}} {'|' if x == y else '*'} {y[:width]}")
    return "\n".join(rows)


def uid_of(svc: Service, run: Run) -> str:
    """The agents' user's uid: its launchd domain is `user/UID`."""
    uid = must(run, ["id", "-u", svc.user]).strip()
    if not uid.isdigit():
        raise Refused(f"`id -u {svc.user}` gave no uid ({uid[:100]!r})")
    return uid


def stage_permission_detail(stage: Path, run: Run, done: subprocess.CompletedProcess[str]) -> str:
    """Report the staging folder mode when a staged command reports a permission error."""
    if "permission denied" not in f"{done.stdout}\n{done.stderr}".lower():
        return ""
    mode = run(["sudo", "stat", "-f", "%OLp", str(stage)])
    value = mode.stdout.strip() if mode.returncode == 0 else "unavailable"
    return f"\nStaging folder: {stage} (mode {value})"


def install(svc: Service, checkout: Path, run: Run, ask: Callable[[str], str], out: Callable[[str], None]) -> int:
    require_owner(svc, run)
    must(run, ["git", "-C", str(checkout), "fetch", "-q", "origin", "main"])
    head = must(run, ["git", "-C", str(checkout), "rev-parse", "HEAD"]).strip()
    if head != must(run, ["git", "-C", str(checkout), "rev-parse", "origin/main"]).strip():
        raise Refused("the checkout is not origin/main: pull main first (the service runs what main holds)")
    if must(run, ["git", "-C", str(checkout), "status", "--porcelain", "--", *FILES]).strip():
        raise Refused("the checkout has changes in the installed files: commit or drop them first")
    done = run(["cat", str(svc.install_dir / "COMMIT")])
    installed = done.stdout.strip() if done.returncode == 0 else ""
    # (0) the keys of the example that the installed config lacks: the text is written only after the yes
    config_text, changes = plan_config(svc, checkout, out)
    review = review_settings(config_text)  # a profile without its review's model stops here, before anything changes
    profile = profile_setting(config_text)
    app = app_setting(config_text)
    # (1) what changes
    known = bool(installed) and run(["git", "-C", str(checkout), "cat-file", "-e", f"{installed}^{{commit}}"]).returncode == 0
    if installed and not known:
        # the installed copy came from another repository's checkout: git has no range to show
        out(f"The installed version {installed[:12]} is not a commit of this checkout: the diff compares the installed "
            "files with this checkout's.")
        for source, target in FILES.items():
            have = run(["cat", str(svc.install_dir / target)])
            now = (checkout / source).read_text()
            diff = "".join(difflib.unified_diff(have.stdout.splitlines(True) if have.returncode == 0 else [], now.splitlines(True),
                                                f"installed/{target}", f"checkout/{source}"))
            out(diff.rstrip() or f"{target}: no change")
    else:
        span = f"{installed}..{head}" if installed else head
        log = must(run, ["git", "-C", str(checkout), "log", "--oneline", span, "--", *FILES]) if installed else "(first install)\n"
        out(f"Commits since the installed version ({installed[:12] or 'none'}):\n{log.rstrip() or '(none)'}")
    # (2) the Python
    checked = run(["sudo", "-u", svc.user, "-H", str(svc.python), "-I", "-c", PYTHON_CHECK], cwd=AGENT_CWD)
    if checked.returncode != 0:
        lines = checked.stderr.strip().splitlines()
        raise Refused(f"the Python check failed ({lines[-1] if lines else 'no message'}). {svc.python} must be Python 3.11 or "
                      "newer with root certificates (AGENTS.md 'Traps': run 'Install Certificates.command' of the python.org "
                      "build once)")
    require_unlocked(svc, run)  # before the staging and the dry rounds, which read the keys (OWL-81)
    uid = uid_of(svc, run)
    domain = f"user/{uid}"  # the service's launchd domain, read before anything changes
    own = orchestrator_user(run, svc.user)  # the orchestrator's own user: no SSH login loads the job, so the boot job does
    # (3) stage the new files, then a dry round of each copy
    must(run, ["sudo", "rm", "-rf", str(svc.stage)])
    # Set the mode of any new parent folders too. Leave existing parents as they are.
    must(run, ["sudo", "/bin/sh", "-c", 'umask 022; exec /bin/mkdir -p "$@"', "mkdir",
               str(svc.stage / ".github"), str(svc.stage / "bin")])
    for source, target in FILES.items():
        must(run, ["sudo", "install", "-o", "root", "-g", "wheel", "-m", "644", str(checkout / source), str(svc.stage / target)])
    must(run, ["sudo", "tee", str(svc.stage / "bin" / "gh")], stdin=GH_SHIM)
    must(run, ["sudo", "tee", str(svc.stage / REVIEW_FILE)], stdin=review)
    must(run, ["sudo", "tee", str(svc.stage / PROFILE_FILE)], stdin=profile)
    must(run, ["sudo", "tee", str(svc.stage / APP_FILE)], stdin=app)
    must(run, ["sudo", "tee", str(svc.stage / "COMMIT")], stdin=head + "\n")
    # the installed code reads the installed config (it calls a new key unknown); the new code reads a staged copy with the keys
    staged_config = svc.stage / "orchestrator.toml" if changes else None
    if staged_config:
        must(run, ["sudo", "tee", str(staged_config)], stdin=config_text)
    must(run, ["sudo", "chown", "-R", "root:wheel", str(svc.stage)])
    must(run, ["sudo", "chmod", "-R", "u=rwX,go=rX", str(svc.stage)])
    must(run, ["sudo", "chmod", "755", str(svc.stage / "bin" / "gh")])
    preflight = run(as_agent(svc, svc.stage, "--preflight", config=staged_config), cwd=AGENT_CWD)
    if preflight.returncode != 0:
        detail = stage_permission_detail(svc.stage, run, preflight)
        raise Refused(f"the staged setup preflight failed: nothing was installed\n{(preflight.stderr or preflight.stdout).strip()}{detail}")
    old = run(as_agent(svc, svc.install_dir, "--once", "--dry-run"), cwd=AGENT_CWD) if installed else None
    new = run(as_agent(svc, svc.stage, "--once", "--dry-run", config=staged_config), cwd=AGENT_CWD)
    out("One dry round of each (`*`: the lines differ):")
    out(side_by_side(old.stdout + old.stderr if old else "(not installed)", new.stdout + new.stderr))
    if new.returncode != 0:
        detail = stage_permission_detail(svc.stage, run, new)
        raise Refused(f"the new code's dry round failed: nothing was installed{detail}")
    # (4) the owner's yes
    extra = f", {changes} in {svc.config}" if changes else ""
    if ask(f"Install {head[:12]}{extra} and restart the service? [y/N] ").strip().lower() not in ("y", "yes"):
        out("Nothing installed.")
        must(run, ["sudo", "rm", "-rf", str(svc.stage)])
        return 1
    # (5) the new keys, swap, load
    if changes:
        must(run, ["sudo", "tee", str(svc.config)], stdin=config_text)
        out(f"Changed {svc.config}: {changes}.")
    must(run, ["sudo", "rm", "-rf", str(svc.old)])
    if installed:
        must(run, ["sudo", "mv", str(svc.install_dir), str(svc.old)])
    must(run, ["sudo", "mv", str(svc.stage), str(svc.install_dir)])
    if changes:  # the staged config copy was for the dry round only
        must(run, ["sudo", "rm", "-f", str(svc.install_dir / "orchestrator.toml")])
    must(run, ["sudo", "tee", str(svc.rotation)], stdin=rotation_for(svc))
    must(run, ["sudo", "chown", "root:wheel", str(svc.rotation)])
    must(run, ["sudo", "chmod", "644", str(svc.rotation)])
    parsed = run(["sudo", "newsyslog", "-n", "-f", str(svc.rotation)])  # reads the entry without a rotation
    if parsed.returncode != 0:  # a warning, not a stop: the new copy is in place already, and the log works without rotation
        out(f"WARN newsyslog cannot read {svc.rotation}: {(parsed.stderr or parsed.stdout).strip()[:300]}")
    write_root_file(run, svc.plist, plist_for(svc))
    # The log is in the agents' home, which they can write: one root step opens it, checks that descriptor and changes its
    # owner (a check and a chown by path, as two commands, leave a gap for a swap to a hard link).
    answer = run(["sudo", "/usr/bin/python3", "-I", "-c", GIVE_FILE, str(svc.log_file), svc.user])
    result = answer.stdout.strip()
    if answer.returncode != 0:
        raise Refused(f"cannot give {svc.log_file} to {svc.user}: {(answer.stderr or result).strip()[:300]}")
    if result.startswith("refused"):
        out(f"WARN {svc.log_file}: its owner was not changed ({result})")
    # The LaunchDaemon of an older install goes first, so two orchestrators never run at once
    run(["sudo", "launchctl", "bootout", f"system/{svc.label}"])  # not loaded: an error that changes nothing
    must(run, ["sudo", "rm", "-f", str(svc.daemon_plist)])
    run(["sudo", "launchctl", "bootout", f"{domain}/{svc.label}"])  # not loaded yet on a first install: no error
    loaded = run(["sudo", "launchctl", "bootstrap", domain, str(svc.plist)])
    # launchd also loads the plist into the owner's domain at login and root's at boot; disabled there, it stays out.
    # this runs also when the load failed, so a first install with no SSH login of the agents' user is safe too.
    others, _ = other_domains(run)
    for other_uid, _whose in others:
        if f"user/{other_uid}" == domain:
            continue
        must(run, ["sudo", "launchctl", "disable", f"user/{other_uid}/{svc.label}"])
        run(["sudo", "launchctl", "bootout", f"user/{other_uid}/{svc.label}"])  # not loaded there: an error that changes nothing
    # The boot job also when the load failed: the next start of the Mac then loads the job
    if own:
        load_boot_job(svc, run, uid)
    else:
        remove_boot_job(svc, run)
    if loaded.returncode != 0:
        why = (f"The boot job {svc.boot_label} loads it at the next start of the Mac; to load it now, run "
               if own else
               f"The domain exists only after an SSH login of {svc.user} after a restart: open a pane on the machine "
               f"{svc.user}, then run ")
        raise Refused(f"the copy {head[:12]} is installed, but launchctl cannot load {svc.plist} into {domain} "
                      f"({(loaded.stderr or loaded.stdout).strip()[:200]}). The job is disabled in the other domains. "
                      f"{why}`sudo launchctl bootstrap {domain} {svc.plist}`")
    boot = (f" The boot job {svc.boot_label} ({svc.boot_plist}) loads it into {domain} at each start of the Mac, with no login."
            if own else "")
    out(f"Installed {head[:12]}; the service {svc.label} runs as {svc.user} in {domain}. Its log: {svc.log_file}. What a start that "
        f"stops prints (a config error, a traceback): {svc.crash_log}. Both rotate at {LOG_ROTATE_KB} KB ({svc.rotation}).{boot}")
    return 0


# What `check` reads of the install itself: a find that prints each file that the agents' user could change.
# BSD find on macOS: `-perm -020` is a group-writable file, `-perm -002` an other-writable one.
NOT_ROOTS = ["(", "!", "-user", "root", "-o", "-perm", "-020", "-o", "-perm", "-002", ")", "-print"]


def _line(ok: bool, text: str) -> tuple[bool, str]:
    return ok, f"{'ok  ' if ok else 'FAIL'} {text}"


def other_domains(run: Run) -> tuple[list[tuple[str, str]], str | None]:
    """The launchd domains where the job must not run: the owner's own `user/UID` (the account that runs
    this script) and root's `user/0`. launchd loads a Background LaunchAgent of /Library/LaunchAgents into each at login or
    at boot. Returns the domains as `(uid, whose)` and, when `id -u` gives no uid, the reason, so the owner's is left out."""
    mine = run(["id", "-u"])
    uid = mine.stdout.strip()
    if mine.returncode != 0 or not uid.isdigit():
        return [("0", "root")], f"`id -u` gave no uid ({mine.stderr.strip()[:100] or uid[:100] or 'nothing'})"
    return ([(uid, "the owner")] if uid != "0" else []) + [("0", "root")], None


def disabled_in(run: Run, uid: str, label: str) -> bool:
    """launchd's override database says the label is disabled in `user/UID` (`launchctl print-disabled`: `"LABEL" =>
    disabled`, or `=> true` on an older macOS). A disabled job is not loaded there, also after a restart."""
    shown = run(["sudo", "launchctl", "print-disabled", f"user/{uid}"])
    if shown.returncode != 0:
        return False
    found = re.search(rf'^\s*"{re.escape(label)}"\s*=>\s*(\w+)\s*$', shown.stdout, re.MULTILINE)
    return found is not None and found.group(1) in ("disabled", "true")


def own_properties(svc: Service, run: Run, locked: bool = False) -> list[tuple[bool, str]]:
    """The install's own properties, each one `(passed, line)`: who runs the service and in which launchd domain, that the job is not in the owner's own domain or root's
    `user/0`, who may
    change its files, that launchd restarts it, that its gh shim is root's and found first, and that its keychain check holds
    `-w`. A command that fails is a FAIL line with the reason, never an exception."""
    rows: list[tuple[bool, str]] = []
    # the process: the job in the agents' user domain, the pid that launchd reports, and that pid's user
    uid = run(["id", "-u", svc.user])
    domain = f"user/{uid.stdout.strip()}" if uid.returncode == 0 and uid.stdout.strip().isdigit() else ""
    state = run(["sudo", "launchctl", "print", f"{domain}/{svc.label}"]) if domain else None
    loaded = state.stdout if state is not None and state.returncode == 0 else ""
    pid = re.search(r"^\s*pid = (\d+)\s*$", loaded, re.MULTILINE)
    if not pid:
        where = f"launchctl print {domain}/{svc.label}" if domain else f"`id -u {svc.user}` gave no uid"
        rows.append(_line(False, f"the process: {svc.label} is not loaded in the domain of {svc.user} or has no pid ({where})"))
    else:
        ps = run(["ps", "-o", "user=", "-p", pid.group(1)])
        user = ps.stdout.strip()
        rows.append(_line(ps.returncode == 0 and user == svc.user,
                          f"the process {pid.group(1)} runs as {user or ps.stderr.strip()[:100] or 'nobody'} (want {svc.user}, not root and not the owner)"))
    # the job's plist: root's file. The agents' user controls its own domain, so it could load a plist of its own in its place
    path = re.search(r"^\s*path = (.+?)\s*$", loaded, re.MULTILINE)
    rows.append(_line(path is not None and path.group(1) == str(svc.plist),
                      f"the job is loaded from {svc.plist} (found: {path.group(1) if path else 'nothing'})"))
    # the owner's own domain: a Background LaunchAgent in /Library/LaunchAgents may load into every user's domain at
    # login. A job here idles (service.py --user), but it must not be there: unload it with `launchctl bootout`
    # launchd also loads it into root's domain `user/0` at boot, before any login (measured 2026-11-19), where it
    # idles as root
    # `launchctl disable` keeps launchd from loading it there after a restart; the install runs it
    others, no_uid = other_domains(run)
    if no_uid:
        rows.append(_line(False, f"the owner's domain: {no_uid}"))
    for other_uid, whose in others:
        domain_label = f"user/{other_uid}/{svc.label}"
        there = run(["sudo", "launchctl", "print", domain_label]).returncode == 0
        off = disabled_in(run, other_uid, svc.label)
        fix = ([] if off else [f"`sudo launchctl disable {domain_label}`"]) + ([f"`sudo launchctl bootout {domain_label}`"] if there else [])
        rows.append(_line(off and not there, f"{svc.label} is disabled and not loaded in the domain of {whose} (user/{other_uid})"
                          if off and not there else
                          f"{svc.label} is {'loaded' if there else 'not disabled'} in the domain of {whose} (user/{other_uid}): "
                          f"{'it idles, but ' if there else 'launchd loads it there after a restart; '}run {' then '.join(fix)}"))
    # no LaunchDaemon of an older install: the system domain's session is not the panes', so no unlock reaches it, and the
    # pane's lookup passes while that service waits. Its label and file are LABEL's: the boot job (LABEL.boot) is not it
    old = run(["sudo", "launchctl", "print", f"system/{svc.label}"]).returncode == 0
    old_file = run(["test", "-e", str(svc.daemon_plist)]).returncode == 0
    rows.append(_line(not old and not old_file, f"no LaunchDaemon of an older install (system/{svc.label}), whose session no "
                      "unlock in a pane reaches" if not old and not old_file else
                      f"the LaunchDaemon of an older install is {'loaded' if old else 'there'} (system/{svc.label}, "
                      f"{svc.daemon_plist}): no unlock in a pane reaches its session; run `owlcode install`"))
    # the files: root's, and not writable by group or others
    for what, args in (("the installed copy", [str(svc.install_dir)]), ("the LaunchAgent plist", [str(svc.plist), "-maxdepth", "0"])):
        found = run(["find", args[0], *args[1:], *NOT_ROOTS])
        names = found.stdout.split()
        if found.returncode != 0:
            rows.append(_line(False, f"{what}: cannot read {args[0]} ({found.stderr.strip()[:200]})"))
        else:
            rows.append(_line(not names, f"{what} is root's and not writable by group or others"
                              + (f" (not so: {', '.join(names[:5])})" if names else "")))
    # the plist's KeepAlive
    plist = run(["cat", str(svc.plist)])
    prog: list[str] = []
    try:
        data = plistlib.loads(plist.stdout.encode()) if plist.returncode == 0 else {}
        keep = data.get("KeepAlive")
        prog = [str(a) for a in data.get("ProgramArguments", [])]
    except Exception as e:  # plistlib raises several types for a bad file; the line says which
        keep, plist.stderr = None, str(e)
    rows.append(_line(keep is True, "the plist has KeepAlive, so a kill restarts the service" if keep is True
                      else f"the plist has no KeepAlive true ({plist.stderr.strip()[:200] or keep!r})"))
    # the gh shim: root's, mode 755, and first on the service's PATH
    shim = svc.install_dir / "bin" / "gh"
    meta = run(["stat", "-f", "%Su %Lp", str(shim)])
    rows.append(_line(meta.returncode == 0 and meta.stdout.strip() == "root 755",
                      f"{shim} is root's, mode 755 (found: {meta.stdout.strip() or meta.stderr.strip()[:100] or 'nothing'})"))
    if not locked:  # this step runs `agent_user.py run`, which needs the keychain (OWL-118)
        inner = shlex.join(["/usr/bin/python3", "-I", str(svc.install_dir / "agent_user.py"), "run", "--no-unlock", "--", "/usr/bin/which", "gh"])
        first = run(["sudo", "-u", svc.user, "-H", "/bin/sh", "-c", f"cd {shlex.quote(str(svc.install_dir))} && exec {inner}"],
                    cwd=AGENT_CWD)
        rows.append(_line(first.returncode == 0 and first.stdout.strip() == str(shim),
                          f"the service's PATH finds {shim} before any other gh (found: {first.stdout.strip() or first.stderr.strip()[:200] or 'nothing'})"))
    # the check that the running service waits on is the plist's `--check` argument, not the config's line
    waits = shlex.split(prog[prog.index("--check") + 1]) if "--check" in prog[:-1] else []
    rows.append(_line("-w" in waits or ("find-generic-password" not in waits and bool(waits)),
                      f"the plist's --check holds -w, so a locked keychain waits (found: {' '.join(waits) or 'no --check'})"))
    # the wait's notice (OWL-213): `owlcode restart` keeps the plist, so an edit of `notify_command` needs `owlcode install` (OWL-214)
    sent = prog[prog.index("--notify") + 1] if "--notify" in prog[:-1] else ""
    rows.append(_line(sent == svc.notify_command,
                      f"the plist's --notify is the config's notify_command ({sent or 'none'})" if sent == svc.notify_command else
                      f"the plist's --notify is {sent or 'none'}, the config's notify_command is {svc.notify_command or 'none'}: "
                      "run `owlcode install`, because a restart keeps the plist and the wait sends its lines with the old command"))
    # a team with a key of its own in a second Linear workspace: the plist has a lookup for its variable
    for var in svc.keys:
        rows.append(_line(any(a.startswith(f"{var}=") for a in prog) and "--env-from" in prog,
                          (f"the plist gives the service {var} (the keychain item {key_item(var)}): its team's round reads Linear with it"
                           if any(a.startswith(f"{var}=") for a in prog) and "--env-from" in prog else
                           f"the plist gives the service no {var} (the keychain item {key_item(var)}): run `owlcode install`, "
                           "because a restart keeps the plist and the service then starts without that key")))
    return rows


HOME_FOLDERS = ("Library", ".Trash", "Desktop", "Documents", "Downloads", "Movies", "Music", "Pictures", "Public")
GITHUB_URL = re.compile(r"github\.com[:/]+([A-Za-z0-9-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?$")


def clones_of(run: Run, user: str, home: str) -> tuple[list[tuple[str, str]], str]:
    """The clones in `home` up to three folders deep, as (folder, OWNER/NAME of its `origin`), and an error text ("" when
    the search ran). Each command runs as `user`, so root follows none of the user's links, and git runs nothing: the
    clone's `.git/config` is read as text. A worktree's `.git` is a file with no `origin`: its clone counts once. The
    search skips the folders that macOS makes in a home (HOME_FOLDERS): macOS's privacy control can refuse a read there."""
    skip = [arg for name in HOME_FOLDERS for arg in ("-o", "-path", f"{home}/{name}")][1:]
    found = run(["sudo", "-u", user, "-H", "/usr/bin/find", home, "-maxdepth", "3", "(", *skip, ")", "-prune", "-o",
                 "-type", "d", "-name", ".git", "-print", "-prune"], cwd=AGENT_CWD)
    if found.returncode != 0:
        return [], (found.stderr or found.stdout).strip()[:200] or f"find exited {found.returncode}"
    clones = []
    for git in found.stdout.split("\n"):
        if not git.strip():
            continue
        config = run(["sudo", "-u", user, "-H", "/bin/cat", "--", f"{git}/config"], cwd=AGENT_CWD)
        section = re.search(r'^\s*\[remote "origin"\]\s*$(.*?)(?=^\s*\[|\Z)', config.stdout, re.M | re.S)
        url = re.search(r"^\s*url\s*=\s*(\S+)", section.group(1), re.M) if section else None
        repo = GITHUB_URL.search(url.group(1)) if url else None
        if repo:
            clones.append((str(Path(git).parent), repo.group(1)))
    return clones, ""


def project_lines(svc: Service, run: Run) -> list[tuple[bool, str]]:
    """For each product (OWL-62, design b2): its agents' user exists, that user's home is mode 700, the product's
    `run_cwd` is a folder of that user (OWL-77; only for a user other than the service's), and the user holds no clone of
    another team's repository. A command that fails is a FAIL line with the reason."""
    rows: list[tuple[bool, str]] = []
    for project in svc.projects:
        team, user = project.team, project.user
        read = run(["dscl", ".", "-read", f"/Users/{user}", "NFSHomeDirectory"], cwd=AGENT_CWD)
        home = read.stdout.split(":", 1)[1].strip() if read.returncode == 0 and ":" in read.stdout else ""
        if not home:
            rows.append(_line(False, f"{team}: no user {user}: run `owlcode admin --project {team}`"))
            continue
        rows.append(_line(True, f"{team}: the user {user} exists"))
        if project.run_cwd and user != svc.user:  # OWL-77: the service's own `--check` cannot read this home
            folder = project.run_cwd
            try:
                found_dir = asks_nothing(run, ["sudo", "-u", user, "-H", "/bin/test", "-d", folder], wrap=False).returncode == 0
                rows.append(_line(found_dir, f"{team}: run_cwd {folder} is a folder of {user}" if found_dir else
                                  f"{team}: run_cwd {folder} is not a folder of {user}: clone the repository there"))
            except SudoFailed as e:
                rows.append(_line(False, f"{team}: {e}: run owlcode check again"))
        mode = run(["stat", "-f", "%Lp", home], cwd=AGENT_CWD)
        found = mode.stdout.strip() if mode.returncode == 0 else ""
        rows.append(_line(found == "700", f"{team}: the home {home} of {user} is mode 700" if found == "700" else
                          f"{team}: the home {home} of {user} is mode {found or 'unknown'}, not 700: run `owlcode admin --project {team}`"))
        clones, error = clones_of(run, user, home)
        if error:
            rows.append(_line(False, f"{team}: cannot list the clones of {user} ({error})"))
            continue
        others = [(other, folder) for other in svc.projects if other.repo.lower() != project.repo.lower()
                  for folder, repo in clones if repo.lower() == other.repo.lower()]
        rows += [_line(False, f"{team}: the user {user} holds a clone of {other.team} ({folder})") for other, folder in others]
        if not others:
            rows.append(_line(True, f"{team}: the user {user} holds no other team's clone"))
    return rows


def app_lines(svc: Service, run: Run) -> list[tuple[bool, str]]:
    """With the orchestrator's own app (`[service] app_client_id`, OWL-70): the installed `agent_user.py app-check` as the
    service's user, whose keychain holds the app's key: one line for each product's repository, `ok   github: the
    orchestrator's app NAME reaches OWNER/NAME` or `FAIL github: the orchestrator's app NAME is not installed on
    OWNER/NAME`, or one FAIL line for each permission that the installation lacks. No line without the app: the installed `--check`'s `GitHub` line covers the implementer key."""
    if not svc.app_client_id:
        return []
    done = run(["sudo", "-u", svc.user, "-H", "/usr/bin/python3", "-I", str(svc.install_dir / "agent_user.py"), "app-check"],
               cwd=AGENT_CWD)
    rows = [(line.startswith("ok "), line) for line in done.stdout.splitlines() if line.strip()]
    if done.returncode != 0 and all(ok for ok, _ in rows):
        rows.append(_line(False, f"github: the orchestrator's app check failed (exit {done.returncode}): "
                                 f"{(done.stderr or '').strip()[:200] or 'no message'}"))
    return rows


def profile_checks(svc: Service) -> list[tuple[str, str, str]]:
    """The (profile, key_check, credential) of the inference profile in force and of each other profile that its cells
    run on (`cell_profiles`), in that order: the credentials that a product's sessions use."""
    try:
        data = tomllib.loads(svc.config.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise Refused(f"cannot read {svc.config} ({e})") from None
    tables, name = data.get("profiles") or {}, data.get("inference_profile")
    if not isinstance(tables, dict) or not isinstance(name, str) or not isinstance(tables.get(name), dict):
        raise Refused(f"{svc.config}: inference_profile names no [profiles.NAME] table")
    out = []
    for profile in cell_profiles(name, tables[name], tables):
        table = tables[profile]
        out.append((profile, str(table.get("key_check") or ""), str(table.get("credential") or "keychain")))
    return out


USERS_HOME = re.compile(r"/Users/[^/]+(/.*)?")
ITEM_PREFIX = re.compile(r"[a-z][a-z0-9-]*-agent\.")  # agent_user.py SERVICE: the items of the user USER are `USER-agent.NAME`


def check_as(command: str, user: str, home: str) -> list[str]:
    """A profile's `key_check`, written for one user, as the command for `user`: the account after `-a` is `user`, an item
    after `-s` takes `user`'s prefix (`USER-agent.`), and a path in a home under /Users is the same path in `home`."""
    words = shlex.split(command)
    out = []
    for at, word in enumerate(words):
        before = words[at - 1] if at else ""
        if before == "-a":
            word = user
        elif before == "-s":
            word = ITEM_PREFIX.sub(f"{user}-agent.", word, count=1)
        elif found := USERS_HOME.fullmatch(word):
            word = home + (found.group(1) or "")
        out.append(word)
    return out


# `security find-generic-password` on a locked keychain asks for its password: a dialog in the owner's desktop session, and
# after a cancel a prompt in the terminal that shows what is typed (OWL-79: the first restart of the Mac with a user for
# each project). A check never asks. SecKeychainGetStatus reads the lock state and never asks (measured 2026-11-27, macOS
# 27.2: status 7 unlocked, 2 locked, errSecNoSuchKeychain for a missing file). So each key check reads that state first,
# in the same user and session, and every key check runs with no terminal and an empty stdin.
LOCK_PROBE = ("import ctypes,sys;s=ctypes.CDLL('/System/Library/Frameworks/Security.framework/Security');"
              "r=ctypes.c_void_p();t=ctypes.c_uint32();"
              "sys.exit(2 if s.SecKeychainOpen(sys.argv[1].encode(),ctypes.byref(r)) or s.SecKeychainGetStatus(r,ctypes.byref(t))"
              " else 0 if t.value&1 else 10)")
# LOCK_PROBE's exit code for a locked keychain. 0 is unlocked and 2 is a keychain it cannot open: the key check then
# runs and fails by itself. No failure gives 10: an uncaught exception and sudo's own errors exit 1 (OWL-80). Any other
# code is a probe that failed: the lock state is not known, so no key check runs.
LOCKED = 10
PROBE_OK = (0, 2)


def check_keychain(command: Sequence[str]) -> str:
    """The keychain file that a `security` key check names, or "" for another command or a check that names none."""
    if not command or Path(command[0]).name != "security":
        return ""
    return next((word for word in reversed(command[1:]) if word.endswith((".keychain-db", ".keychain"))), "")


# The command under sudo loses its terminal: a new session (`setsid`) and an empty stdin, then `execvp`. A process that
# leads its group cannot call `setsid`: it forks and the child calls it. Only this command loses the terminal; sudo keeps it.
NO_TERMINAL = ("import os,sys\n"
               "def go():\n os.setsid();os.dup2(os.open('/dev/null',os.O_RDONLY),0);os.execvp(sys.argv[1],sys.argv[1:])\n"
               "try:go()\n"
               "except PermissionError:\n"
               " p=os.fork()\n"
               " if p==0:\n"
               "  try:go()\n"
               "  finally:os._exit(127)\n"
               " sys.exit(os.waitstatus_to_exitcode(os.waitpid(p,0)[1]))\n")


class SudoFailed(Refused):
    """sudo itself failed (it needs a password), so the command under it never ran (OWL-117)."""


def sudo_error(done: subprocess.CompletedProcess[str]) -> str:
    """sudo's own error text of a failed call, or "" when the command's exit code is the answer."""
    lines = [line.strip() for line in done.stderr.splitlines() if line.startswith("sudo: ")]
    return lines[-1] if done.returncode != 0 and lines else ""


SUDO_LOCAL = Path("/etc/pam.d/sudo_local")
TOUCH_ID_LINE = ("sudo: Touch ID is on for sudo (/etc/pam.d/sudo_local): touch the sensor, or click Cancel in its dialog "
                 "on the Mac's screen to type your password here")


def touch_id_on(sudo_local: Path) -> bool:
    """True when `sudo_local` holds an active `auth ... pam_tid.so` line: a comment does not count (OWL-212)."""
    try:
        lines = sudo_local.read_text().splitlines()
    except OSError:
        return False
    return any(line.split("#", 1)[0].split()[:1] == ["auth"] and "pam_tid.so" in line.split("#", 1)[0].split()
               for line in lines)


def prime_sudo(run: Run, out: Callable[[str], object] = print, sudo_local: Path | None = None) -> None:
    """Get the owner's sudo credential, in the owner's own terminal, before a `sudo -n` call (OWL-117). `sudo -v`
    may ask for the password there. `asks_nothing` never asks, so without this call a terminal with no cached
    credential would refuse every call, and a second run would give the same refusal. A cached credential asks and
    prints nothing. With Touch ID on for sudo, `sudo -v` waits for a dialog on the Mac's screen with no time limit, and a
    person at another device sees nothing: `out` says so first (OWL-212)."""
    if run(["sudo", "-n", "-v"]).returncode == 0:
        return
    if touch_id_on(SUDO_LOCAL if sudo_local is None else sudo_local):
        out(TOUCH_ID_LINE)
    done = run(["sudo", "-v"])
    if done.returncode != 0:
        raise Refused(f"sudo -v failed ({sudo_error(done) or done.stderr.strip() or 'exit ' + str(done.returncode)}): "
                      "run this command again and type your password")


def asks_nothing(run: Run, cmd: Sequence[str], wrap: bool = True) -> subprocess.CompletedProcess[str]:
    """`sudo -u USER -H COMMAND...` that never asks for a password (OWL-79, OWL-117). `sudo -n` never asks: it fails
    with its own error, which `SudoFailed` carries, so it never reads as the command's exit code. The command runs in `/`
    with an empty stdin and, when `wrap`, with no terminal (`NO_TERMINAL`): a key check may reach a keychain. A command
    that never asks (`test -d`, `LOCK_PROBE`) runs with no wrapper."""
    head, rest = list(cmd[:4]), list(cmd[4:])  # sudo -u USER -H
    if head[:2] != ["sudo", "-u"] or len(head) < 4:
        raise ValueError(f"not a `sudo -u USER -H` command: {list(cmd)}")
    command = ["/usr/bin/python3", "-I", "-c", NO_TERMINAL, *rest] if wrap else rest
    done = run(["sudo", "-n", *head[1:], *command], cwd=AGENT_CWD, stdin="")
    error = sudo_error(done)
    if error:
        raise SudoFailed(f"sudo -u {head[2]} failed ({error})")
    return done


def locked_keychain(run: Run, user: str, commands: Sequence[Sequence[str]], out: Callable[[str], object] = print) -> tuple[str, int]:
    """The first keychain that `commands` name and that `user` cannot use in this session, with the probe's exit code:
    `LOCKED` for a locked one, another code for a probe that failed (the lock state is not known). ("", 0) when none."""
    prime_sudo(run, out)  # the first `sudo -n` call of `check`, `restart`, `set`, `profile` and `install` is a probe (OWL-117)
    for keychain in dict.fromkeys(filter(None, map(check_keychain, commands))):
        probe = ["sudo", "-u", user, "-H", "/usr/bin/python3", "-I", "-c", LOCK_PROBE, keychain]
        code = asks_nothing(run, probe, wrap=False).returncode
        if code not in PROBE_OK:
            return keychain, code
    return "", 0


def require_unlocked(svc: Service, run: Run) -> None:
    """Stop with one line when the service user's keychain is locked in this session. A dry round reads that keychain: a
    locked one shows a dialog in the owner's desktop session and a prompt in the middle of the round (OWL-81). The lock
    probe never asks (`locked_keychain`, OWL-79), so this runs before any dry round."""
    keychain, code = locked_keychain(run, svc.user, [shlex.split(svc.keychain_check)])
    if code == LOCKED:  # another code is a probe that failed: the dry round then says what is wrong
        raise Refused(f"the keychain of {svc.user} is locked in this session: run sudo -u {svc.user} -H security "
                      f"unlock-keychain {keychain}, then this command again")


def key_users(svc: Service) -> list[str]:
    """The users that hold the profiles' keys, each once: the agents' user of each product, and `[service] user` for a
    product that has none of its own (or no product at all)."""
    users = list(dict.fromkeys(project.user for project in svc.projects))
    return users or [svc.user]


def key_lines(svc: Service, run: Run) -> list[tuple[bool, str]]:
    """For each product in a user of its own (not `[service] user`, whose keys the installed `--check` finds): the
    `key_check` of each profile that the cells use, run as that user with the paths of that user's home (OWL-71, design
    b2: the service's user cannot read that home, and its preflight runs no key check then). The exit code is the
    answer: no line prints what the command printed, so no value shows. A product whose user does not exist gets no line
    here: `project_lines` names it. A user whose keychain is locked (after a restart of the Mac, before its daemon starts)
    gets one `wait` line and no key line: the check never asks for a password (`locked_keychain`, OWL-79)."""
    checks = profile_checks(svc)
    rows: list[tuple[bool, str]] = []
    for project in svc.projects:
        team, user = project.team, project.user
        if user == svc.user:
            continue
        read = run(["dscl", ".", "-read", f"/Users/{user}", "NFSHomeDirectory"], cwd=AGENT_CWD)
        home = read.stdout.split(":", 1)[1].strip() if read.returncode == 0 and ":" in read.stdout else ""
        if not home:
            continue
        try:
            keychain, code = locked_keychain(run, user, [check_as(command, user, home) for _, command, _ in checks if command.strip()])
        except SudoFailed as e:
            rows.append(_line(False, f"{team}: {e}: run owlcode check again"))
            continue
        if code == LOCKED:
            rows.append((False, f"wait {team}: {user}'s keychain is locked: run `owlcode up`, which starts the daemon of {user} "
                                "and so unlocks it"))
            continue
        if keychain:
            rows.append(_line(False, f"{team}: the lock probe of {user}'s keychain failed (exit {code}): no key check runs "
                                     "there, so no password is asked"))
            continue
        for profile, command, credential in checks:
            try:
                found = bool(command.strip()) and asks_nothing(run, ["sudo", "-u", user, "-H", *check_as(command, user, home)]).returncode == 0
            except SudoFailed as e:
                rows.append(_line(False, f"{team}: {e}: run owlcode check again"))
                break
            if credential == "sign-in":
                rows.append(_line(found, f"{team}: {profile}'s sign-in is there for {user}" if found else
                                  f"{team}: {profile}'s sign-in is not there for {user}: run, as {user}, `pi`, then `/login`"))
            else:
                rows.append(_line(found, f"{team}: {profile}'s key is in {user}'s keychain" if found else
                                  f"{team}: {profile}'s key is not in {user}'s keychain: run, as {user}, "
                                  "`/usr/bin/python3 -I ~/agent_user.py user`"))
    return rows


# What a session leaves in a user's home (OWL-61): a harness's config, a Paseo daemon's own files (a `paseo --host` call
# of the service writes only `~/.paseo/cli-client-id`, measured 2026-11-26 with Paseo 0.17.4), and an SSH login or key.
# The paths are relative to the home.
SESSION_THINGS = (
    ("a harness config", (".claude", ".claude.json", ".pi")),
    ("a Paseo daemon", (".paseo/paseo.pid", ".paseo/daemon-keypair.json", ".paseo/server-id", ".paseo/config.json")),
    ("an SSH login", (".ssh/authorized_keys",)),
    ("an SSH key", (".ssh/id_*",)),
)
PASEO_PROCESS = "Paseo Daemon"  # the title of a running Paseo daemon's process in `ps`
ORCHESTRATOR_NAME = "{user} orchestrator"  # the full name that `agent_user.py admin --orchestrator` gives its user, and no other command


def orchestrator_user(run: Run, user: str) -> bool:
    """The user is the orchestrator's own: its full name (RealName) is the one that `owlcode admin --orchestrator` gives it.
    So an agents' user that `owlcode admin` made gets no `service_user_lines`, whatever the products' `paseo_host`: before the
    move, `[service] user` stays that user, and the service needs its SSH login to load after a restart."""
    read = run(["dscl", ".", "-read", f"/Users/{user}", "RealName"], cwd=AGENT_CWD)
    name = " ".join(read.stdout.split(":", 1)[1].split()) if read.returncode == 0 and ":" in read.stdout else ""
    return name == ORCHESTRATOR_NAME.format(user=user)


def boot_lines(svc: Service, run: Run) -> list[tuple[bool, str]]:
    """The boot job of the orchestrator's own user (`load_boot_job`): its plist is root's, mode 644, and loads the
    LaunchAgent into the user's domain, and the job is loaded in the system domain. One line, which names each part
    that is missing. Only when the service's user is the orchestrator's own (`orchestrator_user`): the agents' user of
    an older setup has an SSH login, which loads the job, and no boot job."""
    if not orchestrator_user(run, svc.user):
        return []
    ids = run(["id", "-u", svc.user], cwd=AGENT_CWD)
    uid = ids.stdout.strip() if ids.returncode == 0 and ids.stdout.strip().isdigit() else ""
    domain = f"user/{uid}" if uid else f"the domain of {svc.user}"
    missing: list[str] = []
    if not uid:
        missing.append(f"`id -u {svc.user}` gave no uid")
    meta = run(["stat", "-f", "%Su:%Sg %Lp", str(svc.boot_plist)], cwd=AGENT_CWD)
    if meta.returncode != 0:
        missing.append(f"{svc.boot_plist} is missing")
    else:
        if meta.stdout.strip() != "root:wheel 644":
            missing.append(f"{svc.boot_plist} is {meta.stdout.strip() or 'unknown'} (want root:wheel 644)")
        text = run(["cat", str(svc.boot_plist)], cwd=AGENT_CWD)
        try:
            data = plistlib.loads(text.stdout.encode()) if text.returncode == 0 else {}
        except Exception:  # plistlib raises several types for a bad file
            data = {}
        if uid and (data.get("Label") != svc.boot_label
                    or data.get("ProgramArguments") != ["/bin/sh", "-c", boot_command(svc, uid)]):
            missing.append(f"{svc.boot_plist} does not load {svc.plist} into {domain}")
    # The label is LABEL.boot, never LABEL: the line on an older install's LaunchDaemon (system/LABEL) does not read it
    if run(["sudo", "launchctl", "print", f"system/{svc.boot_label}"], cwd=AGENT_CWD).returncode != 0:
        missing.append("it is not loaded in system")
    if not missing:
        return [_line(True, f"the boot job {svc.boot_label} loads the service into {domain} at each start")]
    return [_line(False, f"the boot job {svc.boot_label} does not load the service into {domain} at each start: "
                         f"{'; '.join(missing)}: run `owlcode install`")]


def service_user_lines(svc: Service, run: Run) -> list[tuple[bool, str]]:
    """The orchestrator's own user holds nothing of a session (OWL-61): no harness config, no clone (a git repository
    up to three folders deep, but `[service] clone`), no Paseo daemon (its files or its process) and no SSH login or key
    (in the home, or sshd's file of the user that `agent_user.py admin` writes). One FAIL line for each finding. The
    search runs as that user, so root follows none of its links. Only when the service's user is the orchestrator's own
    (`orchestrator_user`)."""
    if not orchestrator_user(run, svc.user):
        return []
    user = svc.user
    read = run(["dscl", ".", "-read", f"/Users/{user}", "NFSHomeDirectory"], cwd=AGENT_CWD)
    home = read.stdout.split(":", 1)[1].strip() if read.returncode == 0 and ":" in read.stdout else ""
    if not home:
        return [_line(False, f"the service's user {user} has no home: run `owlcode admin --orchestrator {user}`")]
    skip = [arg for name in HOME_FOLDERS for arg in ("-o", "-path", f"{home}/{name}")][1:]
    things = [arg for _, paths in SESSION_THINGS for path in paths for arg in ("-o", "-path", f"{home}/{path}")]
    found = run(["sudo", "-u", user, "-H", "/usr/bin/find", home, "-maxdepth", "3", "(", *skip, ")", "-prune", "-o",
                 "(", "-name", ".git", *things, ")", "-print", "-prune"], cwd=AGENT_CWD)
    if found.returncode != 0 and not found.stdout.strip():
        return [_line(False, f"the service's user {user}: cannot search its home ({(found.stderr or found.stdout).strip()[:200] or found.returncode})")]
    clone = svc.clone.replace("~", home, 1) if svc.clone.startswith("~/") else svc.clone
    held: list[str] = []
    for path in (p for p in found.stdout.split("\n") if p.strip()):
        if Path(path).name == ".git":
            if str(Path(path).parent) != clone.rstrip("/"):
                held.append(f"a clone ({Path(path).parent})")
            continue
        relative = path[len(home) + 1:]
        what = next((w for w, paths in SESSION_THINGS for p in paths if fnmatch.fnmatchcase(relative, p)), "a session's file")
        held.append(f"{what} ({path})")
    ps = run(["ps", "-U", user, "-o", "pid=,command="], cwd=AGENT_CWD)
    for row in ps.stdout.splitlines():
        pid, _, command = row.strip().partition(" ")
        if command.strip().startswith(PASEO_PROCESS):
            held.append(f"a Paseo daemon (process {pid})")
    sshd = f"/etc/ssh/sshd_config.d/000-{user}.conf"
    if run(["test", "-e", sshd], cwd=AGENT_CWD).returncode == 0:
        held.append(f"an SSH login ({sshd})")
    if not held:
        return [_line(True, f"the service's user {user} holds no harness, clone, Paseo daemon or SSH login: no session runs there")]
    return [_line(False, f"the service's user {user} holds {what}: no session may run there") for what in held]


def check(svc: Service, run: Run, out: Callable[[str], None], home: Path | None = None) -> int:
    """The installed copy's `orchestrator.py --check` as the agents' user, through the installed `agent_user.py run` (the
    keys of the service), then the install's own properties, each product's agents' user (`project_lines`), the keys
    in that user's keychain (`key_lines`), the reach of the orchestrator's own app (`app_lines`; a failed lock probe of the service's keychain gives one FAIL line and no app check, OWL-119) and, for the orchestrator's own user, its boot job
    (`boot_lines`) and what a session would leave there (`service_user_lines`), and, before them, one line for the owner's `login-start` (on or off; never a FAIL, OWL-220).
    The exit code is 1 when either part fails."""
    require_owner(svc, run)
    # `agent_user.py run` unlocks a locked keychain, which asks for a password on a terminal that the check has captured:
    # the owner types blind and the password shows (OWL-118). The probe never asks, and `--no-unlock` is the second guard.
    # The probe runs in the owner's own security session, which `owlcode unlock` does not reach (it unlocks the service's
    # session): the line names the step of `restart` and `install`. On a locked keychain the install's own lines still
    # print; the service's `--check`, the `which gh` step and the app check, which read that keychain, do not run.
    keychain, code = locked_keychain(run, svc.user, [shlex.split(svc.keychain_check)], out)
    locked = code == LOCKED
    if locked:
        out(f"wait the keychain of {svc.user} is locked in this session: run `owlcode up`")
    done = None if locked else run(as_agent(svc, svc.install_dir, "--check", no_unlock=True), cwd=AGENT_CWD)
    for text in (done.stdout, done.stderr) if done else ():
        if text.strip():
            out(text.rstrip())
    # A probe that failed (an exit code that is not 0, 2 or 10) leaves the lock state unknown: `app-check` could show the
    # dialog, so it does not run. With no app in the config no line prints (as `app_lines`), and `key_lines` does the same
    # for a user whose probe failed (OWL-80).
    unknown = bool(keychain) and not locked and bool(svc.app_client_id)
    app = ([_line(False, f"github: the lock probe of {svc.user}'s keychain failed (exit {code}): no app check runs there, "
                         "so no password is asked")] if unknown else [] if locked else app_lines(svc, run))
    rows = (own_properties(svc, run, locked) + project_lines(svc, run) + key_lines(svc, run)
            + app + boot_lines(svc, run) + service_user_lines(svc, run))
    rows = list(dict.fromkeys(rows))  # a sudo that needs a password fails in two functions: one line (OWL-117)
    out(_line(True, login_state(svc, home or Path.home()))[1])  # its own call: the lines of the install stay one block
    out("\n".join(line for _, line in rows))
    return 1 if done is None or done.returncode != 0 or not all(ok for ok, _ in rows) else 0


LOGIN_ON = "login-start: on"
LOGIN_OFF = "login-start: off"


def login_plist(svc: Service, home: Path) -> Path:
    """The owner's LaunchAgent of `owlcode login-start` (OWL-220): in the owner's own home, never in `/Library`. It runs
    only as the owner, at the owner's login, so it has no key and no root."""
    return home / "Library" / "LaunchAgents" / f"{svc.label}.login.plist"


def login_script(svc: Service, home: Path) -> Path:
    """The `.command` file that the LaunchAgent opens: the default app for it (Terminal) runs it in a window."""
    return home / "Library" / "Application Support" / svc.label / "login-start.command"


def login_state(svc: Service, home: Path) -> str:
    """`login-start: on` when the owner's LaunchAgent exists, else `login-start: off`."""
    return LOGIN_ON if login_plist(svc, home).exists() else LOGIN_OFF


def login_command(checkout: Path) -> str:
    """The window's script: `owlcode up` from the owner's checkout, as the owner types it, then a wait for Enter so the
    owner can read its last line."""
    folder, owlcode = shlex.quote(str(checkout)), shlex.quote(str(checkout / "bin" / "owlcode"))
    return f"#!/bin/sh\ncd {folder} || exit 1\n{owlcode} up\nprintf '\\nPress Enter to close this window. '\nread _\n"


def write_if_changed(path: Path, data: bytes, mode: int) -> None:
    """Write `data` unless the file has it already, so a second `login-start on` changes nothing."""
    if path.exists() and path.read_bytes() == data and (path.stat().st_mode & 0o777) == mode:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)


def login_start(svc: Service, checkout: Path, action: str, run: Run, out: Callable[[str], None], home: Path) -> int:
    """`owlcode login-start on|off` (OWL-220), from the owner's account and with no sudo. `on` writes the owner's
    LaunchAgent (`RunAtLoad`, no `KeepAlive`) that opens the `.command` file with `open` at each login: the owner's own
    session then types the passwords of `owlcode up`. It does not load the job: launchd loads it at the next login, so no
    window opens now. `off` unloads the job and removes both files."""
    require_owner(svc, run)
    who = run(["id", "-un"], cwd=AGENT_CWD).stdout.strip()
    plist, script = login_plist(svc, home), login_script(svc, home)
    if action == "on":
        write_if_changed(script, login_command(checkout).encode(), 0o755)
        job = {"Label": f"{svc.label}.login", "ProgramArguments": ["/usr/bin/open", str(script)], "RunAtLoad": True}
        write_if_changed(plist, plistlib.dumps(job), 0o644)
        out(f"ok   {LOGIN_ON}: each login of {who} opens a window that runs owlcode up")
        return 0
    uid = run(["id", "-u"], cwd=AGENT_CWD).stdout.strip()
    run(["launchctl", "bootout", f"gui/{uid}/{svc.label}.login"], cwd=AGENT_CWD)  # not loaded: an error that changes nothing
    for path in (plist, script):
        path.unlink(missing_ok=True)
    out(f"ok   {LOGIN_OFF}")
    return 0


def restart(svc: Service, run: Run, out: Callable[[str], None]) -> int:
    """The service reads its config only at its start, so an edit of the installed config needs a restart. The local
    review's settings are written first, then one dry round of the installed copy on the config as it is: a config
    that it refuses never stops a running service, and the settings that round's copy of the service loaded stay as they
    were. For the orchestrator's own user, the boot job is written and loaded, and the job is bootstrapped when it is not
    loaded (no SSH login loads it there). Then `kickstart -k` in the service's user domain, then `check`."""
    require_owner(svc, run)
    try:
        text = svc.config.read_text()
    except OSError as e:
        raise Refused(f"cannot read {svc.config} ({e.strerror})") from None
    require_unlocked(svc, run)  # before the preflight and the dry round, which read the keys (OWL-81)
    written = {REVIEW_FILE: review_settings(text), PROFILE_FILE: profile_setting(text), APP_FILE: app_setting(text)}
    preflight = run(as_agent(svc, svc.install_dir, "--preflight"), cwd=AGENT_CWD)
    if preflight.returncode != 0:
        raise Refused(f"the installed copy's setup preflight failed on {svc.config}, so the service was not restarted and its local "
                      f"review's settings were not changed:\n{(preflight.stderr or preflight.stdout).strip()}")
    # The local review's settings follow an edit of the config, so a session that starts after this restart gets the
    # model that the config names. A first restart after a deleted file writes it too. The dry round's sessions read this
    # file, so it comes first; a round that refuses the config puts the file back, or the reviews that the running service's
    # sessions start would run on a model that the run line does not name (a finding of its local review).
    # The profile in force goes with them, so the Paseo daemon that the restarted service starts holds that profile.
    before = {}
    for name, content in written.items():
        target = svc.install_dir / name
        before[target] = run(["cat", str(target)])  # as install reads the installed COMMIT: root's file, the owner's command
        must(run, ["sudo", "tee", str(target)], stdin=content)
        must(run, ["sudo", "chown", "root:wheel", str(target)])
        must(run, ["sudo", "chmod", "644", str(target)])
    dry = run(as_agent(svc, svc.install_dir, "--once", "--dry-run"), cwd=AGENT_CWD)
    if dry.returncode != 0:
        for target, old in before.items():
            if old.returncode != 0:
                must(run, ["sudo", "rm", "-f", str(target)])
            else:
                must(run, ["sudo", "tee", str(target)], stdin=old.stdout)
        raise Refused(f"the installed copy's dry round failed on {svc.config}, so the service was not restarted and its local "
                      f"review's settings were not changed: {(dry.stderr or dry.stdout).strip()[:300]}")
    out(f"Wrote {svc.install_dir / REVIEW_FILE}: the local review's model and effort of each profile; "
        f"{svc.install_dir / PROFILE_FILE}: the profile in force, for Paseo's daemon; and "
        f"{svc.install_dir / APP_FILE}: the orchestrator's app, for the service's gh.")
    uid = uid_of(svc, run)
    domain = f"user/{uid}"
    own = orchestrator_user(run, svc.user)
    if own:
        # No SSH login loads the job in the orchestrator's own user: the restart writes the boot job and loads the job
        load_boot_job(svc, run, uid)
        run(["sudo", "launchctl", "bootstrap", domain, str(svc.plist)])  # loaded already: an error that changes nothing
    started = run(["sudo", "launchctl", "kickstart", "-k", f"{domain}/{svc.label}"])
    if started.returncode != 0:
        where = ("" if own else
                 f" The domain exists only after an SSH login of {svc.user} after a restart")
        raise Refused(f"launchctl cannot restart {domain}/{svc.label} ({(started.stderr or started.stdout).strip()[:200]}). "
                      f"The job is not loaded: run `sudo launchctl bootstrap {domain} {svc.plist}`.{where}")
    out(f"Restarted {domain}/{svc.label}. A start that stops writes to {svc.crash_log}")
    return check(svc, run, out)


VALUE = r'"(?:[^"\\]|\\.)*"|[^\s#]+'  # a string or a bare word of a top-level line: the text that `set` replaces


def top_level(text: str) -> tuple[str, str]:
    """The config's text before its first table header, and the rest: the keys that `set` changes are in the first part."""
    match = re.search(r"(?m)^\[", text)
    at = match.start() if match else len(text)
    return text[:at], text[at:]


def parse_assignments(items: Sequence[str]) -> dict[str, str]:
    """`KEY=VALUE` words into a dict of the raw value texts. A value that is no TOML (`claude`) is a bare word: a string."""
    changes: dict[str, str] = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key.strip()) or not value.strip():
            raise Refused(f"'{item}' is not KEY=VALUE")
        changes[key.strip()] = value.strip()
    return changes


def set_keys(text: str, changes: dict[str, str]) -> str:
    """The config's text with each top-level key set to its new value, by a line edit: the comments and the order stay
    (`tomllib` cannot write). A key in a table, or one that the config lacks, is refused with the keys that it takes. A value
    keeps the type of the old one (a bool, a number or a string). The result is parsed again, and only the named keys differ."""
    head, rest = top_level(text)
    old = tomllib.loads(head)
    allowed = sorted(old)
    for key in changes:
        if key not in old:
            raise Refused(f"'{key}' is not a top-level key of {{config}}: only top-level keys can be set (a key in a table is edited "
                          f"by hand, then `owlcode restart`). Keys that take it: {', '.join(allowed)}")
    values: dict[str, object] = {}
    for key, raw in changes.items():
        try:
            value = tomllib.loads(f"v = {raw}")["v"]
        except tomllib.TOMLDecodeError:
            value = raw  # a bare word is a string
        if type(value) is not type(old[key]):
            raise Refused(f"{key} takes a {type(old[key]).__name__}, not '{raw}'")
        values[key] = value
    for key, value in values.items():
        literal = json.dumps(value) if isinstance(value, str) else str(value).lower() if isinstance(value, bool) else str(value)
        line = re.compile(rf"(?m)^({re.escape(key)}[ \t]*=[ \t]*)({VALUE})")
        head, count = line.subn(lambda m, lit=literal: str(m.group(1)) + str(lit), head, count=1)  # type: ignore[misc]
        if count != 1:
            raise Refused(f"cannot find the line of {key} in {{config}}")
    result = head + rest
    try:
        check = tomllib.loads(result)
    except tomllib.TOMLDecodeError as e:
        raise Refused(f"the edit makes {{config}} invalid TOML ({e}); nothing was written") from None
    if check != {**tomllib.loads(text), **values}:
        raise Refused("the edit changed more than the named keys; nothing was written")
    return result


def config_diff(old: str, new: str) -> list[str]:
    """The lines that changed, `-old` then `+new`, with no header and no context."""
    return [line for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0)
            if line[:1] in "+-" and not line.startswith(("+++", "---"))]


def set_config(svc: Service, items: Sequence[str], run: Run, out: Callable[[str], None]) -> int:
    """Change top-level keys of the installed config, then do what `restart` does, on the new text before it is
    written: print the diff, run the preflight and one dry round on a staged copy, and write the file and restart only when
    both pass. A failed check leaves the file and the service as they were."""
    require_owner(svc, run)
    if not items:
        raise Refused("name a key: owlcode set KEY=VALUE [KEY=VALUE ...]")
    try:
        old = svc.config.read_text()
    except OSError as e:
        raise Refused(f"cannot read {svc.config} ({e.strerror})") from None
    try:
        new = set_keys(old, parse_assignments(items))
    except Refused as e:
        raise Refused(str(e).replace("{config}", str(svc.config))) from None
    out(f"{svc.config}:")
    lines = config_diff(old, new)
    if not lines:
        out("no change: the config has these values already")
        return 0
    for line in lines:
        out(line)
    require_unlocked(svc, run)  # before the staging and the dry round, which read the keys (OWL-82)
    staged = svc.config.with_name(svc.config.name + ".new")
    must(run, ["sudo", "tee", str(staged)], stdin=new)
    try:
        must(run, ["sudo", "chmod", "644", str(staged)])
        preflight = run(as_agent(svc, svc.install_dir, "--preflight", config=staged), cwd=AGENT_CWD)
        if preflight.returncode != 0:
            raise Refused(f"the setup preflight failed on the new config, so nothing was written and the service was not restarted:\n"
                          f"{(preflight.stderr or preflight.stdout).strip()}")
        out("preflight: ok")
        dry = run(as_agent(svc, svc.install_dir, "--once", "--dry-run", config=staged), cwd=AGENT_CWD)
        if dry.returncode != 0:
            raise Refused(f"the dry round failed on the new config, so nothing was written and the service was not restarted: "
                          f"{(dry.stderr or dry.stdout).strip()[:300]}")
        text = dry.stdout
        starts = len(re.findall(r"\bwould start\b", text))
        wakes = len(re.findall(r"\bwould wake\b", text))
        out(f"dry round: ok ({starts} would start, {wakes} would wake)")
        must(run, ["sudo", "mv", str(staged), str(svc.config)])
        must(run, ["sudo", "chown", "root:wheel", str(svc.config)])
    finally:
        run(["sudo", "rm", "-f", str(staged)])
    out(f"written to {svc.config}")
    code = restart(svc, run, out)
    out("the service restarted" if code == 0 else "the service restarted, but its check failed: read the lines above")
    return code


def cell_parts(name: str, table: dict[str, Any], tables: dict[str, Any], cell: str) -> tuple[str, str, str]:
    """The model, the effort level ("" when the harness takes none) and the profile that runs one cell of `[profiles.NAME]`: a
    cell is [model, effort], [model, effort, PROFILE], [model, PROFILE] or [model] (`cell_profiles` reads the same forms)."""
    value = table.get(cell)
    if not isinstance(value, list) or not 1 <= len(value) <= 3 or not all(isinstance(v, str) for v in value):
        raise Refused(f"[profiles.{name}] {cell} is not a list of one to three words ([model, effort, PROFILE])")
    model, effort, other = value[0], "", name
    if len(value) == 3:
        effort, other = value[1], value[2]
    elif len(value) == 2 and value[1] in tables:
        other = value[1]
    elif len(value) == 2:
        effort = value[1]
    if other not in tables:
        raise Refused(f"[profiles.{name}] {cell} names {other!r}, which has no [profiles.{other}] table")
    return model, effort, other


def price_text(catalog: dict[str, Any], provider: object, model: str) -> str:
    """USD per million tokens, input/cached input/output, as `owlcode models` shows them; a model with no price in the
    catalog runs on a subscription."""
    found = ((catalog.get("providers") or {}).get(provider) or {}).get("models", {}).get(model)
    if found is None:
        return "not in the catalog"
    price = found.get("prices")
    return "/".join(f"${price[key]:g}" for key in ("input", "cached_input", "output")) if price else "subscription"


def profile_menu(config_text: str, catalog: dict[str, Any], credential: Callable[[str], list[str]]) -> tuple[list[str], list[str]]:
    """The profile names of the config, in its order, and the numbered list that the owner picks from: for each profile its
    harness, its provider, whether `credential(NAME)` passes (it lists the users where it fails), the model, effort and price of each of its four cells (and the
    profile that runs a cell, when it is another one), its decider's cell (`decide`) when it has one, and its local review. The profile in force is marked."""
    try:
        data = tomllib.loads(config_text)
    except tomllib.TOMLDecodeError as e:
        raise Refused(f"the config does not parse ({e})") from None
    tables = data.get("profiles")
    if not isinstance(tables, dict) or not tables:
        raise Refused("the config names no [profiles.NAME] table: each inference profile needs one (orchestrator.example.toml)")
    names = list(tables)
    lines = ["USD per million tokens: input/cached input/output; \"subscription\" means no price per token.", ""]
    for number, name in enumerate(names, 1):
        table = tables[name]
        if not isinstance(table, dict):
            raise Refused(f"[profiles.{name}] is not a table")
        provider = table.get("provider")
        failed = credential(name)
        found = f"MISSING for {', '.join(failed)}" if failed else "ok"
        mark = "  (in force)" if name == data.get("inference_profile") else ""
        lines.append(f"{number:>2}. {name}{mark}")
        lines.append(f"    harness {table.get('harness')}, provider {provider}, credential {found}")
        rows = []
        for cell in CELLS:
            model, effort, other = cell_parts(name, table, tables, cell)
            on = f" on {other}" if other != name else ""
            rows.append((cell, model, effort or "-", price_text(catalog, tables[other].get("provider"), model) + on))
        if "decide" in table:
            model, effort, other = cell_parts(name, table, tables, "decide")
            on = f" on {other}" if other != name else ""
            rows.append(("decide", model, effort or "-", price_text(catalog, tables[other].get("provider"), model) + on))
        rows.append(("review", str(table.get("review_model")), str(table.get("review_effort")),
                     price_text(catalog, provider, str(table.get("review_model")))))
        widths = [max(len(row[i]) for row in rows) for i in range(3)]
        lines += [f"    {a:<{widths[0]}}  {b:<{widths[1]}}  {c:<{widths[2]}}  {d}" for a, b, c, d in rows]
        lines.append("")
    return names, lines


def switch_profile(svc: Service, items: Sequence[str], run: Run, ask: Callable[[str], str], out: Callable[[str], None]) -> int:
    """List the config's profiles and write the one that the owner picks as `inference_profile`, by `set_config`: the diff,
    the preflight and one dry round on a staged copy, the write and the restart only when both pass. A refused check leaves
    the old value in the file. With a NAME, no list and no question."""
    require_owner(svc, run)
    if len(items) > 1:
        raise Refused("name one profile: owlcode profile [NAME]")
    try:
        text = svc.config.read_text()
    except OSError as e:
        raise Refused(f"cannot read {svc.config} ({e.strerror})") from None
    catalog = run(["cat", str(svc.install_dir / "model-catalog.json")])
    if catalog.returncode != 0:
        raise Refused(f"cannot read the installed model catalog {svc.install_dir / 'model-catalog.json'}: run `owlcode install`")
    try:
        tables = tomllib.loads(text).get("profiles") or {}
    except tomllib.TOMLDecodeError as e:
        raise Refused(f"the config does not parse ({e})") from None
    if items and items[0] not in tables:
        raise Refused(f"'{items[0]}' is not a profile of {svc.config}. The profiles: {', '.join(tables) or 'none'}")

    def credential(name: str) -> list[str]:
        """The users whose `key_check` of profile NAME fails: empty when it passes for each. In design b2 the keys are in
        each product's own user (`check_as`, as `key_lines` runs it), not in `[service] user`. A locked keychain counts as
        failed: the check never asks for its password (OWL-79)."""
        check = (tables.get(name) or {}).get("key_check")
        if not isinstance(check, str) or not check.strip():
            return [svc.user]
        failed = []
        for user in key_users(svc):
            if user == svc.user:
                command = shlex.split(check)
            else:
                read = run(["dscl", ".", "-read", f"/Users/{user}", "NFSHomeDirectory"], cwd=AGENT_CWD)
                home = read.stdout.split(":", 1)[1].strip() if read.returncode == 0 and ":" in read.stdout else ""
                if not home:
                    failed.append(user)
                    continue
                command = check_as(check, user, home)
            if locked_keychain(run, user, [command])[0] or asks_nothing(run, ["sudo", "-u", user, "-H", *command]).returncode != 0:
                failed.append(user)
        return failed

    if items:
        name = items[0]
    else:
        names, lines = profile_menu(text, json.loads(catalog.stdout), credential)
        out(f"Inference profiles of {svc.config}:")
        for line in lines:
            out(line)
        try:
            answer = ask(f"Number of the profile to switch to (1-{len(names)}), or Enter to keep the one in force: ").strip()
        except EOFError:
            raise Refused("no answer: pass the profile's name (owlcode profile NAME) when no person types") from None
        if not answer:
            out("no change")
            return 0
        if not answer.isdigit() or not 1 <= int(answer) <= len(names):
            raise Refused(f"'{answer}' is not a number from 1 to {len(names)}; nothing was changed")
        name = names[int(answer) - 1]
    return set_config(svc, [f"inference_profile={json.dumps(name)}"], run, out)


def pause_file(svc: Service) -> Path:
    """The pause file that the service reads beside its config (orchestrator.py `pause_path`)."""
    return svc.config.with_name(svc.config.stem + ".paused")


def pause(svc: Service, run: Run, out: Callable[[str], None]) -> int:
    """A manual halt with the cause `paused by the owner`. The service finds the file in its next round: no new
    starts and no fix escalations, while wakes, closes and the queue go on. It lasts until `resume`."""
    require_owner(svc, run)
    target = pause_file(svc)
    must(run, ["sudo", "tee", str(target)], stdin="paused by the owner\n")
    must(run, ["sudo", "chown", "root:wheel", str(target)])
    must(run, ["sudo", "chmod", "644", str(target)])
    out("paused: no new starts until `owlcode resume`")
    return 0


def resume(svc: Service, run: Run, out: Callable[[str], None]) -> int:
    """Remove the pause file. The service's next round starts again."""
    require_owner(svc, run)
    must(run, ["sudo", "rm", "-f", str(pause_file(svc))])
    out("resumed: the service starts again in its next round")
    return 0


def keychain_of(svc: Service) -> str:
    """The keychain file that the service's check reads: the last word of `keychain_check` that names a keychain."""
    files = [w for w in shlex.split(svc.keychain_check) if w.endswith((".keychain-db", ".keychain"))]
    if not files:
        raise Refused(f"{svc.config}: [service] keychain_check names no keychain file (orchestrator.example.toml has the line)")
    return files[-1]


def run_tty(cmd: Sequence[str]) -> int:
    """A command on the terminal, not captured: `security unlock-keychain` asks for the password there."""
    return subprocess.run(list(cmd), check=False).returncode


def unlock_session(svc: Service, run: Run, tty: Callable[[Sequence[str]], int], uid: str, keychain: str) -> None:
    """The step of `unlock` and `up`: `security unlock-keychain` in the audit session of the agents' launchd domain, on the
    terminal. Raises Refused with the cause when it fails."""
    code = tty(["sudo", "launchctl", "asuser", uid, "sudo", "-u", svc.user, "/usr/bin/security", "unlock-keychain", keychain])
    if code != 0:
        if orchestrator_user(run, svc.user):
            raise Refused(f"the unlock failed (exit {code}). The boot job {svc.boot_label} loads the service into user/{uid} "
                          "with no login: check the keychain's password, then run this again; `owlcode check` shows "
                          "whether the service read its keys (a recent round)")
        raise Refused(f"the unlock failed (exit {code}). The domain user/{uid} exists only after an SSH login of {svc.user} "
                      "after a restart: open a pane on that machine, then run this again")


def unlock(svc: Service, run: Run, tty: Callable[[Sequence[str]], int], out: Callable[[str], None]) -> int:
    """Unlock the agents' keychain in the audit session of their launchd domain, the session that the service runs
    in. `launchctl asuser UID` joins that session, and `sudo -u` keeps it. An unlock in a pane holds only in the pane's own
    session (measured 2026-11-19). For the orchestrator's own user the boot job loads the service with no login; a job
    that root bootstrapped read its keychain with no unlock (measured 2026-11-27, not yet after a restart), so after a
    restart this step may not be needed: `owlcode check` shows a recent round when the service read its keys."""
    require_owner(svc, run)
    uid = uid_of(svc, run)
    keychain = keychain_of(svc)
    out(f"Unlock the keychain of {svc.user} in user/{uid}: sudo asks for your password, then security for the keychain's.")
    unlock_session(svc, run, tty, uid, keychain)
    out(f"Unlocked. The service tries the keychain once a minute: run `owlcode check` after a minute; "
        f"its log: {svc.log_file}")
    return 0


def home_of(run: Run, user: str) -> str:
    """The home folder of `user`, or "" when the user does not exist."""
    read = run(["dscl", ".", "-read", f"/Users/{user}", "NFSHomeDirectory"], cwd=AGENT_CWD)
    return read.stdout.split(":", 1)[1].strip() if read.returncode == 0 and ":" in read.stdout else ""


def service_session_locked(svc: Service, run: Run, uid: str, keychain: str) -> bool:
    """The lock probe of the service user's keychain, run in the service's own session (`launchctl asuser UID`), which the
    owner's own session does not show. A probe that fails (no domain yet) counts as locked: the unlock then says why."""
    probe = ["sudo", "-n", "launchctl", "asuser", uid, "sudo", "-n", "-u", svc.user, "-H", "/usr/bin/python3", "-I", "-c",
             LOCK_PROBE, keychain]
    return run(probe, cwd=AGENT_CWD, stdin="").returncode not in PROBE_OK


def daemon_runs(run: Run, user: str, home: str) -> bool:
    """Paseo's daemon of `user` runs (`paseo daemon status --json` as that user, with no password: `localDaemon` is
    `running`). A status that cannot be read is not "done": `up` then starts the daemon (OWL-145)."""
    try:
        done = asks_nothing(run, ["sudo", "-u", user, "-H", f"{home}/.local/bin/paseo", "daemon", "status", "--json"], wrap=False)
        status = json.loads(done.stdout) if done.returncode == 0 else None
    except (SudoFailed, ValueError):
        return False
    return isinstance(status, dict) and status.get("localDaemon") == "running"


def up(svc: Service, run: Run, tty: Callable[[Sequence[str]], int], out: Callable[[str], None]) -> int:
    """`owlcode up` (OWL-139): everything after a restart of the Mac, in order: the unlock of the service's session, the
    daemon start of each project user, the unlock of the service user's keychain in the owner's session, and `check`.
    Before each password it prints one line that names the keychain. A step that is done already prints one `ok` line
    (each probe reads the lock state and never asks). A step that fails stops the command with its own line. It ends
    with the FAIL and `wait` lines of `check` only, or `ok   the loop is up: N products, M runs can start`."""
    require_owner(svc, run)
    prime_sudo(run, out)  # one sudo password for every step below
    uid = uid_of(svc, run)
    keychain = keychain_of(svc)
    if service_session_locked(svc, run, uid, keychain):
        out(f"The keychain of {svc.user} (the service's session):")
        unlock_session(svc, run, tty, uid, keychain)
    else:
        out(f"ok   the keychain of {svc.user} is unlocked in the service's session")
    users = list(dict.fromkeys(project.user for project in svc.projects if project.user != svc.user))
    checks = profile_checks(svc) if users else []
    for user in users:
        home = home_of(run, user)
        if not home:
            raise Refused(f"no user {user}: run `owlcode admin --project TEAM` first")
        commands = [check_as(command, user, home) for _, command, _ in checks if command.strip()]
        # the user's own agent keychain always: a key_check that is no `security` command (a sign-in) names no keychain
        commands.append(["/usr/bin/security", f"{home}/Library/Keychains/agent.keychain-db"])
        unlocked = locked_keychain(run, user, commands)[1] == 0
        if unlocked and daemon_runs(run, user, home):  # the daemon is the done state: it can fail after it unlocks the keychain
            out(f"ok   the Paseo daemon of {user} runs, and its keychain is unlocked")
            continue
        out(f"The keychain of {user}:" if not unlocked else f"The Paseo daemon of {user} does not run (its keychain is unlocked):")
        code = tty(["sudo", "-iu", user, "/usr/bin/python3", "-I", "agent_user.py", "paseo-daemon"])
        if code != 0:
            raise Refused(f"the Paseo daemon of {user} did not start (exit {code}): run `sudo -iu {user} /usr/bin/python3 -I "
                          "agent_user.py paseo-daemon` and read its error, then owlcode up again")
    if locked_keychain(run, svc.user, [shlex.split(svc.keychain_check)])[1] != 0:  # a failed probe is not "done"
        out(f"The keychain of {svc.user} (your session):")
        code = tty(["sudo", "-u", svc.user, "-H", "/usr/bin/security", "unlock-keychain", keychain])
        if code != 0:
            raise Refused(f"the unlock of the keychain of {svc.user} in your session failed (exit {code}): check the "
                          "keychain's password, then owlcode up again")
    else:
        out(f"ok   the keychain of {svc.user} is unlocked in your session")
    prime_sudo(run, out)  # the credential may have expired at the password prompt above: `check` prints only FAIL and wait lines (OWL-212)
    lines: list[str] = []
    code = check(svc, run, lines.append)
    shown = [line for text in lines for line in text.splitlines() if line.startswith(("FAIL", "wait"))]
    if code != 0 and not shown:
        shown = [f"FAIL owlcode check exited {code} with no FAIL or wait line: run `owlcode check` and read it"]
    for line in shown:
        out(line)
    if code == 0 and not shown:
        try:
            runs = tomllib.loads(svc.config.read_text()).get("max_runs", 3)
        except (OSError, tomllib.TOMLDecodeError):
            runs = 3
        out(f"ok   the loop is up: {max(len(svc.projects), 1)} products, {runs} runs can start")
        return 0
    return 1


def main(argv: Sequence[str] | None = None, run: Run = run_cmd, ask: Callable[[str], str] = input,
         out: Callable[[str], None] = print, tty: Callable[[Sequence[str]], int] = run_tty,
         account: Callable[[], tuple[str, list[str]]] = account_groups, home: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install the orchestrator as a service: the commits, two dry rounds, a yes.")
    parser.add_argument("action", nargs="?", choices=("install", "check", "restart", "unlock", "up", "login-start", "set", "profile", "pause", "resume"),
                        default="install",
                        help="check: run the installed copy's health check as the agents' user, then check the install's own properties; "
                             "restart: a dry round on the installed config, a restart of the service, then check; "
                             "unlock: unlock the agents' keychain in the service's own session (after each restart of the Mac); "
                             "up: after a restart of the Mac, do the unlock, each project's daemon start, the unlock in your session and check; "
                             "login-start on|off: at each login of your account, open a window that runs owlcode up; "
                             "set KEY=VALUE ...: change top-level keys of the config, checked on a copy first, then a restart; "
                             "profile [NAME]: list the inference profiles and switch to the one you pick (or NAME), as set does; "
                             "pause / resume: hold the new starts until resume")
    parser.add_argument("items", nargs="*", help="KEY=VALUE words for `set`, the profile's NAME for `profile`")
    parser.add_argument("--config", type=Path, default=Path("/usr/local/etc/orchestrator.toml"))
    parser.add_argument("--checkout", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args(argv)
    try:
        if args.action == "up" and (line := not_admin_line(account)):
            print(line, file=sys.stderr)
            return 1
        svc = load_service(args.config)
        if args.action == "check":
            return check(svc, run, out, home)
        if args.items and args.action not in ("set", "profile", "login-start"):
            raise Refused(f"{args.action} takes no arguments")
        if args.action == "login-start":
            if args.items not in (["on"], ["off"]):
                raise Refused("owlcode login-start on|off: say on or off")
            return login_start(svc, args.checkout, args.items[0], run, out, home or Path.home())
        if args.action == "set":
            return set_config(svc, args.items, run, out)
        if args.action == "profile":
            return switch_profile(svc, args.items, run, ask, out)
        if args.action == "pause":
            return pause(svc, run, out)
        if args.action == "resume":
            return resume(svc, run, out)
        if args.action == "restart":
            return restart(svc, run, out)
        if args.action == "unlock":
            return unlock(svc, run, tty, out)
        if args.action == "up":
            return up(svc, run, tty, out)
        return install(svc, args.checkout, run, ask, out)
    except Refused as e:
        print(f"install.py: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
