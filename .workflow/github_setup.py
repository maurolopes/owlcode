#!/usr/bin/python3 -I
"""`owlcode github-setup`: a product's GitHub repository set up the way the loop needs it (agents/README.md "Setting up a
product", step 3). One of the owner's Mac tools: it runs from this repository's checkout, never from a product's copy
(`.workflow/loop-files.txt` leaves it out).

    owlcode github-setup OWNER/REPO [--create] [--check NAME]... [--no-checks] [--approvals N] [--dismiss-stale]
                         [--code-owners] [--bypass-admin] [--auto-merge] [--app SLUG]... [--variable NAME=VALUE]...
                         [--dry-run] [--no-browser]

What it does, each step safe to run again:

1. With --create, makes the repository (private) when it does not exist yet.
2. Merges: merge commits only (the commits are the record; no squash, no rebase), head branches deleted after a merge,
   auto-merge off unless --auto-merge (no agent merges by hand: the loop's review workflow turns on auto-merge after an
   approve, so a product on the loop needs --auto-merge).
3. A ruleset "main" on the default branch: a pull request for every change, no deletion, no force-push, merge commits
   as the only method. With --check NAME, those status checks are required. The branch need not be up to date
   (agents/README.md "The guards": pull requests merge in parallel, and nothing merges main into a pull request that is
   only behind). The agents' reviewer gates the merge with a check, not an approval: --check verdict, the check its
   review workflow reports (green on approve). A GitHub App's approve never counts toward --approvals, since GitHub
   counts approvals from accounts with push access only (measured 2026-10-25). With --approvals N the pull request
   needs N approving reviews from people with push access; --dismiss-stale dismisses them on a push; --code-owners
   requires the owners that CODEOWNERS names for the files that shape the gates and the rules. The loop does not
   recommend it (the owner's call, 2026-12-08): the check `verdict` is the guard of those files, and the owner's label
   `owner-approved` alone merges them, which the code owner review would hold for a second step. Without the flag the
   step turns an existing code owner review off, and prints that it does. Nobody is on the bypass
   list (so no agent's GitHub App can push to main) unless --bypass-admin puts the repository admin role there with the
   mode `pull_request`: the owner can then merge a pull request by hand past the rules, recorded as a bypass, and a
   direct push to main is refused for everyone. An admin role on the list with another mode (`always`) is corrected to
   `pull_request`, with the flag or without it (OWL-237). Rulesets on a private repository need a paid plan
   (GitHub Pro for a personal account). When the ruleset exists, the script reads it in full and changes only its own
   rules (deletion, non_fast_forward, pull_request, required_status_checks). Without --check, the required checks stay
   as they are; --check replaces them; --no-checks removes them. Other rules and other bypass actors stay as they are,
   and the script names them. It prints each rule and check that it adds or removes. When nothing differs, it prints
   "ruleset: unchanged" and sends nothing.
4. The agents' GitHub Apps, each --app SLUG (the product's implementer and reviewer apps: agents/README.md "Setting up a
   product", step 1). GitHub accepts a change to an app's installation only from a classic personal access token, which
   reaches every repository the owner has. So the script opens each app's installation page instead, where the owner
   ticks the repository once. --no-browser prints the addresses only.
5. With --variable NAME=VALUE, an Actions variable of the repository: made, or changed when its value differs. A variable
   is public, so the script prints it (an app's Client ID, such as `REVIEWER_APP_CLIENT_ID`: an ID is no secret, and a
   secret's value would be masked in every log). Never a secret: the script takes none, and the owner sets one from a
   terminal (agents/README.md "Setting up a product", step 1).

6. For a public repository whose workflows run on `pull_request_target`: an Actions policy that allows that event for
   those files. Since 2026-12-02 GitHub blocks the event on a public repository with no policy of its own (the run ends
   with `startup_failure` and no log). The script lists the workflow files of the default branch whose `on:` names the
   event, and makes the policy "allow pull_request_target" (rule `restrict_action_events`), or sets the files of the
   policy that already allows the event. A private repository, or no such workflow: it prints why it does nothing.

7. The loop's labels (OWL-238), from the one list `LABELS` of this file: each label's name, color and description. The six labels
   of an action of the owner (`owner-approval-needed`, `merge-needed`, `patch-needed`, `rerun-needed`,
   `review-start-needed`, `move-issue-to-todo`), `decide`, `owner-approved`, `apply-workflow-patch`, `recheck`, and one label
   for each Area (the default areas, or the JSON object of the file that LINEAR_AREAS_FILE names, as `.github/linear.py` reads it). The
   script reads the repository's labels first, makes each one that is missing, and sets the color and the description of one that
   differs. It never deletes a label, and it leaves a label that is not in the list as it is. A label of RETIRED_LABELS (`merge`,
   the old label of an action of the owner) that the repository still has is listed for the owner to delete by hand. A second run prints "labels: unchanged".

It talks to GitHub through `gh api` (the owner's `gh auth login`), so it holds no token of its own. --dry-run reads the
current state and prints what it would change, and changes nothing. Standard library only; Python 3.9
(`/usr/bin/python3`) and newer.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import urllib.parse
import webbrowser
from collections.abc import Mapping
from typing import Any

RULESET = "main"

POLICY = "allow pull_request_target"
EVENT = "pull_request_target"
API_VERSION = ["-H", "X-GitHub-Api-Version: 2026-03-10"]  # the Actions policies exist in this version of the REST API

# The loop's GitHub labels: (name, color, description). GitHub keeps a description to 100 characters at most. The colors of the states
# of Linear (`.github/linear.py` COLORS) where a label stands for a state.
LABELS: tuple[tuple[str, str, str], ...] = (
    ("owner-approval-needed", "eb5757", "The owner reads the change, then adds owner-approved"),
    ("merge-needed", "eb5757", "The owner merges this approved workflow change on GitHub"),
    ("patch-needed", "eb5757", "The owner reads the workflow patch, then adds apply-workflow-patch"),
    ("rerun-needed", "eb5757", "The owner reruns the failed job that the comment names"),
    ("review-start-needed", "eb5757", "The owner marks the pull request ready, or starts the review by hand"),
    ("move-issue-to-todo", "eb5757", "No session took the fix. Move the issue to Todo: the orchestrator starts a new session"),
    ("decide", "f2994a", "The pull request waits for the owner's choice (the issue is in Decide)"),
    ("owner-approved", "4cb782", "The owner accepts this pull request: the check verdict passes for its head"),
    ("apply-workflow-patch", "bb87fc", "The owner has read the patch: its workflow pushes it to the branch"),
    ("recheck", "95a2b3", "The review watchdog starts a new run of the gates with this label"),
)
# The labels that the loop no longer uses (OWL-240): the script lists each one that the repository has, and the owner deletes it.
RETIRED_LABELS = ("merge",)
# The default Area labels (`.github/linear.py` DEFAULT_AREAS and COLORS), with a description short enough for GitHub
AREA_LABELS: dict[str, tuple[str, str]] = {
    "backend": ("26b5ce", "The server's code: the logic, the store, the API, the emails"),
    "frontend": ("bb87fc", "The browser app: the pages, the styles, the browser tests"),
    "workflow": ("f2c94c", "How changes are made: agents/, .github/, the hooks, the gates, the skills"),
    "infra": ("4cb782", "The deploy, the servers, the backups and the outside services"),
    "orchestrator": ("d97757", "orchestrator/: the process that starts the runs"),
    "docs": ("95a2b3", "Markdown only: the rules, the decisions, the plans"),
    "business": ("f2994a", "No code: legal, tax, accounts, the launch, the owner's own use"),
}
LABEL_TEXT_MAX = 100
AREA_COLOR = "4ea7fc"

# The repository admin role: the owner. The mode `pull_request` lets the admin merge a pull request past the rules, and
# GitHub refuses a direct push to main. The mode `always` lets any token of the owner's account push to main (OWL-237).
ADMIN = {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}


def _is_admin(actor: dict[str, Any]) -> bool:
    return actor.get("actor_type") == ADMIN["actor_type"] and actor.get("actor_id") == ADMIN["actor_id"]


def merges(auto_merge: bool) -> dict[str, Any]:
    return {
        "allow_merge_commit": True,
        "allow_squash_merge": False,
        "allow_rebase_merge": False,
        "delete_branch_on_merge": True,
        "allow_auto_merge": auto_merge,
    }


class Failed(Exception):
    """A step that cannot go on: the message says why and what to do."""


def gh(*args: str, body: dict[str, Any] | None = None, allow_404: bool = False) -> Any:
    """`gh api` with a JSON body on stdin; the parsed reply, or None for an empty one (or a 404 when allowed)."""
    cmd = ["gh", "api", *args]
    if body is not None:
        cmd += ["--input", "-"]
    done = subprocess.run(cmd, input=json.dumps(body) if body is not None else None, capture_output=True, text=True, check=False)
    if done.returncode:
        said = (done.stdout or done.stderr).strip()
        if allow_404 and '"status":"404"' in said.replace(" ", ""):
            return None
        if "ruleset" in " ".join(args) and "upgrade" in said.lower():
            raise Failed("GitHub refused the ruleset: rulesets on a private repository need a paid plan (GitHub Pro).")
        raise Failed(f"gh api {' '.join(args)} failed: {said[:400]}")
    return json.loads(done.stdout) if done.stdout.strip() else None


def ruleset(checks: list[str], approvals: int = 0, dismiss_stale: bool = False, code_owners: bool = False,
            bypass_admin: bool = False) -> dict[str, Any]:
    rules: list[dict[str, Any]] = [
        {"type": "deletion"},
        {"type": "non_fast_forward"},
        {"type": "pull_request", "parameters": {
            "required_approving_review_count": approvals,  # 0: the owner merges their own; an app's approve never counts toward N
            "dismiss_stale_reviews_on_push": dismiss_stale,
            "require_code_owner_review": code_owners,
            "require_last_push_approval": False,
            "required_review_thread_resolution": False,
            "allowed_merge_methods": ["merge"],
        }},
    ]
    if checks:
        rules.append({"type": "required_status_checks", "parameters": {
            "strict_required_status_checks_policy": False,  # no up-to-date branch: pull requests merge in parallel
            "do_not_enforce_on_create": False,
            "required_status_checks": [{"context": c} for c in checks],
        }})
    return {"name": RULESET, "target": "branch", "enforcement": "active", "bypass_actors": [dict(ADMIN)] if bypass_admin else [],
            "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}}, "rules": rules}


def step_create(repo: str, create: bool, dry: bool) -> dict[str, Any] | None:
    info = gh(f"repos/{repo}", allow_404=True)
    if info is not None:
        print(f"repository: {repo} exists ({'private' if info.get('private') else 'PUBLIC'})")
        return dict(info)
    if not create:
        raise Failed(f"{repo} does not exist (or gh cannot see it): --create makes it, private")
    print(f"repository: {repo} does not exist; {'would create' if dry else 'creating'} it, private")
    if dry:
        return None
    done = subprocess.run(["gh", "repo", "create", repo, "--private"], capture_output=True, text=True, check=False)
    if done.returncode:
        raise Failed(f"gh repo create failed: {(done.stderr or done.stdout).strip()[:400]}")
    return dict(gh(f"repos/{repo}"))


def step_merges(repo: str, info: dict[str, Any] | None, auto_merge: bool, dry: bool) -> None:
    current = info or {}
    change = {k: v for k, v in merges(auto_merge).items() if current.get(k) != v}
    if not change:
        print(f"merges: already merge commits only, branches deleted after a merge, auto-merge {'allowed' if auto_merge else 'off'}")
        return
    for k, v in change.items():
        print(f"merges: {k} {current.get(k)} -> {v}")
    if not dry:
        gh(f"repos/{repo}", "--method", "PATCH", body=change)


MANAGED = ("deletion", "non_fast_forward", "pull_request", "required_status_checks")  # the rule types this script sets
CHECKS = "required_status_checks"


def _rule(rules: list[dict[str, Any]], kind: str) -> dict[str, Any] | None:
    return next((r for r in rules if r.get("type") == kind), None)


def _checks(rules: list[dict[str, Any]]) -> list[str]:
    rule = _rule(rules, CHECKS)
    if rule is None:
        return []
    return [str(c.get("context")) for c in rule.get("parameters", {}).get("required_status_checks", [])]


def _code_owner_review(rules: list[dict[str, Any]]) -> bool:
    """Whether the pull request rule of `rules` requires the review of the code owners."""
    rule = _rule(rules, "pull_request")
    return bool(rule and rule.get("parameters", {}).get("require_code_owner_review"))


def merge_ruleset(current: dict[str, Any] | None, checks: list[str], no_checks: bool, approvals: int = 0,
                  dismiss_stale: bool = False, code_owners: bool = False, bypass_admin: bool = False) -> dict[str, Any]:
    """The ruleset to send: a new one from `ruleset`, or `current` with only this script's rules set.

    Without `checks` and without `no_checks`, the current required checks stay. `checks` replaces them; `no_checks`
    removes the rule. A rule type outside MANAGED, other bypass actors and the extra branch patterns stay as they are;
    `bypass_admin` adds the repository admin role to the bypass list (and never removes it: the owner does that by hand).
    An admin role already on the list gets the mode `pull_request`, with `bypass_admin` or without it.
    """
    wanted = ruleset(checks, approvals, dismiss_stale, code_owners, bypass_admin)
    if current is None:
        return wanted
    ours = wanted["rules"]
    rules: list[dict[str, Any]] = []
    for rule in current.get("rules", []):
        kind = rule.get("type")
        if kind not in MANAGED:
            rules.append(rule)  # the owner's own rule: kept as it is
            continue
        if kind == CHECKS:
            if no_checks:
                continue
            if not checks:
                rules.append(rule)  # no --check: the current checks stay
                continue
        want = _rule(ours, str(kind))
        if want is None:
            continue
        # Keep the parameters this script does not set (GitHub adds new ones over time).
        params = {**rule.get("parameters", {}), **want.get("parameters", {})}
        if kind == CHECKS:
            known = {c.get("context"): c for c in rule.get("parameters", {}).get("required_status_checks", [])}
            params["required_status_checks"] = [known.get(c, {"context": c}) for c in checks]
        rules.append({"type": kind, "parameters": params} if params else {"type": kind})
    have = {r.get("type") for r in rules}
    rules += [r for r in ours if r["type"] not in have and not (r["type"] == CHECKS and no_checks)]
    ref = current.get("conditions", {}).get("ref_name", {})
    include = list(ref.get("include", []))
    if "~DEFAULT_BRANCH" not in include:
        include.append("~DEFAULT_BRANCH")
    # The admin role on the list always gets the mode `pull_request`, with the flag or without it (OWL-237).
    bypass = [{**a, "bypass_mode": ADMIN["bypass_mode"]} if _is_admin(a) else a for a in current.get("bypass_actors", [])]
    if bypass_admin and not any(_is_admin(a) for a in bypass):
        bypass.append(dict(ADMIN))
    return {"name": RULESET, "target": "branch", "enforcement": "active",
            "bypass_actors": bypass,
            "conditions": {"ref_name": {"include": include, "exclude": list(ref.get("exclude", []))}}, "rules": rules}


def _canon(rule: dict[str, Any]) -> str:
    return json.dumps(rule, sort_keys=True)


def ruleset_changes(current: dict[str, Any] | None, wanted: dict[str, Any]) -> list[str]:
    """One line for each difference between the current ruleset and the wanted one; empty when they are the same."""
    cur = current or {"rules": [], "bypass_actors": [], "conditions": {}, "enforcement": None}
    lines: list[str] = []
    if current is not None and cur.get("enforcement") != wanted["enforcement"]:
        lines.append(f"enforcement {cur.get('enforcement')} -> {wanted['enforcement']}")
    if current is not None and cur.get("conditions", {}).get("ref_name") != wanted["conditions"]["ref_name"]:
        lines.append(f"branches {cur.get('conditions', {}).get('ref_name')} -> {wanted['conditions']['ref_name']}")
    old_rules, new_rules = list(cur.get("rules", [])), list(wanted["rules"])
    for kind in dict.fromkeys([str(r.get("type")) for r in old_rules + new_rules]):
        before = sorted(_canon(r) for r in old_rules if r.get("type") == kind)
        after = sorted(_canon(r) for r in new_rules if r.get("type") == kind)
        if before == after:
            continue
        if not before:
            lines.append(f"adds rule {kind}")
        elif not after:
            lines.append(f"removes rule {kind}")
        elif kind != CHECKS:
            lines.append(f"changes rule {kind}")
    if _code_owner_review(old_rules) != _code_owner_review(new_rules):
        lines.append(f"{'adds' if _code_owner_review(new_rules) else 'removes'} the code owner review (the check verdict is the guard of a code owner's file)")
    old_checks, new_checks = _checks(old_rules), _checks(new_rules)
    lines += [f"adds check {c}" for c in new_checks if c not in old_checks]
    lines += [f"removes check {c}" for c in old_checks if c not in new_checks]
    if _rule(old_rules, CHECKS) and _rule(new_rules, CHECKS) and old_checks == new_checks and \
            _canon(_rule(old_rules, CHECKS) or {}) != _canon(_rule(new_rules, CHECKS) or {}):
        lines.append(f"changes rule {CHECKS}")
    old_bypass, new_bypass = list(cur.get("bypass_actors", [])), list(wanted["bypass_actors"])
    old_admin = next((a for a in old_bypass if _is_admin(a)), None)
    new_admin = next((a for a in new_bypass if _is_admin(a)), None)
    if old_admin and new_admin and old_admin.get("bypass_mode") != new_admin.get("bypass_mode"):
        lines.append(f"the admin role bypasses through a pull request only (was: {old_admin.get('bypass_mode')})")
        # The mode is said; the rest of the list is compared with the admin's mode set to the wanted one.
        old_bypass = [{**a, "bypass_mode": new_admin.get("bypass_mode")} if _is_admin(a) else a for a in old_bypass]
    if sorted(map(_canon, old_bypass)) != sorted(map(_canon, new_bypass)):
        lines.append("changes the bypass list")
    return lines


def kept_by_owner(wanted: dict[str, Any]) -> list[str]:
    """The parts of the ruleset that this script does not manage and keeps as they are."""
    lines = [f"keeps rule {r.get('type')} (not managed by this script)" for r in wanted["rules"] if r.get("type") not in MANAGED]
    others = [a for a in wanted["bypass_actors"] if (a.get("actor_type"), a.get("actor_id")) != (ADMIN["actor_type"], ADMIN["actor_id"])]
    if others:
        who = ", ".join(f"{a.get('actor_type')} {a.get('actor_id')}" for a in others)
        lines.append(f"keeps the bypass list ({who}; not managed by this script)")
    return lines


def step_ruleset(repo: str, checks: list[str], no_checks: bool, dry: bool, approvals: int = 0, dismiss_stale: bool = False,
                 code_owners: bool = False, bypass_admin: bool = False) -> None:
    listed = gh(f"repos/{repo}/rulesets", allow_404=True) or []
    same = next((r for r in listed if r.get("name") == RULESET), None)
    current = dict(gh(f"repos/{repo}/rulesets/{same['id']}")) if same else None  # the list holds no rules
    wanted = merge_ruleset(current, checks, no_checks, approvals, dismiss_stale, code_owners, bypass_admin)
    for line in kept_by_owner(wanted):
        print(f"ruleset: {line}")
    changes = ruleset_changes(current, wanted)
    if not changes:
        print(f"ruleset: unchanged (required checks: {', '.join(_checks(wanted['rules'])) or 'none'})")
        return
    verb = ("would update" if dry else "updating") if current else ("would create" if dry else "creating")
    print(f"ruleset: {verb} '{RULESET}'")
    for line in changes:
        print(f"ruleset:   {line}")
    if dry:
        return
    if current:
        gh(f"repos/{repo}/rulesets/{current['id']}", "--method", "PUT", body=wanted)
    else:
        gh(f"repos/{repo}/rulesets", "--method", "POST", body=wanted)
    if checks:
        print("ruleset: a required check that no workflow reports leaves every pull request waiting; add the workflow first")


def uses_event(text: str) -> bool:
    """True when the top-level `on:` of a workflow file names EVENT (standard library only: no YAML parser)."""
    block: list[str] = []
    inside = False
    for line in text.splitlines():
        if re.match(r"""^["']?on["']?\s*:""", line):
            inside = True
            block.append(line.split(":", 1)[1])
        elif inside and (not line.strip() or line[0] in " \t#-"):
            block.append(line)
        elif inside:
            break
    return any(re.search(rf"(?<![\w-]){EVENT}(?![\w-])", re.sub(r"#.*", "", b)) for b in block)


def event_workflows(repo: str) -> list[str]:
    """The paths of the workflow files on the default branch whose `on:` names EVENT."""
    listed = gh(f"repos/{repo}/contents/.github/workflows", allow_404=True) or []
    paths = []
    for entry in listed:
        path = str(entry.get("path", ""))
        if entry.get("type") != "file" or not path.endswith((".yml", ".yaml")):
            continue
        file = gh(f"repos/{repo}/contents/{path}") or {}
        if uses_event(base64.b64decode(file.get("content", "")).decode("utf-8", "replace")):
            paths.append(path)
    return sorted(paths)


def _allows_event(policy: dict[str, Any]) -> bool:
    return any(r.get("type") == "restrict_action_events" and EVENT in r.get("parameters", {}).get("allowed_events", [])
               for r in policy.get("rules", []))


def step_policy(repo: str, info: dict[str, Any] | None, dry: bool) -> None:
    """The Actions policy that allows EVENT for the workflow files that use it: made, set to the files, or left."""
    if info is None or info.get("private"):
        print(f"actions policy: nothing to do ({'the repository does not exist yet' if info is None else 'a private repository needs no policy'})")
        return
    files = event_workflows(repo)
    if not files:
        print(f"actions policy: nothing to do (no workflow of the default branch runs on {EVENT})")
        return
    listed = gh(f"repos/{repo}/actions/policies", *API_VERSION, allow_404=True)
    listed = [] if listed is None else listed  # not `or []`: an empty dict is an unknown shape
    if isinstance(listed, dict):
        if not isinstance(listed.get("policies"), list):
            raise Failed(f"gh api repos/{repo}/actions/policies: the reply has no list `policies`: {str(listed)[:200]}")
        listed = listed["policies"]
    elif not isinstance(listed, list):
        raise Failed(f"gh api repos/{repo}/actions/policies: unknown reply shape: {str(listed)[:200]}")
    if not all(isinstance(p, dict) and "id" in p for p in listed):
        raise Failed(f"gh api repos/{repo}/actions/policies: unknown reply shape: {str(listed)[:200]}")
    policies = [dict(gh(f"repos/{repo}/actions/policies/{p['id']}", *API_VERSION)) for p in listed]  # the list holds no rules
    current = next((p for p in policies if _allows_event(p)), None)
    include = current.get("conditions", {}).get("workflow_path", {}).get("include", []) if current else None
    if current and sorted(include or []) == files and current.get("enforcement") == "active":
        print(f"actions policy: unchanged ('{current.get('name')}' allows {EVENT} for {', '.join(files)})")
        return
    body: dict[str, Any] = {"name": POLICY, "enforcement": "active",
                            "rules": [{"type": "restrict_action_events", "parameters": {"allowed_events": [EVENT]}}],
                            "conditions": {"workflow_path": {"include": files}}}
    if current:
        conditions = json.loads(json.dumps(current.get("conditions", {})))  # keep exclude and the other keys
        conditions.setdefault("workflow_path", {})["include"] = files
        body = {"name": current.get("name"), "enforcement": "active", "rules": current["rules"], "conditions": conditions}
        print(f"actions policy: {'would update' if dry else 'updating'} '{current.get('name')}': files {include} -> {files}")
    else:
        print(f"actions policy: {'would create' if dry else 'creating'} '{POLICY}' for {', '.join(files)}")
    if not dry:
        if current:
            gh(f"repos/{repo}/actions/policies/{current['id']}", "--method", "PUT", *API_VERSION, body=body)
        else:
            gh(f"repos/{repo}/actions/policies", "--method", "POST", *API_VERSION, body=body)


def step_variables(repo: str, variables: list[tuple[str, str]], dry: bool) -> None:
    """Each --variable NAME=VALUE as an Actions variable of the repository: made, changed when its value differs, else left.
    A variable is public, so its value is printed; a secret never passes through here."""
    for name, value in variables:
        current = gh(f"repos/{repo}/actions/variables/{name}", allow_404=True)
        if current is None:
            print(f"variable {name}: new, {value}")
            if not dry:
                gh(f"repos/{repo}/actions/variables", "--method", "POST", body={"name": name, "value": value})
        elif current.get("value") != value:
            print(f"variable {name}: {current.get('value')} -> {value}")
            if not dry:
                gh(f"repos/{repo}/actions/variables/{name}", "--method", "PATCH", body={"name": name, "value": value})
        else:
            print(f"variable {name}: already {value}")


def area_labels(environ: Mapping[str, str]) -> list[tuple[str, str, str]]:
    """The Area labels: the default areas, or the JSON object of the file that LINEAR_AREAS_FILE names (area name to text), as
    `.github/linear.py` `read_areas` reads it. A text of a file is cut to what GitHub keeps."""
    where = environ.get("LINEAR_AREAS_FILE", "")
    if not where:
        return [(name, color, text) for name, (color, text) in AREA_LABELS.items()]
    try:
        with open(where, encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError) as err:
        raise Failed(f"LINEAR_AREAS_FILE cannot be read as JSON ({err})") from None
    if not isinstance(found, dict) or not found or not all(isinstance(v, str) and k for k, v in found.items()):
        raise Failed("LINEAR_AREAS_FILE holds no JSON object of area name to text")
    out = []
    for name, text in found.items():
        out.append((str(name), AREA_LABELS.get(name, (AREA_COLOR, ""))[0], text[:LABEL_TEXT_MAX]))
    return out


def current_labels(repo: str) -> dict[str, dict[str, Any]]:
    """The repository's labels by name (lower case: GitHub keeps one label for each name whatever its case), every page."""
    found: dict[str, dict[str, Any]] = {}
    page = 1
    while True:
        rows = gh(f"repos/{repo}/labels?per_page=100&page={page}") or []
        for row in rows:
            found[str(row["name"]).lower()] = dict(row)
        if len(rows) < 100:
            return found
        page += 1


def step_labels(repo: str, info: dict[str, Any] | None, areas: list[tuple[str, str, str]], dry: bool) -> None:
    """Each label of LABELS and of the areas: made when it is missing, and its color and description set when they differ.
    Nothing is deleted. A repository that does not exist yet has no labels to read."""
    if info is None:
        print("labels: after the repository exists")
        return
    have = current_labels(repo)
    changed = 0
    for name, color, text in [*LABELS, *areas]:
        if len(text) > LABEL_TEXT_MAX:
            raise Failed(f"the description of the label {name} has {len(text)} characters: GitHub keeps {LABEL_TEXT_MAX} at most")
        row = have.get(name.lower())
        if row is None:
            print(f"label {name}: {'would make' if dry else 'making'} it ({color}, {text})")
            if not dry:
                gh(f"repos/{repo}/labels", "--method", "POST", body={"name": name, "color": color, "description": text})
            changed += 1
            continue
        diff = {k: v for k, v in (("color", color), ("description", text)) if (row.get(k) or "").lower() != v.lower()}
        if not diff:
            continue
        print(f"label {name}: {'would set' if dry else 'setting'} " + ", ".join(f"{k} {row.get(k) or 'none'} -> {v}" for k, v in diff.items()))
        if not dry:
            gh(f"repos/{repo}/labels/{urllib.parse.quote(str(row['name']), safe='')}", "--method", "PATCH", body=diff)
        changed += 1
    for name in RETIRED_LABELS:
        if name.lower() in have:
            print(f"label {name}: no longer used: delete it by hand (this script never deletes a label)")
    if not changed:
        print("labels: unchanged")


def step_apps(repo: str, apps: list[str], browser: bool, dry: bool) -> None:
    name = repo.split("/", 1)[1]
    if not apps:
        print("apps: none named (--app SLUG opens the installation page of each app, to tick the repository)")
    for slug in apps:
        url = f"https://github.com/apps/{slug}/installations/new"
        print(f"app {slug}: tick '{name}' under 'Only select repositories' and save: {url}")
        if browser and not dry:
            webbrowser.open(url)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("repo", help="OWNER/REPO")
    parser.add_argument("--create", action="store_true", help="make the repository, private, when it does not exist")
    parser.add_argument("--check", action="append", default=[], metavar="NAME",
                        help="a required status check (repeat); replaces the ruleset's current checks. Without it they stay")
    parser.add_argument("--no-checks", action="store_true", help="remove the ruleset's required status checks")
    parser.add_argument("--approvals", type=int, default=0, metavar="N", help="approving reviews a pull request needs, from people with push access (default 0); "
                             "a GitHub App's approve never counts: gate an agent reviewer with --check verdict")
    parser.add_argument("--dismiss-stale", action="store_true", help="a push dismisses the approvals of --approvals")
    parser.add_argument("--code-owners", action="store_true", help="a review from the code owners (CODEOWNERS) is required")
    parser.add_argument("--bypass-admin", action="store_true", help="the repository admin role on the bypass list, through a pull request only: the owner can merge by hand")
    parser.add_argument("--auto-merge", action="store_true", help="allow auto-merge in the repository (a tool may queue a merge)")
    parser.add_argument("--app", action="append", default=[], metavar="SLUG",
                        help="a GitHub App to install on the repository (repeat): the product's implementer and reviewer apps")
    parser.add_argument("--variable", action="append", default=[], metavar="NAME=VALUE",
                        help="an Actions variable of the repository (repeat): a public value such as an app's Client ID, never a secret")
    parser.add_argument("--dry-run", action="store_true", help="read the state and print the changes; change nothing")
    parser.add_argument("--no-browser", action="store_true", help="print the apps' addresses instead of opening them")
    args = parser.parse_args(argv)
    if args.repo.count("/") != 1:
        parser.error("REPO is OWNER/REPO")
    if args.check and args.no_checks:
        parser.error("--check and --no-checks exclude each other")
    variables: list[tuple[str, str]] = []
    for item in args.variable:
        name, sep, value = item.partition("=")
        if not sep or not value or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            parser.error(f"--variable takes NAME=VALUE, got {item!r}")
        variables.append((name, value))
    try:
        info = step_create(args.repo, args.create, args.dry_run)
        step_merges(args.repo, info, args.auto_merge, args.dry_run)
        if info is None:
            print("ruleset: after the repository exists")
            if variables:
                print("variables: after the repository exists")
        else:
            step_ruleset(args.repo, args.check, args.no_checks, args.dry_run, args.approvals, args.dismiss_stale,
                         args.code_owners, args.bypass_admin)
            step_policy(args.repo, info, args.dry_run)
            step_variables(args.repo, variables, args.dry_run)
        step_labels(args.repo, info, area_labels(os.environ), args.dry_run)
        step_apps(args.repo, args.app, not args.no_browser, args.dry_run)
    except Failed as e:
        print(f"github-setup: {e}", file=sys.stderr)
        return 1
    print("dry run: nothing changed" if args.dry_run else "done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
