"""The mechanical checks of the triage (agents/planner.md "The triage", step 3): rules over data that need no judgment, one
pure function each, over the issues as `linear.py list` gives them and the open pull requests as `gh pr list` gives them.
`linear.py triage-checks TEAM` reads both and prints `report`; the triage session then does only the checks that need
judgment. `backlog_due` also takes the state of each issue that a trigger names, which `triage-checks` reads with `issue`.
The orchestrator's schedule can call the same functions.

Each check returns its cases, oldest key first: `{"key", "title", "reason"}`. Standard library only (DECISIONS.md
"Tooling"); no network here, so the tests give fake issues.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

# The same patterns as linear.py's ORIGIN and TRIGGER (a test keeps them equal): the origin line of an issue an agent filed,
# and a parked issue's trigger line (agents/planner.md "The issue").
ORIGIN = re.compile(r"(Found in |From:)")
TRIGGER = "Take it when:"
KEY = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,7}-\d{1,6})(?![0-9])")
DATE = re.compile(r"(?<![\w-])(\d{4}-\d{2}-\d{2})(?![\w-])")
URL = re.compile(r"https?://\S+")
# A markdown link's target, and a parenthesis group (it says where the line came from).
LINK_TARGET = re.compile(r"(?<=\])\(([^()\s]*)\)")
SOURCE = re.compile(r"\([^()]*\)")
# A date right after "after" or "since" is a lower bound, not a due date.
LOWER_BOUND = re.compile(r"\b(?:after|since)\s+\d{4}-\d{2}-\d{2}(?![\w-])", re.IGNORECASE)
# A Linear issue link: the key sits after `/issue/`; the slug after it can look like a key (`ssh-2`), so it is no key
LINEAR_LINK = re.compile(r"linear\.app/[^/\s]+/issue/([A-Za-z]{2,7}-\d{1,6})(?![0-9])")
HANDS_OFF = "hands-off"
FAST_LANE = "fast-lane"
QUESTION = "Question:"  # the title of an older issue that only held the owner's choice: no diff (before OWL-127)
# The section "Decision" of an issue with an open choice (agents/planner.md "The issue", State), and the first words of a
# line that answers it, in the section or in a comment: the owner's (`The owner's call, DATE: ...`) or the decider's
# (`Decider's answer, DATE: ...`, agents/decider.md). orchestrator.py and linear.py hold the same (a test keeps them equal).
DECISION = re.compile(r"^#+\s*Decision\s*$", re.IGNORECASE)
ANSWERS = ("The owner's call", "Decider's answer")
FAST_SIZES = ("XS", "S")
STALE_PUSH = timedelta(hours=24)
# A path of a file in an issue's text: folders and a name with an extension (`app/store.py`, `.github/triage.py`,
# `web/src/app.test.ts`: a name may hold more dots before the extension). A
# URL's host is no start (the character before it is `/`), and a folder alone (`app/web/`) is no file. A name with no
# folder counts only with an extension of `NAME_ONLY` (`mise.toml`): else "e.g." and "3.11" would be files.
PATH = re.compile(r"(?<![\w./:@-])((?:\.?[\w-]+/)*\.?[\w-]+(?:\.[\w-]+)*\.[A-Za-z][A-Za-z0-9]{0,4})(?![\w/-])")
NAME_ONLY = ("py", "ts", "tsx", "js", "mjs", "cjs", "json", "toml", "yaml", "yml", "sh", "typ", "css", "html", "txt", "lock", "sql")
# A path only of documents: two issues that update one document do not conflict in the way the orchestrator must know (many
# issues name a document only to update it). `related_missing` leaves them out; `wrong_team` keeps them, since most of the
# loop's files in a product are documents (the briefs, the skills)
DOCUMENT = (".md",)
# The states whose issues can run, or start, beside another one: a related link counts there (the orchestrator starts no
# issue from Backlog, and an issue there gets its links when it comes out)
ACTIVE = ("Triage", "Todo", "In Progress", "In Review", "Approved", "Owner action", "Decide")
NEEDS_OWNER = re.compile(r"^#+\s*Needs the owner\s*$", re.IGNORECASE)
# The field written as a line (agents/planner.md "The issue": `**Needs the owner:** ...`), with an optional bullet and bold,
# the colon inside or outside the bold: the text after it is the field
NEEDS_OWNER_LINE = re.compile(r"^[-*•\s]*Needs the owner(?:\**\s*:|:\s*\**)\**\s*(.*)$", re.IGNORECASE)
HEADING = re.compile(r"^#+\s")
# `mise run TASK` and `owlcode WORD` in an issue's text. A task name has a lower-case start (an upper-case word is a
# placeholder: `mise run TASK`); `owlcode WORD` counts at the start of a line or after a backtick or `$`, so prose
# ("the owlcode repository") is no command.
MISE_RUN = re.compile(r"\bmise run\s+([a-z0-9_][\w:.-]*)")
OWLCODE_WORD = re.compile(r"(?:^|[`$])[ \t]*owlcode[ \t]+([a-z][\w-]*)", re.MULTILINE)
# What `owlcode` takes besides the commands of its list
OWLCODE_BUILTIN = ("help",)
# What a "Needs the owner" section holds when it asks nothing of the owner
EMPTY_NEEDS = {"", "none", "none.", "nothing", "nothing.", "-", "n/a"}

Case = dict[str, str]


def case(issue: Mapping[str, Any], reason: str) -> Case:
    return {"key": str(issue["identifier"]), "title": str(issue.get("title") or ""), "reason": reason}


def number(issue: Mapping[str, Any]) -> int:
    found = re.search(r"\d+$", str(issue["identifier"]))
    return int(found.group()) if found else 0


def in_state(issues: Iterable[Mapping[str, Any]], state: str) -> list[Mapping[str, Any]]:
    return sorted((i for i in issues if i.get("state") == state), key=number)


def when(text: object) -> datetime | None:
    """An ISO 8601 time from Linear or GitHub (`2026-11-11T13:38:29.908Z`), or None."""
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def lines(issue: Mapping[str, Any]) -> list[str]:
    return str(issue.get("description") or "").splitlines()


def origin_line(issue: Mapping[str, Any]) -> bool:
    """The text's first line that is not blank is an origin line (`Found in KEY`, `From: ...`)."""
    first = next((line.strip().lstrip("*").strip() for line in lines(issue) if line.strip()), "")
    return bool(ORIGIN.match(first))


def has_trigger(issue: Mapping[str, Any]) -> bool:
    """The text has a `Take it when:` line, also the bold `**Take it when:**` of older issues."""
    return any(line.lstrip().lstrip("*").startswith(TRIGGER) for line in lines(issue))


def needs_owner(issue: Mapping[str, Any]) -> str:
    """The text of the field "Needs the owner": a section under that heading, or a line `Needs the owner: TEXT` (with the
    lines right under it when TEXT is empty); "" when the issue has none or it says none."""
    held: list[str] = []
    inside = ""
    for line in lines(issue):
        bare = line.strip()
        field = NEEDS_OWNER_LINE.match(bare) if not inside else None
        if not inside and NEEDS_OWNER.match(bare):
            inside = "section"
        elif field:
            if field.group(1).strip():
                held.append(field.group(1).strip())
                break
            inside = "line"
        elif inside and (HEADING.match(bare) or (inside == "line" and not bare and held)):
            break
        elif inside:
            held.append(bare)
    text = "\n".join(line for line in held if line).strip()
    bare = text.lstrip("*-• ").strip()
    return "" if bare.casefold() in EMPTY_NEEDS else text


def decision(issue: Mapping[str, Any]) -> str | None:
    """The text of the issue's section "Decision" (the lines under a heading `Decision`, up to the next heading), or None
    when the issue has no such section."""
    held: list[str] | None = None
    for line in lines(issue):
        bare = line.strip()
        if held is None:
            if DECISION.match(bare):
                held = []
        elif HEADING.match(bare):
            break
        else:
            held.append(bare)
    return None if held is None else "\n".join(held).strip()


def answer_line(text: str) -> bool:
    """A line of the text starts with an answer's first words (a bullet and bold before them count)."""
    return any(line.strip().lstrip("-*•> ").startswith(ANSWERS) for line in text.splitlines())


def decision_open(issue: Mapping[str, Any]) -> bool:
    """The issue has a section "Decision" and no answer: no line in that section and no comment that starts with the
    owner's or the decider's answer (`ANSWERS`)."""
    found = decision(issue)
    if found is None or answer_line(found):
        return False
    return not any(answer_line(str(c.get("body") or "")) for c in issue.get("comments") or [])


def paths(issue: Mapping[str, Any], documents: bool = False) -> list[str]:
    """The paths of files that the issue's title and text name, each once, in order. The documents are left out unless
    `documents` is true."""
    text = f"{issue.get('title') or ''}\n{issue.get('description') or ''}"
    found = [p for p in PATH.findall(text) if "/" in p or p.rsplit(".", 1)[1] in NAME_ONLY]
    return list(dict.fromkeys(p for p in found if documents or not p.endswith(DOCUMENT)))


def makes_pull_request(issue: Mapping[str, Any]) -> bool:
    """The owner's own work (`hands-off`) has no diff (agents/planner.md "The issue"), and neither has an older `Question:`
    issue (before OWL-127 a new issue's choice was such an issue; now it is the issue's section "Decision")."""
    return HANDS_OFF not in issue.get("labels", []) and not str(issue.get("title") or "").startswith(QUESTION)


def triage_unset(issues: Iterable[Mapping[str, Any]]) -> list[Case]:
    """An issue in Triage with no priority, or with no size when it becomes a pull request."""
    found: list[Case] = []
    for issue in in_state(issues, "Triage"):
        missing = []
        if not issue.get("priority"):
            missing.append("no priority")
        if not issue.get("size") and makes_pull_request(issue):
            missing.append("no size")
        if missing:
            found.append(case(issue, ", ".join(missing)))
    return found


def area_count(issues: Iterable[Mapping[str, Any]], areas: Collection[str]) -> list[Case]:
    """An open issue with no Area label, or with more than one."""
    found: list[Case] = []
    for issue in sorted(issues, key=number):
        held = [label for label in issue.get("labels", []) if label in areas]
        if len(held) != 1:
            found.append(case(issue, "no Area label" if not held else "Area labels " + ", ".join(held)))
    return found


def pull_requests_of(key: str, pulls: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The pull requests whose branch names the key (`abc-12-short-name`): the key in a branch name links them."""
    found = []
    for pull in pulls:
        named = KEY.search(str(pull.get("headRefName") or ""))
        if named and named.group(1).upper() == key.upper():
            found.append(pull)
    return found


def last_push(pull: Mapping[str, Any]) -> datetime | None:
    """The time of the pull request's last commit (agents/planner.md: `gh pr view N --json commits`)."""
    times = [t for c in pull.get("commits") or [] if (t := when(c.get("committedDate"))) is not None]
    return max(times) if times else None


def draft_stack_mark(issue: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The newest comment that starts with "Draft stack", when it starts with "Draft stack on" (agents/implementer-cases.md
    "A draft stack"): such an issue has a branch and, on purpose, no pull request yet. None for any other newest mark."""
    marks = [c for c in issue.get("comments", []) if str(c.get("body") or "").startswith("Draft stack")]
    return marks[-1] if marks and str(marks[-1].get("body") or "").startswith("Draft stack on") else None


def draft_stack(issue: Mapping[str, Any]) -> bool:
    """The issue is a draft stack: `draft_stack_mark` finds its mark."""
    return draft_stack_mark(issue) is not None


def draft_stack_base(issue: Mapping[str, Any]) -> str | None:
    """The key that the newest "Draft stack on KEY" comment names, or None."""
    mark = draft_stack_mark(issue)
    named = KEY.search(str(mark.get("body"))[len("Draft stack on"):]) if mark else None
    return named.group(1).upper() if named else None


def in_progress_idle(issues: Iterable[Mapping[str, Any]], pulls: Sequence[Mapping[str, Any]], now: datetime,
                     closed: Collection[str] = (), canceled: Collection[str] = (),
                     duplicate: Collection[str] = ()) -> list[Case]:
    """An issue in In Progress with no open pull request (the key in a branch name), or whose pull request had no push in
    24 hours. A draft stack has no pull request on purpose: it is not listed, unless the issue that its newest "Draft stack
    on KEY" comment names is closed and that comment is older than 24 hours: then its run must open its own pull request.
    KEY is closed when the issue's `blocked_by` holds it in a state of `closed`, else when it is not among `issues` (the
    open ones of the team: a base in another team that is no blocker reads as closed, so link the blocker). A base that
    `blocked_by` holds in a state of `canceled` or `duplicate` (the team's states of type `duplicate`) gets its own reason: the branch holds the base's commits, so the run
    ends the stack and goes back to Todo, and the next run starts a new branch from main ("A draft stack" step 5)."""
    issues = list(issues)
    open_keys = {str(i["identifier"]).upper() for i in issues}
    found: list[Case] = []
    for issue in in_state(issues, "In Progress"):
        own = pull_requests_of(str(issue["identifier"]), pulls)
        if not own:
            if not draft_stack(issue):
                found.append(case(issue, "no open pull request"))
            else:
                base = draft_stack_base(issue)
                made = when((draft_stack_mark(issue) or {}).get("created"))
                linked = {str(b["key"]).upper(): b.get("state") for b in issue.get("blocked_by", [])}
                gone = linked[base] in closed if base in linked else base not in open_keys
                if base and gone and made is not None and now - made > STALE_PUSH:
                    if linked.get(base) in canceled or linked.get(base) in duplicate:
                        reason = (f"draft stack on {base}, which was {'canceled' if linked[base] in canceled else 'closed as a duplicate'}: write `Draft stack ended on {base}` (the branch "
                                  "holds its commits), go back to Todo and stop: the next run starts a new branch from main")
                    else:
                        reason = f"draft stack on {base}, which is closed: open the pull request"
                    found.append(case(issue, reason))
            continue
        pushes = [t for pull in own if (t := last_push(pull)) is not None]
        if pushes and now - max(pushes) > STALE_PUSH:
            numbers = ", ".join(f"#{pull.get('number')}" for pull in own)
            hours = int((now - max(pushes)).total_seconds() // 3600)
            found.append(case(issue, f"no push for {hours} hours ({numbers})"))
    return found


def open_blockers(issue: Mapping[str, Any], closed: Collection[str]) -> list[str]:
    return [str(b["key"]) for b in issue.get("blocked_by", []) if b.get("state") not in closed]


def backlog_unblocked(issues: Iterable[Mapping[str, Any]], closed: Collection[str],
                      canceled: Collection[str] = ()) -> list[Case]:
    """An issue in Backlog that has blockers, all of them closed (`closed`: the team's completed and canceled states). A
    canceled blocker (`canceled`: the team's states of type `canceled`; Duplicate is no such state) can void the issue's
    premise, so the reason asks a person to check it."""
    found: list[Case] = []
    for issue in in_state(issues, "Backlog"):
        blockers = issue.get("blocked_by", [])
        if blockers and not open_blockers(issue, closed):
            keys = ", ".join(f"{b['key']} ({b.get('state')})" for b in blockers)
            gone = [str(b["key"]) for b in blockers if b.get("state") in canceled]
            if gone:
                gone_keys = ", ".join(f"{b['key']} ({b.get('state')})" for b in blockers if b.get("state") in canceled)
                others = ", ".join(f"{b['key']} ({b.get('state')})" for b in blockers if b.get("state") not in canceled)
                reason = f"a blocker was canceled: {gone_keys}; check that the issue still holds, or cancel it"
                found.append(case(issue, reason + (f". Other blockers: {others}" if others else "")))
            else:
                found.append(case(issue, "every blocker is closed: " + keys))
    return found


def backlog_untriggered(issues: Iterable[Mapping[str, Any]]) -> list[Case]:
    """An issue in Backlog with no blocker and no `Take it when:` line. Whether a trigger is one that a person can check is
    the session's judgment, not this check's."""
    return [case(issue, "no blocker and no `Take it when:` line") for issue in in_state(issues, "Backlog")
            if not issue.get("blocked_by") and not has_trigger(issue)]


def without_source(text: str) -> str:
    """The text with each parenthesis group (also a nested one) left out. A markdown link keeps its target, unless the
    link is itself inside a group."""
    text = LINK_TARGET.sub(r" \1 ", text)
    while (new := SOURCE.sub(" ", text)) != text:
        text = new
    return text


def trigger_lines(issue: Mapping[str, Any]) -> list[str]:
    """The text of each `Take it when:` line of the issue, also the bold `**Take it when:**`, with each parenthesis group
    left out (`without_source`): it names the line's source (`(the triage, 2026-11-08)`, `(KEY, phase b)`), not its trigger."""
    return [without_source(line.lstrip().lstrip("*").removeprefix(TRIGGER)) for line in lines(issue)
            if line.lstrip().lstrip("*").startswith(TRIGGER)]


def trigger_keys(issue: Mapping[str, Any]) -> list[str]:
    """The issue keys that the issue's trigger lines name, as a key or as a Linear issue link, each once, in order, with
    the issue's own key left out. A link's slug is no key."""
    found: list[str] = []
    for text in trigger_lines(issue):
        found += LINEAR_LINK.findall(text)
        found += [m.group(1) for m in KEY.finditer(URL.sub(" ", text))]
    own = str(issue["identifier"]).upper()
    return [k for k in dict.fromkeys(f.upper() for f in found) if k != own]


def backlog_due(issues: Iterable[Mapping[str, Any]], states: Mapping[str, str], closed: Collection[str],
                canceled: Collection[str], today: date) -> list[Case]:
    """An issue in Backlog whose `Take it when:` line names a date that is past, or an issue (`states`: key to state name,
    for each key that the read found; a key that is not in it gives no case) in a closed state. A canceled issue can void
    the premise, so its reason asks a person to check it, as `backlog_unblocked` does. A date of today or later is no
    case, and neither is a date right after "after" or "since" (a lower bound). A date or a key inside parentheses is the
    line's source, not its trigger: no case. Triggers of another kind (an event, a number) are the session's check."""
    found: list[Case] = []
    for issue in in_state(issues, "Backlog"):
        reasons = []
        for text in trigger_lines(issue):
            reasons += [f"its trigger names {d}, which is past" for d in DATE.findall(LOWER_BOUND.sub(" ", text))
                        if (day := _day(d)) is not None and day < today]
        for key in trigger_keys(issue):
            state = states.get(key)
            if state in canceled:
                reasons.append(f"its trigger names {key}, which was canceled: keep, rewrite or cancel this issue")
            elif state in closed:
                reasons.append(f"its trigger names {key}, which is {state}")
        if reasons:
            found.append(case(issue, "; ".join(dict.fromkeys(reasons))))
    return found


def _day(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def fast_lane_broken(issues: Iterable[Mapping[str, Any]]) -> list[Case]:
    """An issue in Todo with `fast-lane` that fails a rule of agents/README.md "The fast lane" that data can check: its size
    XS or S (rule 3), no `hands-off` (rule 5), an origin line (rule 1), an empty "Needs the owner" (rule 4). Rule 2 (the
    issue it came from had no `fast-lane`) and the owner's files of rule 4 need the diff or the origin: the session's."""
    found: list[Case] = []
    for issue in in_state(issues, "Todo"):
        if FAST_LANE not in issue.get("labels", []):
            continue
        failed = []
        if issue.get("size") not in FAST_SIZES:
            failed.append(f"size {issue.get('size') or 'none'}, not XS or S")
        if HANDS_OFF in issue.get("labels", []):
            failed.append("hands-off")
        if not origin_line(issue):
            failed.append("no origin line (`Found in KEY`, `From: ...`) first")
        if needs_owner(issue):
            failed.append("\"Needs the owner\" is not empty")
        if failed:
            found.append(case(issue, "; ".join(failed)))
    return found


def linked(issue: Mapping[str, Any]) -> set[str]:
    """The keys that a blocked-by, blocks or related link joins to the issue."""
    return {str(o.get("key")) for kind in ("blocked_by", "blocks", "related") for o in issue.get(kind) or []}


def related_missing(issues: Iterable[Mapping[str, Any]]) -> list[Case]:
    """Issues that can run (`ACTIVE`, not `hands-off`, not an older `Question:`) whose texts name a file in common (`paths`: no
    document), with no link between them. The orchestrator runs two issues apart only by a blocked-by or related link and
    by the Area: it reads no path. One case for each issue with the newer issues it shares a file with, so a group of N
    issues gives N - 1 cases, not a case for each pair."""
    near = sorted((i for i in issues if i.get("state") in ACTIVE and makes_pull_request(i)), key=number)
    named = {str(i["identifier"]): set(paths(i)) for i in near}
    found: list[Case] = []
    for n, issue in enumerate(near):
        key = str(issue["identifier"])
        shared: dict[str, set[str]] = {}
        for other in near[n + 1:]:
            them = str(other["identifier"])
            if (common := named[key] & named[them]) and them not in linked(issue) and key not in linked(other):
                shared[them] = common
        if shared:
            files = ", ".join(f"`{p}`" for p in sorted(set().union(*shared.values())))
            others = ", ".join(shared)
            found.append(case(issue, f"names {files} as {others} {'does' if len(shared) == 1 else 'do'}, with no link: "
                                     f"propose `related` to {others}"))
    return found


def related_without_file(issues: Iterable[Mapping[str, Any]]) -> list[Case]:
    """A related link between two issues that can run (`ACTIVE`, not `hands-off`, not an older `Question:`) whose texts name
    no file in common (`paths`: no document). The orchestrator reads a related link as a lock, so such a link holds an issue
    for nothing, and Linear makes one for each issue key in a text. A pair in which one issue names no path is no case: its
    text may only be unwritten. One case for each issue, on the lower number of the pair, with the newer issues it is
    linked to."""
    near = {str(i["identifier"]): i for i in issues if i.get("state") in ACTIVE and makes_pull_request(i)}
    named = {key: set(paths(i)) for key, i in near.items()}
    found: list[Case] = []
    for key, issue in sorted(near.items(), key=lambda kv: number(kv[1])):
        side = {str(o.get("key")) for o in issue.get("related") or []}
        others = sorted((k for k, o in near.items() if number(o) > number(issue)
                         and (k in side or key in {str(r.get("key")) for r in o.get("related") or []})
                         and named[key] and named[k] and not named[key] & named[k]), key=lambda k: number(near[k]))
        if others:
            found.append(case(issue, f"a related link to {', '.join(others)} with no file in common: name the file in both "
                                     "texts, or remove the link"))
    return found


def wrong_team(issues: Iterable[Mapping[str, Any]], loop_file: Callable[[str], bool] | None) -> list[Case]:
    """In a product, an issue in Triage or Todo whose text names a file of the loop (`loop_file`: the product's
    `.workflow/loop-files.txt` names it; a document counts, as a brief or a skill): a change there is a pull request in the
    loop's repository, so the issue goes to
    the loop's team (agents/implementer-cases.md "The loop's files"). Only those two states: a wrong team comes in at the filing,
    and an older issue that names such a file only to put it out of scope would come back at each triage. Whether the
    issue changes the file is the session's judgment. None: the team is the loop's, or its repository is not known."""
    if loop_file is None:
        return []
    found: list[Case] = []
    for issue in sorted((i for i in issues if i.get("state") in ("Triage", "Todo")), key=number):
        if own := [p for p in paths(issue, documents=True) if loop_file(p)]:
            files = ", ".join(f"`{p}`" for p in own)
            found.append(case(issue, f"names the loop's files ({files}): when it changes them, file it in the loop's team "
                                     "and cancel it here"))
    return found


def todo_large(issues: Iterable[Mapping[str, Any]]) -> list[Case]:
    """An issue in Todo of size L: no run starts it (agents/README.md "What can start now"), so it waits with no sign."""
    return [case(issue, "size L: no run starts it; the planner splits it") for issue in in_state(issues, "Todo")
            if issue.get("size") == "L" and makes_pull_request(issue)]


def decision_unanswered(issues: Iterable[Mapping[str, Any]]) -> list[Case]:
    """An issue in Triage or Todo with a section "Decision" and no answer: it belongs in Decide (DECISIONS.md "Two states
    wait on the owner"), and a run that the orchestrator starts on it in Todo only moves it back there."""
    return [case(issue, "a section Decision with no answer: move it to Decide, or write the answer (`The owner's call, "
                        "DATE: ...`)")
            for issue in sorted((i for i in issues if i.get("state") in ("Triage", "Todo")), key=number)
            if decision_open(issue)]


def hands_off_stale(issues: Iterable[Mapping[str, Any]], mise_tasks: Collection[str] | None,
                    owlcode_commands: Collection[str] | None) -> list[Case]:
    """An open issue with `hands-off` whose text or comments name `mise run TASK` with a TASK that `mise_tasks` lacks, or
    `owlcode WORD` with a WORD that `owlcode_commands` lacks: the owner cannot do such a step as written. None for either
    collection: the repository has no such list, so that part gives no case."""
    found: list[Case] = []
    for issue in sorted((i for i in issues if HANDS_OFF in i.get("labels", [])), key=number):
        text = "\n".join([str(issue.get("description") or ""), *(str(c.get("body") or "") for c in issue.get("comments") or [])])
        reasons: list[str] = []
        if mise_tasks is not None:
            gone = dict.fromkeys(t for m in MISE_RUN.findall(text) if (t := m.rstrip(".:-")) and t not in mise_tasks)
            reasons += [f"names `mise run {t}`, which no task has" for t in gone]
        if owlcode_commands is not None:
            gone = dict.fromkeys(w for w in OWLCODE_WORD.findall(text) if w not in owlcode_commands and w not in OWLCODE_BUILTIN)
            reasons += [f"names `owlcode {w}`, which is no command" for w in gone]
        if reasons:
            found.append(case(issue, "; ".join(reasons)))
    return found


CHECKS: dict[str, str] = {
    "triage_unset": "an issue in Triage with no priority, or no size when it becomes a pull request",
    "area_count": "an open issue with no Area label, or more than one",
    "in_progress_idle": "an issue in In Progress with no pull request, or no push in 24 hours, or a draft stack whose base issue is closed (a canceled or duplicate base: its own reason)",
    "backlog_unblocked": "an issue in Backlog whose blockers are all closed",
    "backlog_untriggered": "an issue in Backlog with no blocker and no `Take it when:` line",
    "backlog_due": "an issue in Backlog whose `Take it when:` line names a past date or a closed issue",
    "fast_lane_broken": "an issue in Todo with `fast-lane` that fails a rule of the fast lane that data can check",
    "related_missing": "two issues that can run and name a file in common (no document), with no link between them",
    "related_without_file": "two issues that can run with a related link and no file in common in their texts (no document; an issue that names no file is no case)",
    "wrong_team": "in a product, an issue in Triage or Todo that names a file of the loop (with the team's repository only)",
    "todo_large": "an issue in Todo of size L",
    "decision_unanswered": "an issue in Triage or Todo with a section Decision and no answer to it",
    "hands_off_stale": "an open `hands-off` issue that names a `mise run` task or an `owlcode` command that does not exist (reads only the `mise.toml` and `bin/owlcode` of the checkout that runs it: a team of another repository gets no case, and a checkout with no `bin/owlcode` gets no `owlcode` case)",
}


def report(issues: Sequence[Mapping[str, Any]], pulls: Sequence[Mapping[str, Any]], areas: Collection[str],
           closed: Collection[str], now: datetime, canceled: Collection[str] = (),
           loop_file: Callable[[str], bool] | None = None,
           trigger_states: Mapping[str, str] | None = None, mise_tasks: Collection[str] | None = None,
           owlcode_commands: Collection[str] | None = None,
           duplicate: Collection[str] = ()) -> dict[str, Any]:
    """Every issue in Triage in full, and the cases of each check (an empty list when it found none), with what was read.
    `loop_file` tells a file of the loop in a product (`wrong_team`). `trigger_states` is the state of each issue that a
    Backlog trigger names and that is not open (`backlog_due`). `mise_tasks` and `owlcode_commands` are the repository's
    task names and `owlcode` commands (`hands_off_stale`); None: not known. `duplicate` is the team's states of type
    `duplicate`: a draft stack on a base in one of them gets the canceled reason (`in_progress_idle`)."""
    found: dict[str, list[Case]] = {
        "triage_unset": triage_unset(issues),
        "area_count": area_count(issues, areas),
        "in_progress_idle": in_progress_idle(issues, pulls, now, closed, canceled, duplicate),
        "backlog_unblocked": backlog_unblocked(issues, closed, canceled),
        "backlog_untriggered": backlog_untriggered(issues),
        "backlog_due": backlog_due(issues, {**{str(i["identifier"]): str(i["state"]) for i in issues}, **(trigger_states or {})},
                                   closed, canceled, now.date()),
        "fast_lane_broken": fast_lane_broken(issues),
        "related_missing": related_missing(issues),
        "related_without_file": related_without_file(issues),
        "wrong_team": wrong_team(issues, loop_file),
        "todo_large": todo_large(issues),
        "decision_unanswered": decision_unanswered(issues),
        "hands_off_stale": hands_off_stale(issues, mise_tasks, owlcode_commands),
    }
    return {"read": {"open_issues": len(issues), "open_pull_requests": len(pulls), "at": now.isoformat(timespec="seconds")},
            "triage": in_state(issues, "Triage"),
            "checks": {name: {"rule": rule, "cases": found[name]} for name, rule in CHECKS.items()}}
