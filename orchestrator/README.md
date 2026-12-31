# orchestrator/: the service that starts the runs

AGENTS.md points here: read it before you change the orchestrator or its install. The rules a run follows, and the
workflow end to end, are in AGENTS.md "Autonomous runs" and agents/README.md. A product does not copy this folder
(`.workflow/loop-files.txt`): every `owlcode` command runs from the loop's own checkout only.

**The modules** (OWL-226). The orchestrator moves out of the one file `orchestrator.py` one part at a time, so that two
issues of the Area `orchestrator` change two files and can run at once. `hosts.py` holds the session hosts that moved
(for now the plain process host `ProcessHost`, the session labels that it reads and `GH_TIMEOUT`), and imports nothing
from `orchestrator.py`. `orchestrator.py` loads it with `sibling`: the file `hosts.py` of the folder of its own `__file__`,
resolved, and no other file. The service runs `python -I` on the installed copy, and `-I` keeps the script's folder out of
`sys.path`, so a plain `import hosts` fails there. The installed folder is root's and the agents' user cannot write it, so
no other folder is read: no working folder, no home folder, no path from the environment, since each one would let a
session plant a module. The same load works from the checkout, where the tests load `orchestrator.py` with
`spec_from_file_location`. `deploy/install.py` `FILES` copies each module, root's, beside `orchestrator.py`, and
`INSTALLED_FILES` (`--check`: the commits of main that the installed copy lacks) names it too. mypy reads the names
from the import under `TYPE_CHECKING`, and the run takes the same names from `HOST_NAMES`. A new module gets its line in
both lists of files.

The orchestrator (agents/README.md "Until an orchestrator exists"): `orchestrator.py`, standard
library, Python 3.11+, names no product (its settings: `orchestrator.example.toml`). The session that opened a pull request
runs its fix round: the orchestrator wakes it with a message when the host shows it at rest, idle or done, a fix that no session
took within `claim_wait_seconds` gets one new session, and an escalation when that one takes it neither. The ladder of that fix (OWL-136): the wait counts from the review, the failed check or the conflict comment, or from the last
time the pull request left draft (its newest ready mark, one `gh api graphql` read for each pull request that waits past
`claim_wait_seconds`), when that is later. The wake goes to the session at any round while the fix waits, once for each event,
and no new session starts for `claim_grace_seconds` after it. A wait that has no session started for it never escalates while a session
of the key is busy, or while a free slot is all that a new session lacks. The plan lists such a key in its other waits as `fix waits: its session is
busy` or `fix waits: a slot`, and the start comes when the session turns idle or a slot frees. An idle session that no wake
reached still gets its new session, and then the escalation, as before. A session that the orchestrator started for the wait has its one
`claim_wait_seconds` and then the escalation, whatever the host shows. Only a session list that cannot be read still escalates with no session started,
after two `claim_wait_seconds`. If `gh` cannot read the draft marks, the round prints `read of the draft marks of PR N failed` once and holds that wait.
An issue that goes back to Todo while its first session waits idle (it asked the owner) gets one wake
for that session, not a second session beside it; the start goes on when the host finds no session to wake. The wake
accepts a session at rest: on Paseo the statuses `idle`, `closed` (a daemon restart closes an idle agent) and `error`; on herdr
`idle` and `done` (a pane at rest after its turn, OWL-158). The decider's session of the key is never the one to wake. A woken key holds its slot while its session shows `idle`, or
for `claim_grace_seconds` after the wake; then a key whose sessions show only `done` gets its start. When the key has sessions but none to wake, the log
prints `KEY: Todo again, no idle session to wake (STATUSES)` and the start goes on (OWL-165). A setup
failure does not count as a try. It halts all teams' starts and fix escalations. Wakes, closes and queue updates continue.
Preflight must pass before the next launch attempt, unless the host confirms the pending launch. The
owner's pause is a halt that neither one ends: the file `orchestrator.paused` beside the config holds the
starts and the fix escalations (cause `paused by the owner`) until `owlcode resume` removes it. The orchestrator
starts issues from Todo as sessions in a session host (herdr, Paseo, or a plain process: each developer's own choice),
within `max_runs` (a slot stands for a session that works, OWL-134: see "The slots" below; one number for all teams: one round reads every team of the config, the first from its own
tables and each later one from a `[[product]]` table with its team, repo and `run_cwd`; `--check`, `--watch` and
the state file show each team apart, the queue issue holds all; each started session gets `PYTEST_XDIST_AUTO_NUM_WORKERS`, the
CPU count of its session endpoint's machine (`cpus`, below) divided by `max_runs` and at least 2, so `pytest -n auto` of the runs together does not overload that machine (the share is a floor: the plugin `.workflow/pytest_workers.py` raises a run's count while the load average shows idle CPUs, see `cpus` below), and its run line says `pytest workers N`), none related to an issue that runs and one per Area while
`distinct_areas` is on, in the start order of agents/README.md "What can start now" (`start_order`, OWL-266: priority, the
chain of `graph_chains`, the issues it unblocks that can start at once, capped at `max_runs`, then `manual_order` and the
number; the other lists of the plan keep `_order`; the plan's `ready` items carry their chain, `owlcode watch` shows it at
60 columns and wider, `ABC-21 (chain 4, related to ABC-14)`, and the start's line says it, `started ABC-20 (MODEL, EFFORT,
chain 8)`), a follow-up only when its pull request is no longer open, and a fast-lane collecting follow-up only when it holds
`follow_up_hold_findings` findings or is `follow_up_hold_hours` old (`hold_until`; 0 in both keys turns the hold off; OWL-223), each on the model and
effort level that the issue's difficulty labels map to (the cells of the inference profile in force, `inference_profile`
and `[profiles.NAME]`; each profile names its harness, whose `[harnesses.NAME]` table holds the prompt
that starts the skill and the words of a stopped turn), and writes its run line on the issue. A cell may name
another `[profiles.NAME]` table as its third field, whose provider and harness then run that cell, so one
profile mixes providers and harnesses; the local review stays the profile in force's. On Paseo the daemon holds the keys of the
profile in force and of each profile that a cell names (`agent_user.py paseo-daemon`, from `inference-profile.json` and the `cells` of
`local-review.json`, which `install` and `restart` write), and the service keeps it so (`daemon_step`): no daemon, it
starts one; a daemon on other profiles, it halts the starts and the fix escalations (`switching to NAME: waiting for N agents`)
until no agent is in a turn, then stops the daemon, starts it again in a session of its own and lifts the halt; a failed start
keeps the halt with its cause and tries again each round; each agent's start command empties the key variables of every other profile of the catalog
(`paseo run --env VAR=`: Claude Code and pi read an empty variable as a missing key, `hidden_keys`), and a stopped agent's log
goes through the `stop_patterns` of its own harness, by the part of Paseo's `provider` of the agent before the first `/`. Each start labels its agent
`profile=NAME` (the cell's profile), and a stop or a failed setup check of one profile holds only the cells on that profile: its stop has its own retry and window, its issues in Todo wait (`its cell runs on NAME, which is paused`), and the
other cells start. A failed check that no profile owns (Linear, GitHub, the service, a Paseo daemon that cannot be read), a stop of
an agent with no `profile` label, a start that failed, and an agent in error before its claim still hold every start. The
setup failure above ("It halts all teams' starts") holds all of them only for such a check.

Each team has its own Linear key: a Linear key reaches one workspace, and a team of another Linear workspace needs
its own. A team names the environment variable of its key with `linear_key_env` (in `[linear]` for the first team, in its
`[[product]]` table for a later one); the default is `LINEAR_API_KEY`, so a config with no such key works as before.
A `[[product]]` table may also name `conflict_author`, the implementer app's login in its repository: a public repository
has its own app pair (agents/README.md "Setting up a product"), and with no key the product takes the first product's.
`--check` reads the repositories of the installation of the service's app (its `gh` holds the implementer app's
installation token: `GET /installation/repositories`). A public product whose repository is in that list, when the list
holds more repositories, gets `WARN KEY: the service's app is installed on N repositories: a public repository's app must
reach it only` (N: the count; the count is the keychain app's, so the line names no app). Two products whose `conflict_author` names one
app, one of them public, give `WARN KEY: the app NAME is also the app of OTHER: a public repository's app must reach it
only`. Else the line is `ok   apps: no public repository shares its implementer app (the service's implementer app is installed on N
repositories)`. The service holds no key of the reviewer app, so the check cannot see the reviewer app's
installations: the owner checks them in the app's settings.
With the orchestrator's own GitHub App (`[service] app_client_id` and `app_key_item`, OWL-70; agents/README.md "Setting
up a product", step 8), the service's `gh` uses that app's token, so the list is that app's: it is installed on every
product's repository by design and writes no code, so the count gives no WARN, and the line names it: `ok   apps: no
public repository shares its implementer app (the orchestrator's app is installed on N repositories)`. `owlcode check`
(`deploy/install.py`) then runs the installed `agent_user.py app-check` as the service's user: one line for each
product's repository, `ok   github: the orchestrator's app NAME reaches OWNER/NAME` or `FAIL github: the orchestrator's
app NAME is not installed on OWNER/NAME`, or one `FAIL github: the orchestrator's app NAME on OWNER/NAME lacks PERM: LEVEL (WHY): add it on the app's page (Permissions & events), then accept it on the installation` for each permission that the installation lacks or holds too low, and no `ok` line (NAME: the app's slug, from `GET /app`).
With the orchestrator's app, the check cannot see the installations of the implementer apps: the owner checks them in each implementer app's settings, as for the reviewer app.
Each product names its session endpoint, where its sessions run: the first product with three keys at the top of the
config, a later one in its `[[product]]` table. Each key is optional, and a product with none of them runs in the local
Paseo daemon of the service's user, as before.

- `paseo_host`: the address of the product's Paseo daemon, in any form that `paseo --host` takes (`host:port`, a socket,
  an SSH target). The daemon runs in the product's own macOS user, or on another machine. Every `paseo` call for the
  product goes there with `--host`: the start and its workspace, the list, the wake (`send`, the Todo wake too), the logs,
  the archive and the workspace's archive, and the setup preflight's list. The address is on a command line, so it
  holds no secret.
- `paseo_password_item`: the keychain item, in the service's user, that holds that daemon's password (`security
  add-generic-password -s ITEM -a USER -w`, typed at its hidden prompt). The orchestrator reads it at each call and gives
  it to that one `paseo` call as `PASEO_PASSWORD` in its environment: never on a command line, which `ps` shows, and
  never in a file. It needs `paseo_host`: the local daemon takes no password. Every `paseo` call, local or at an
  endpoint, gets only `PATH`, `HOME`, `USER`, `LANG` and `TMPDIR` of the service's environment (with `PASEO_PASSWORD`
  for an endpoint): never a team's Linear key or `GH_TOKEN`. A run's own variables go only in `paseo run --env`.
- `cpus`: the CPU count of the endpoint's machine (default: the CPU count of the machine of the service). A run's
  share of pytest workers is `cpus` divided by `max_runs`, at least 2. It is the floor: the plugin `.workflow/pytest_workers.py` raises the count of `pytest -n auto` to half the CPUs when the machine's 1-minute load average leaves that many idle (OWL-137). `max_runs` stays one cap for all products, so the
  products of one endpoint can hold all of its slots: two products on one machine share its CPUs, and a product on
  another machine uses that machine's count.

The products of one `paseo_host` (or of none: the local daemon) are one endpoint: the tables that name its
`paseo_password_item` or `cpus` name the same value, and a table that leaves one out takes the value of another table of
its endpoint. The service keeps only the local daemon on the profile in force (`daemon_step`, and the preflight's
`Paseo daemon` line): the user of another daemon keeps that daemon. With several endpoints, one round lists every
endpoint, and a list fails when one endpoint does not answer, so no round decides on half a list. On Paseo, `--check` prints one
line for each product: `ok   KEY: Paseo at HOST answers`, or `FAIL KEY: Paseo at HOST: ERROR` with the CLI's error (a
wrong password, no answer); HOST is `the local daemon` for a product with no `paseo_host`. The line comes from `paseo
[--host HOST] ls -q`, with the password in that call's environment.

A product's table may name `agent_user` and `paseo_port` (top-level keys for the first product): the product's own agents'
user and its Paseo daemon's port (OWL-62, agents/README.md "Setting up a product", step 7). `owlcode admin --project TEAM`
makes that user, and `owlcode check` (`deploy/install.py`) checks it. This file reads only `agent_user`, for the key checks and to refuse a `~` in the `run_cwd` of a product of another user (OWL-90).
The orchestrator's own user (OWL-61, design b2): `owlcode admin --orchestrator NAME` makes it, with a keychain that
holds only the service's items (each team's Linear key, each daemon's password and the orchestrator's app key, `app_key_item`), and gives it the full name `NAME
orchestrator`. No other command gives that name, so it is the marker: when `[service] user` has it, `owlcode check`
(`deploy/install.py` `service_user_lines`) fails while that user holds a harness config, a clone (a git repository but
`[service] clone`, the clone of this repository that `--check` fetches), a Paseo daemon's files or process, or an SSH
login or key: `FAIL the service's user NAME holds WHAT: no session may run there`, one line for each. An agents' user
that `owlcode admin` made gets none of these lines, whatever the products' `paseo_host`. When every product names its
`paseo_host` (`session_host = "paseo"`), every session runs in a product's own user, and the service starts no Paseo
daemon (`local_paseo` is None, so the service has no `PaseoDaemon`). Switch `[service] user` to the orchestrator's
user as the last step of the move: after each product has its own user, its `paseo_host` and its password item, and the orchestrator's keychain holds each team's Linear key and the orchestrator's app key. The two kinds of user and their keys: README.md "The agents' macOS user".

**The owner's notice** (OWL-141). The optional top-level key `notify_command` is a command line that the service runs, as its
own user, with one line of text on its standard input. The loop names no notice service: the command is the owner's own
script, outside this repository, and it reads its own secret from its own keychain item (not for the wait after a restart of the Mac: see below). Its environment holds `PATH`, `HOME`,
`USER`, `LANG` and `TMPDIR` only: no Linear key, no `GH_TOKEN`. A path in it starts with `/`. The service runs it when:

- an item enters the plan's row `yours` (once for each item and cause: an item that leaves and comes back with the same cause
  sends a second line; the first round after a start of the service sends each item that waits then);
- a halt of the starts begins, and when it ends (the owner's own pause and a switch of the daemon that the owner asked for are no
  event; a failed start of the daemon is one);
- once a day, at the first round from 09:00 of the service's local time, with the counts, only when something waits (a start after
  09:00 sends no line for that day);
- the wait after a restart of the Mac (OWL-213): `service.py` waits for its check before the orchestrator runs, so it sends
  the lines itself: `halted: WHY` when the wait starts, and `still halted, AGE: WHY` at the first try from 09:00 of each later
  day (a start after 09:00 sends no late line for that day), with WHY the text of its `--why`. `install.py` writes the
  config's `notify_command` into the service's arguments as `--notify`, because `service.py` runs on the Command Line Tools'
  Python 3.9 and reads no config: `owlcode install` after a change of the key. The same limit of 10 s, the same environment,
  and a failed command is one log line. The service's keychain is locked during this wait, so a command that reads its secret
  from the keychain cannot run then. A command for this wait keeps its secret in a file that only the service's user can read
  (mode 600), or in no secret at all. The file holds only the notice service's token (DECISIONS.md "The wait's notify command
  may keep its token in a file"). `owlcode check` compares the plist's `--notify` with the key, and `owlcode restart` keeps
  the plist: after an edit of the key, run `owlcode install`. When the check passes, the next line comes from the orchestrator and the service
  sends none.

```
ABC-7 #70 waits on you, 3 min: code owner's file: owner-approved or merge. https://github.com/OWNER/REPO/pull/70
ABC-9 waits on you: a question on the issue. https://linear.app/WORKSPACE/issue/ABC-9
halted: the keychain of acme-orch is locked: run owlcode check
resumed: the halt cleared after 12 min
daily: 2 wait on you (ABC-7 3 h, ABC-9 40 min), 1 hands-off, 3 runs building
```

The command runs in a thread, so it never slows a round. A command that fails or runs longer than 10 s gives one log line
(`notify failed: exit 1`) and stops nothing. A dry run prints `notify (dry run): LINE` and runs no command. `owlcode check`
shows `ok   notify: the command is set` or `ok   notify: off (no notify_command)`. `owlcode notify-test` sends one test line
through the same command and environment, as `[service] user`.

**The service with no login** (OWL-73). The orchestrator's own user has no SSH login, so no login loads the
LaunchAgent there after a restart. The facts (measured 2026-11-27 on macOS 27.2.1, on a hidden Standard user that never
logged in): `launchctl print user/UID` works before any login, so the domain exists; root's `launchctl bootstrap user/UID
/Library/LaunchAgents/LABEL.plist` (with `LimitLoadToSessionType` Background) loads and starts the job with no login; a
keychain's lock state is kept per security session, and an `asuser UID` session follows its own locks and unlocks; the
job read its keychain item in every lock state with no unlock. Whether it does so after a restart is not measured yet
(the first restart after the move measures it). So, for that user, `owlcode install` and `owlcode restart` also write
the boot job (`deploy/install.py` `boot_plist_for`): the root LaunchDaemon `/Library/LaunchDaemons/LABEL.boot.plist`,
root:wheel, mode 644, label `LABEL.boot`, RunAtLoad and no KeepAlive. At each start of the Mac it runs one
`launchctl bootstrap user/UID /Library/LaunchAgents/LABEL.plist`, or `launchctl kickstart` when the job is loaded
already. It never runs the orchestrator in the system domain. The service still waits on its `keychain_check` (`-w`),
and `owlcode unlock` still unlocks through `launchctl asuser UID`; after a restart it may not be needed: `owlcode check`
shows a recent round when the service read its keys. `owlcode check` adds the line `ok   the boot job LABEL.boot loads
the service into user/UID at each start`, or a FAIL that names what is missing (the plist, its owner or mode, its
command, or its load in `system`). The line on a LaunchDaemon of an older install reads `system/LABEL` and
`/Library/LaunchDaemons/LABEL.plist` only, so the boot job never trips it. The agents' user of an older setup has an
SSH login, which loads the job: it gets no boot job, and `owlcode install` removes one that is left.

**Where each key_check runs** (OWL-71). Each `[profiles.NAME] key_check` proves only that a credential is in a keychain: a setup
fact. An expired or revoked key passes it, and shows at the first start (the profile's stop pattern pauses it).

- The service's preflight (each start, `--preflight`, `--check`) runs the key check of the profile in force and of each
  profile that a cell runs on, as the service's user, as before. When every product names its own `agent_user` (not
  `[service] user`) and its own `paseo_host`, the credentials are in those users' keychains, in homes that the service's
  user cannot read: the preflight then runs no key check and shows no line of them (`own_endpoints`). One product on the
  local daemon, or with no user of its own, keeps the check.
- `owlcode check` (root) runs the same key checks as each product's user whose `agent_user` is not `[service] user`
  (`sudo -u USER -H`), one line each. It writes the command for that user: the account after `-a` is USER, the item
  after `-s` takes USER's prefix (`USER-agent.`), and a path in a home under `/Users` is the same path in USER's home.
  The exit code is the answer: no line shows what the command printed, so no value shows. The lines (the last two for a
  profile with `credential = "sign-in"`):

  ```
  ok   ABC: claude's key is in acme-abc's keychain
  FAIL ABC: claude's key is not in acme-abc's keychain: run, as acme-abc, `/usr/bin/python3 -I ~/agent_user.py user`
  ok   ABC: pi-chatgpt's sign-in is there for acme-abc
  FAIL ABC: pi-chatgpt's sign-in is not there for acme-abc: run, as acme-abc, `pi`, then `/login`
  ```

  Before each key check, the check reads the lock state of the keychain that the command names, as that user and with no
  terminal (`LOCK_PROBE`, OWL-79): it never asks for a password. The probe exits 0 for unlocked, 2 for a keychain that it
  cannot open (the key check then runs and fails by itself) and 10 for locked. Any other exit code is a failed probe
  (an uncaught exception or sudo's own error exits 1; OWL-80). The user's lines are then one line, and no key check runs:

  ```
  wait ABC: acme-abc's keychain is locked: run `owlcode up`, which starts the daemon of acme-abc and so unlocks it
  FAIL ABC: the lock probe of acme-abc's keychain failed (exit 1): no key check runs there, so no password is asked
  ```

  Each of these calls is `sudo -n -u USER -H ...` in the owner's own terminal, so the owner's sudo credential holds
  (OWL-117; a call in a new session cannot use it). The credential comes from `sudo -v` before the lock probe of the service's keychain, the first `sudo -n` call of `install`,
  `check`, `restart`, `set` and `profile` (`prime_sudo`; silent while the credential is cached): it may ask for your password in your terminal, and a wrong password stops
  the command. With Touch ID on for sudo (an active `pam_tid.so` line in `/etc/pam.d/sudo_local`), `prime_sudo` prints `sudo: Touch ID is on for sudo (/etc/pam.d/sudo_local): touch the sensor, or click Cancel in its dialog on the Mac's screen to type your password here` before `sudo -v`, which then waits for a dialog on the Mac's screen with no time limit, also for a shell that you reach from another device: click Cancel there (for example through Screen Sharing), or run the command at the Mac (OWL-212). Only a key check loses its terminal, under sudo, in a small
  `/usr/bin/python3 -I -c` wrapper (`NO_TERMINAL`: `setsid`, empty stdin, `execvp`); `test -d` and `LOCK_PROBE` run with
  no wrapper. A sudo that needs a password is one FAIL line with sudo's error, never the command's exit code:

  ```
  FAIL ABC: sudo -u acme-abc failed (sudo: a password is required): run owlcode check again
  ```

  After a restart of the Mac, run `owlcode up`; its steps are in "After a restart of the Mac" below.

`linear_api` is the one place that builds a Linear client: it hands the Linear module the key of the team that it serves and
no other, so every read, move, comment and run line of a team carries that team's key. The queue comment and the setup notice stay in the first
team's workspace. A key that is not set fails that team's round only (`team_round` catches it as it does a failed read:
`MissingKey` in the log and the state file), and `--check` prints one `keys:` line for each team, never a value. `--check` also warns when the agents' home copy of `agent_user.py` differs from the installed one (a pane's `claude` or `pi` then runs old options): run `owlcode admin`. The service gets each
key besides `LINEAR_API_KEY` from the agents' keychain: the item is the variable in lower case with `-api-key` as `-key`
(`ABC_LINEAR_API_KEY`: `abc-linear-key`; a team of this workspace, OWL included, needs none; until the owner stores the item the lookup fails and that team's key is reported as not set), and `deploy/service.py --env-from` puts it in the
environment inside `agent_user.py run`, which clears the key variables of its caller. Only `install` writes the plist that holds that
lookup: a new `linear_key_env` takes effect after `owlcode install`, never after `owlcode restart` (a restart keeps the
plist, and `install.py check` says so in its FAIL line for that key).

**A team whose rounds fail** (OWL-113). While a team's round fails (`round failed (TEAM): ...`), the service starts, wakes and
escalates nothing for that team, and another team's recent round makes the check of the service pass. So `owlcode check` prints one
line for each team, from the state file: `ok   TEAM: last round passed 1 min ago`, or `FAIL TEAM: no round passed for 45 min; the
last error: RuntimeError: gh pr list failed: ...` (error text cut to 200 characters) when its last passed round is older than
three poll periods. After `alert_failed_rounds` (15) failed rounds in a row, the service also files one issue in that team's own
Linear team for each kind of error (the exception's type and the first words of its message): title `The orchestrator's rounds fail:
RuntimeError: gh pr list failed`, Triage, labels `hands-off` and (when the team has it) the Area label of the setup notice,
priority Urgent, no size. The state file keeps the streak and the issue's key (`streak`, `alerts`), so a restart makes no second
issue. The first passed round adds `Rounds pass again since TIME, after N failed rounds.` and moves the issue to Done. When Linear
itself fails, the service logs `alert not written (TEAM): ERROR` once for each failed write and tries again in the next round; the
FAIL line of `owlcode check` still shows the failure. A dry run counts and writes nothing.

**The slots** (OWL-134, the owner's call, 2026-12-06). `max_runs` caps the runs that build at once, so that their tests share the
machine's CPUs: a slot stands for a session that works, not for an issue in In Progress. An issue in In Progress holds a slot while
a session of its key is busy, while a session of its key shows idle for less than 10 minutes (`IDLE_SLOT_SECONDS`: a session that
waits for its own background test run shows idle while its tests use the CPUs; the host's list has no time, so the orchestrator counts
from the first round that saw the session idle, and a restart counts again from its first round), and for `claim_grace_seconds` after
this process started or woke the session (the list may not show it yet). An issue in In Progress with no such session holds no slot: a
session that stopped on an error, one that waits for a wake that will not come, an approved head that `gates-failed` sent back before a
session took it. The plan lists it in the row `waits` (`ABC-9 (In Progress, no session works)`) and `owlcode watch` shows it in a line
of its own. The `slots` line of the plan and of `owlcode watch --once` gives the session of each held slot:

```
slots  2 of 4: ABC-12 (busy), XYZ-7 (idle 3 min)
waits  ABC-9 (In Progress, no session works)
```

A fix round keeps its rule: the wake waits for no slot, and a new session for a fix needs a free one. A key in another state holds none
(a run in review), as before. The other teams' slots come from the same list, read each round for every endpoint and every team
(`slots_elsewhere`), never from another team's last plan: a team whose rounds fail keeps an old plan, and it once held every slot of the
other team for 21 hours (2026-12-04). A key of another team counts while a session of it is busy or idle for less than 10 minutes, unless
that team's last good round saw its issue in a state other than Todo and In Progress. On herdr a pane at rest shows `done`, and it counts as idle; on Paseo `done` (an agent in error or closed) holds no slot (OWL-146). A late launch that the service confirmed holds the other teams' slot only while the list shows a working session of it, or for `claim_grace_seconds` after the confirmation (OWL-146). A host that lists no session (a plain process) and a
round whose list could not be read keep the older count: each issue in In Progress holds a slot.

`dry_run` (the default) writes nothing to Linear or GitHub and starts nothing. Each round writes its plan as JSON to
`state_file` (default `~/.local/state/orchestrator/state.json`): a GUI, `--check` and `--watch` read that file,
never the text. The plan holds each open pull request's state, a stale one with its reason, and what waits on the owner with
the reason. A round writes its start time into that file at its beginning, beside the last plan, which stays until the round's own plan replaces it. While the start is newer than the plan and the process that wrote it still runs (the mark holds its id, and a process that started after the mark is not the round: a reboot can give the old id to another process), `--watch` and `--check` show `round running for 6 min (since 16:46)`, so a slow round does not look like a stopped service. The plan holds the blocked-by graph of the open issues that the round read (`graph`, OWL-261: each issue with its state, a `hands-off` flag and whether it runs, each open blocked-by link, each related link; an issue that a link names and the round did not read, from Backlog or Triage, is an end node; the read gives both directions of each link, so no new call is made), and the pure functions of `orchestrator.py` (`graph_waits`, `graph_unblocks`, `graph_chain`, `bottleneck_lines`) compute from it the section `bottlenecks` of `--watch`, the log and the pinned queue: the 3 issues that most issues wait on, then the longest chain, or the one line `cycle: A ▸ B ▸ A` for a blocked-by cycle. The log prints the plan as text (the rows `running`, `ready` and `blocked`, OWL-262, then that section) only when it changed or a round has an
event, and a heartbeat line after 15 quiet minutes. `--watch` draws the plan in place, for a pane on the phone; `--watch --once` prints it one time. The owner runs it as `owlcode watch [--once]`, as the service's user (README.md). `--watch --graph` (`owlcode watch --graph`, OWL-263) draws the tree of the plan's `graph` instead (`graph_tree_lines`, from `GraphTree`: each issue under its open blocker that is deepest in the chain, its other blockers that are not done before that one as `(and 199 202)` or `*` under 60 columns, `+N` for the issues that wait on it, the issues with no issue under them on one shared line; a last line `no blocked-by link  OWL-268  ◆ OWL-143` names each open issue that the tree leaves out, with `+N more` when it is too wide, OWL-270; depth over 3 gives `… N more`, a screen too short gives `+N more roots`, a cycle gives `cycle: A ▸ B ▸ A`). `--graph-of KEY` (`owlcode graph KEY`) prints one time what `KEY` waits on and what it unblocks, two levels each (`graph_focus_lines`; `unblocks` also lists each issue that waits on `KEY` directly but sits under another blocker in the tree, as `◆ OWL-205 (under 201)`, OWL-267), and exits 1 with `KEY: not in the plan (...)` for a key that no team's graph holds. Both read only the state file.
With `queue_issue` set it keeps that queue in one comment of a pinned issue, for Linear's app on the phone. It
closes the herdr workspace of a finished run `close_after_hours` (12) after its issue closed. It closes the open
pull request of a Canceled issue `cancel_grace_minutes` (10) after the cancel; of a `hands-off` issue it only
lists it in the plan's row `yours`.

A switch of `session_host` (`owlcode set session_host=herdr`) needs no wait for the agents that run (see
`Hosts`). Each round records each session of the orchestrator's label with its host in the state file (`hosts`), and the
service that the switch restarts reads that record: it makes each old host that a recorded session uses. New sessions start
on the host in force. A wake goes to the host of the key's newest session, a close to the session's own host. An old host
leaves when its list shows no session of the orchestrator's label (its last one closed, `close_after_hours` after its issue
closed). The service never starts or stops an old host: it keeps only the daemon of a Paseo in force. An old host that
does not answer gets no new session, its wake fails as before, and a fix that no session took gets one new session on the
host in force after `claim_wait_seconds`; it leaves after 12 hours with no answer. While two hosts are in use,
`--watch` names each host with the keys of its sessions. The record is not in the run line: the host is each developer's
own view, and Linear is shared. A change of a product's `paseo_host` works the same way: the record's row of a Paseo
session also holds its endpoint (`endpoint`, and `item`, its password item), and a session at an endpoint that no product
names any more stays on the old host `paseo@ADDRESS` (its list, its wakes and its close there, with the recorded password
item) until its last session closes. Keep the old password item in the keychain until then. When another product still
names the old endpoint, the host in force lists it, and a wake and the close of a workspace go to the endpoint that
listed the key's session, not to the key's new endpoint.

`deploy/` holds the service. It is a guarded folder (.github/guarded): a change merges on the reviewer's approve only when
its guard check passes. Each `owlcode` command goes through the owner's launcher `.workflow/approved_run.py`, which
refuses a checkout that is not `origin/main`, prints one line for each pull request that changed `install.py`,
`service.py` or `agent_user.py` since the owner's last yes (`d` at the question prints the full diff) and asks one yes first. The service is a LaunchAgent (root's plist) in the agents' user domain that runs a
copy root owns, never the checkout (after a restart `owlcode unlock` unlocks its keychain in its own
session; for the orchestrator's own user, the boot job loads it after a restart); `owlcode install` installs it after a dry round of the old and the new code side by side.

**The decider** (OWL-122, agents/decider.md). A `[profiles.NAME]` table may hold the cell `decide`, in the shape of the
other cells (`[MODEL, EFFORT]`, or with a third field that names another profile, whose key Paseo's daemon then holds too).
The harness that runs it needs `decide_prompt` in its `[harnesses.NAME]` table (`/decide {key} start {token}` for
Claude Code, `/skill:decide {key} start {token}` for pi). A profile in force with no `decide` cell starts no decider, and
the service runs as before; `owlcode install` sets `decide_prompt` from the example but never adds the cell: the owner adds
it to the installed config by hand, then runs `owlcode restart`. `owlcode check` prints `ok   decider: MODEL, effort
EFFORT (profile NAME)`, or `ok   decider: off (the profile NAME has no decide cell)`.

In each round, for each team, an issue in Decide with no `hands-off` label whose newest `Decider:` line is older than its
move into Decide (the issue's history, read once for each stay; an issue made in Decide counts from its creation) gets one
session (`Runner.decide_events`). The orchestrator first writes `Decider: MODEL, effort EFFORT (start TOKEN)` on the
issue, then starts the session with `decide_prompt` on the product's session endpoint: a failed write starts nothing. A
`Decider:` line of the stay, whoever wrote it (this service before a restart, another orchestrator, a session started by
hand), ends the stay's starts: a decider that ends with no answer gets no second start, and the issue waits for the owner.
The service's own start holds for the whole stay in memory, so a line that Linear does not show yet (`claim_grace_seconds`)
starts no second session. A start that the host refuses with no session created (not `LaunchUnknown`) frees the stay: the
service edits its own `Decider:` line of that start to `Decider start refused: ...`, which no reader takes for a claim (this
service after a restart, another orchestrator, the decider's own claim step), so the stay gets its decider when the halt ends.
A start that may have made a session (`LaunchUnknown`), or a line that the edit cannot reach, keeps the hold. A halt, a paused profile and the owner's pause hold the start, and the setup preflight runs
before it. A decider holds no slot of `max_runs` and gets no pytest workers: it changes no file. Its session's label is
`KEY · decide` (on Paseo, in a workspace titled `KEY decide`): a wake for the key, the busy and idle sessions of a start or
a fix, the slots and the stops never read it, so a wake goes to the run's newest session. The session closes when its
issue leaves Decide and the host shows it at rest, whatever `close_after_hours` says. The plan's row `deciding` (the state
file, `--watch`, the queue comment) lists the issues in Decide with a decider at work; every other issue in Decide is in
`yours` (a `For the owner` comment, a decider that ended with no comment, or no decider). A dry run writes no line and
starts nothing: it prints `would start a decider for KEY (MODEL, EFFORT)`. A stay that ends and starts again between two
rounds is not seen: that issue waits for the owner.

**A start that no session claims** (OWL-135). An issue in Todo whose start has no claim is tried again, at most once. When the
host's list shows the start's own workspace at rest (`idle` or `done`: on Paseo an agent in error or closed), found by its id,
else by a label that it alone has, the next round starts again, with no `claim_grace_seconds` wait, and the ended start holds no slot. An agent that the list shows
working, or does not show, keeps today's wait. The count of starts is the `(start TOKEN)` run lines on the issue since its last
move to Todo (`Runner.start_count`; the history is read once a stay, only for an issue with two such lines), so a restart of the
service keeps it. A start token with this host's name (as `token_host` writes it) is the service's own, also after a restart (`Runner.own_token`).
After the second start the service starts no third. It writes one comment on the issue, with the last error line of the last
agent's output (a line that names an error, no key and no prompt; none when the service never read one):

```
No session claimed this issue after 2 starts. The last agent's error: [System Error] Not logged in. Run owlcode check, then move the issue to Todo again.
```

and the plan's row `yours` lists the key with `no session claimed it after 2 starts`. A note newer than the last start is not written
again. The owner moves the issue out of Todo and back, which starts the count again. A setup failure is no try: its start line
stays on the issue, and the count skips it (a restart of the service forgets that skip).

**An issue of size L gets no start** (OWL-241). An issue in Todo whose size is `too_big_size` (`[linear]`, default `L`) is more than
one pull request (agents/implementer.md step 2), so the service starts no run for it. The plan's row `yours` lists the key with `L: split first`,
and the owner's notice sends one line for it (the first bullet of "The owner's notice"). The owner has the planner split the issue.

**An open choice gets no run** (OWL-127). An issue in Todo that could start, whose text has a section "Decision" (a heading
`Decision`) and no answer, gets no start: the round moves it back to Decide and writes one comment, so no session makes a
worktree for it (DECISIONS.md "Two states wait on the owner"). An answer is a line in that section, or a comment, that
starts with `The owner's call` or `Decider's answer` (`decision_open`; `.github/triage.py` reads the same). The comment:

```
No answer to the section Decision: the issue goes back to Decide and no run starts. Answer it with a line `The owner's call, DATE: ...` on the issue, then move the issue to Todo.
```

A dry run prints `would move KEY to Decide: its section Decision has no answer` and writes nothing. The comment comes
first and the move last, so a failed write leaves the issue in Todo and the next round tries again; a comment that is the
issue's newest one already is not written twice.

**A measurement issue** (OWL-249). A run of an issue with the line `Result: a comment` (agents/planner.md "The issue")
claims it, writes one comment with the numbers and moves it to Done, or to Decide (or, after an answer in Decide, files the answer's work as a new issue and moves it to Done), with no branch and no pull request
(agents/implementer-cases.md "A measurement issue"). That is the end of the run, not a failure: the issue left Todo, so
its start counts as claimed (no second start and no note that no session claimed it), an issue in Done or Decide gets no
fix session, and its workspace closes as any other (`close_after_hours`). The orchestrator needs no code for it: the test
`test_a_measurement_run_that_ends_with_no_branch_is_no_failure_and_starts_no_second_session` keeps it so.

**Retired config keys.** A change that retires a config key (the code refuses it, or the example drops it) adds it to `RETIRED` in
`deploy/install.py` (a key or a whole table; a retired value goes into `RENAMED`), and the refusal's message names
`owlcode install` as the fix. The install then removes the key from root's config, shows the edit with the new keys as one diff and
applies it on the same yes. No README line asks the owner to edit the config by hand before an install.

**Values that the example owns.** `EXAMPLE_VALUES` in `deploy/install.py` lists the keys that are no choice of the owner
(`stop_patterns` of each `[harnesses.NAME]` table: the measured error texts of a harness, so a new pair
reaches an installed config only through the install; and its `decide_prompt`, the text that starts the skill `decide`). When the installed value differs, the install puts the example's
value in the same diff and applies it on the same yes; the line "Values that differ" no longer lists it. A key that is an
owner's choice (the user, the paths, the models, `session_host`) never goes on that list.

**After a restart of the Mac.** `owlcode up` (sudo, from the owner's account, at the Mac: an account outside `admin`, such as the agents' account that the phone reaches, stops at once before any sudo, OWL-218) does the steps below in order, and `owlcode check` then
shows no `wait` line. Before each password it prints one line that names the keychain (`The keychain of acme-abc:`). A step
that is done already prints one `ok` line and asks nothing: each probe reads the lock state and never asks (`LOCK_PROBE`).
A step that fails stops the command with its own line, and the next `owlcode up` starts at the step that is not done.
Before the first step the service runs no round and writes no halt: each minute its log gets a `waiting:` line that names
`owlcode up`, and `owlcode check` shows it (measured 2026-12-10, OWL-183).

**The login's window** (`owlcode login-start on`, OWL-220; the owner's call, 2026-12-20). The command runs in the owner's account with no sudo. It writes `~/Library/LaunchAgents/LABEL.login.plist` (`RunAtLoad`, no `KeepAlive`) and `~/Library/Application Support/LABEL/login-start.command`. At each login launchd runs `open` on that file, and Terminal, the default app for `.command`, runs `owlcode up` from the owner's checkout in a window: the owner's own session types the passwords and touches the sensor. The window waits for Enter after the last line. `on` does not load the job, so no window opens at once, and a second `on` changes nothing. `owlcode login-start off` unloads the job and removes both files. `owlcode check` prints one line, `ok   login-start: on` or `ok   login-start: off`, never a FAIL. A start with no person at the boot is not taken: it needs the keychain passwords where root reads them, and FileVault stops a cold start at its unlock screen anyway.

1. The service's session: `owlcode unlock` (`launchctl asuser UID`, then `security unlock-keychain`). It is skipped when the
   lock probe, run in that session, finds the keychain unlocked.
2. For each product whose `agent_user` is its own user: `sudo -iu USER /usr/bin/python3 -I agent_user.py paseo-daemon`, which
   asks for that user's keychain at a hidden prompt. It is skipped only when the lock probe finds that keychain unlocked and
   `paseo daemon status --json`, run as that user, says `localDaemon` is `running` (OWL-145: `paseo-daemon` unlocks the
   keychain and can then fail, for example with no Tailscale address, so an unlocked keychain alone is not "done").
3. The service user's keychain in the owner's own session: `sudo -u USER -H security unlock-keychain KEYCHAIN`. It is skipped
   when the lock probe finds it unlocked.
4. `owlcode check`. `owlcode up` prints only its FAIL and `wait` lines, or `ok   the loop is up: N products, M runs can start`
   (N: the products of the config, M: `max_runs`), and exits 1 on a FAIL or a `wait` line.

The owner still types each password: one for sudo (asked once), and one for each keychain. The commands also run alone: `owlcode
unlock` is step 1, and the other steps are the commands above. The reasons for each step, from the row that this section replaces
in README.md:

The steps after each restart of the Mac depend on `[service] user`. **The agents' user of an older setup** (it has an SSH login): open the first SSH login of `agents` (a pane on the machine `agents`), then, from your account, `owlcode unlock` (sudo, then the agent keychain's password). launchd loads the service at that login, in that login's audit session, and each pane has a session of its own, so the password typed in a pane does not reach the service (measured 2026-11-19). **The orchestrator's own user** (`owlcode admin --orchestrator NAME`; no SSH login): no login is needed. The boot job `/Library/LaunchDaemons/LABEL.boot.plist` (root's, written by `owlcode install` and `owlcode restart`) runs once at the start of the Mac and runs `launchctl bootstrap user/UID /Library/LaunchAgents/LABEL.plist` (or `launchctl kickstart` when the job is loaded already): the domain exists with no login, and root's bootstrap starts the job there (measured 2026-11-27, macOS 27.2.1). From your account, run `owlcode check`: a recent round means that the service read its keys, and then `owlcode unlock` is not needed (a job that root bootstrapped read its keychain with no unlock, measured 2026-11-27; after a restart it did not: the keychain stayed locked in the service's session, measured 2026-12-10). When the check shows a `waiting:` line instead, run `owlcode up` (its first step is `owlcode unlock`). For both: `owlcode unlock` runs `security unlock-keychain` through `launchctl asuser UID`, in the service's session. A minute later `owlcode check` shows `ok` for the service. With Paseo, the service then starts the agents' Paseo daemon itself, in the same session, so the daemon's agents reach the unlocked keychain too. After a restart of the Mac, `owlcode install`, `owlcode restart`, `owlcode set` and `owlcode profile` need the service user's keychain unlocked in your own session first: `owlcode unlock` unlocks it in the service's session only, so run the `sudo -u USER -H security unlock-keychain KEYCHAIN` that they print (OWL-81, OWL-82). **With a user for each project** (`[[product]] agent_user`): nothing starts a project's Paseo daemon after a restart, and that user's keychain stays locked until the daemon's start unlocks it. The order, which `owlcode up` follows: `owlcode unlock`, then for each project `sudo -iu USER /usr/bin/python3 -I agent_user.py paseo-daemon` (it asks for that keychain's password at a hidden prompt), the unlock in your session, then `owlcode check`. Before a project's daemon starts, the check gives `wait KEY: USER's keychain is locked: run `owlcode up`, which starts the daemon of USER and so unlocks it` for that user and runs no key check there: `owlcode check` never asks for a password (OWL-79). The same holds for the service user's keychain (OWL-118): when it is locked in your session, the check prints `wait the keychain of USER is locked in this session: run `owlcode up`` (`owlcode unlock` unlocks the service's session, not yours, so it does not clear this line), still prints the install's own lines, and exits 1
