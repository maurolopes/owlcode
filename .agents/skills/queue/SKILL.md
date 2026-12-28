---
name: queue
description: List everything that waits on the owner (every team of AGENTS.md "The teams"), each pull request and issue with its reason and its one action, read from GitHub and Linear only. It prints; the owner acts. Only in a session with the owner. Use when the owner says "/queue", "what waits on me?", "what do I have to do?".
---

# What waits on the owner

This skill reads and prints. It moves no issue, adds no label and merges nothing: the owner acts on each row. The rules it
reads the rows with are agents/README.md "Who moves an issue" (who acts on each case), "The guards" (the code owner's
files, the guarded files and the label `owner-approved`) and "The record" (the issue is the record). It changes no file of the repository,
so it needs no worktree.

Reach Linear with `.github/linear.py` (the key in the environment, never in a file) or with the harness's own Linear
connection. Do the same action either way. A session with the Linear keys in its environment (`LINEAR_API_KEY`, and each team's variable of AGENTS.md "The teams"; the agents' macOS user, a runner) uses `.github/linear.py` for reads and writes: it sends each team's own key. In the owner's own account (not the agents' user on the same Mac), reads go through `mise run linear:read -- COMMAND ...` (`list`, `issue`: the team's read-only key from the login keychain, in that one command's environment; any other command is refused), and writes (state, labels, `triage-set`, `create`, `link`, comments) go through the harness's Linear connection, signed in with the owner's account (agents/README.md "The record"). Never a key in a file or in the chat (AGENTS.md "Secrets"). The pull requests
come from `gh`.

## Read

Read steps 1 to 5 for each team of AGENTS.md "The teams": TEAM is the team, and REPO its repository (each `gh`
command gets `-R REPO`). A team whose key is missing (`linear.py: no VARIABLE in the environment`, which `linear:read` prints too) is one line in the report, and the other teams still show (agents/README.md "The teams").

1. The open pull requests with the label `decide` or one of
   the six labels of an action: `owner-approval-needed`, `merge-needed`, `patch-needed`, `rerun-needed`,
   `review-start-needed`, `move-issue-to-todo`: `gh pr list -R REPO --state open --label decide --limit 500 --json number,title,headRefName,url`,
   and the same with each other label (`gh pr list` reads 30 at most without `--limit`). For each one, read its reviews and comments (`gh pr view N -R REPO --json
   reviews,comments,labels,statusCheckRollup`) and the time the label went on (`gh api
   "repos/REPO/issues/N/events?per_page=100" --paginate`: the newest `labeled` event for that label). The
   issue's key is in the branch's name.
2. The open pull requests with no auto-merge whose newest comment starts "Ready to merge. It changes a workflow file"
   (`gh pr list -R REPO --state open --limit 500 --json number,title,headRefName,url,autoMergeRequest`, then each one's comments). Since OWL-239
   such a pull request carries `merge-needed` and is a row of step 1 already; one from before it has no label and its issue is in Approved, but it
   waits for the owner's merge too. Its wait counts from that comment.
3. The issues in Decide and in Owner action (`python3 .github/linear.py list TEAM --state Decide
   --state "Owner action" --since`: `--since` gives the time each one entered its state), each with its comments. An issue whose pull request is in step 1 or 2 is one row with it, not
   two.
4. For the lines under the table: `python3 .github/linear.py list TEAM --state Triage --since` and `python3
   .github/linear.py list TEAM --state Todo --since`, the second one read for the labels `fast-lane` and `hands-off`. A fast-lane issue has "no run" while it has
   no comment that starts with `Run:` (agents/implementer.md "The run line").
5. For the list "Decided for you": the issues of the team that changed in the last 7 days, in any state. Read twice, because
   a read with no `--state` gives only the open issues: `python3 .github/linear.py list TEAM --updated-since 7`, and
   `python3 .github/linear.py list TEAM --updated-since 7 --state Done --state Canceled` (the issues' comments and labels come
   with the list). Keep each one that carries the label `decided` and has a comment whose first line starts with `Decider's answer` and is younger than 7 days.

## The rows

One table for each label under the team's key, with a team that has no row left out (DECISIONS.md "Two states wait on the
owner"). The heading of a table is its action:

- **Decide** (the label `decide`): the issues in Decide and the pull requests with the label `decide`. Each row is a
  choice: the owner answers on the issue and moves it to Todo, Backlog or Canceled (or adds `owner-approved` to its pull request).
- **Read the change, then add `owner-approved`** (the label `owner-approval-needed`): an approve on a code owner's file,
  or on a guarded file whose guard check did not pass, also after a rerun.
- **Merge it on GitHub** (the label `merge-needed`): an approved workflow change. The pull requests of step 2 are rows of
  this table, with no label.
- **Read the patch, then add `apply-workflow-patch`** (the label `patch-needed`): a workflow patch that the app cannot push.
- **Rerun the failed job** (the label `rerun-needed`): failed gates on an approved head that are not the branch's fault, or
  an auto-merge that GitHub refused.
- **Start the review** (the label `review-start-needed`): no review runs on the pull request, or a ready mark failed after a
  patch. The owner marks the pull request ready, or starts the review by hand.
- **Move the issue to Todo** (the label `move-issue-to-todo`): no session took a fix (the orchestrator's escalation). The owner moves the
  issue to Todo: the orchestrator then starts a session for the fix.
- **Owner action** (no label): the rest, each an issue in Owner action whose pull request has none of the labels above.

A table with no row is left out. In each table, one row per pull request or issue, the longest wait first:

| Key | Pull request | Wait | Reason | Action |
|---|---|---|---|---|

- **Key** and **Pull request** as links (AGENTS.md "Links in a reply to the owner"); "none" when the issue has no pull
  request.
- **Wait**: since the label of the table went on, else since the "Ready to merge" comment, else since the
  issue entered Decide or Owner action, in hours and minutes.
- **Reason** and **Action**: the newest of the artifacts below decides the row. Quote the question in a few words when
  the reason is a question.

| The newest artifact | Reason | Action |
|---|---|---|
| The issue's comment "The reviewer approved PR #N. It changes files that only the owner merges", and the head's check `verdict` failed with the title "Waits for the owner's label" | An approve on a code owner's file (the files listed in the comment) | Read the change, then add the label `owner-approved` on GitHub: the check passes and auto-merge goes on (or merge it there) |
| The comment "Ready to merge. It changes a workflow file, which the app cannot merge" on the pull request (step 2) | An approved workflow change | Merge it on GitHub |
| The issue's comment "This issue waits for a fix" (the orchestrator's escalation: no session took a fix) | A fix that no session took | Move the issue to Todo: the orchestrator then starts a session for it (the label is `move-issue-to-todo`) |
| The issue's comment "The reviewer approved PR #N. Its guard check did not pass for these files", and the head's check `verdict` failed with the title "Waits for the owner's label" | An approve on a guarded file whose guard check said `yes` or `unsure`, or gave no answer (each file with the reviewer's reason) | Read the change of those files, then add the label `owner-approved` on GitHub: the check passes and auto-merge goes on (or merge it there) |
| The issue's comment "The gates passed on a rerun at ... changes a file of CODEOWNERS, so it gets no auto-merge", or "The gates passed on a rerun at ... Its guard check did not pass" (the workflow `verdict-rerun`) | An approve on a code owner's file, or on a guarded file whose guard check did not pass, its gates green after a rerun | Add the label `owner-approved` on GitHub, or merge it there |
| The issue's comment "GitHub refused to turn on auto-merge" | Auto-merge refused 5 times, or once with an answer that a new try cannot fix (its last answer, quoted) | Rerun the failed job of the workflow and run that the comment names (the review workflow or `verdict-rerun`), or merge on GitHub |
| The comment that starts "The gates failed on this approved head" (verdict.py `FAILED_GATES`) on the pull request, and the implementer's comment on the issue that the cause is outside the branch | Failed gates on an approved head, not the branch's fault | Rerun the failed job of the `gates` run on GitHub (a red `gates label run: ...` only copies the head's newest full run: rerun that full run, then the owner adds a label that no workflow or script reads (not `recheck`, `owner-approved`, `apply-workflow-patch`, `decide` or a label of the owner's action), and then removes it, to start a new label run) |
| A review whose verdict is `needs-decision` | The reviewer's question | Answer on the issue, then move it to Todo or Backlog (or Canceled, and close the pull request). When the question is a step of yours before the merge (a reading or a look at the result; a choice only in an issue filed before 2026-11-23) and nothing asks for changes, do the step and add the label `owner-approved` instead: Todo would start a run with nothing to change |
| The comment "Round N is not reviewed: three rounds is the maximum" (before 2026-11-16 "two rounds is the maximum"; before that, "Review: round N is not reviewed. Two rounds at most") | Still blocked after the last round (the open findings) | Move the issue to Todo and start the run with `/implement KEY`; after a fix of your own, run the review by hand with round 1 (the comment's command); or add `owner-approved` to accept the pull request as it is; or move it to Canceled and close the pull request |
| The implementer's comment on the pull request with the patch of a file under `.github/workflows/` that the app cannot push (agents/implementer-cases.md "A workflow patch") | A workflow file to change (the file, quoted) | Read the patch and add the label `apply-workflow-patch`: its workflow pushes the patch to the branch and marks the pull request ready (AGENTS.md "The guards") |
| The implementer's comment on the issue that a second ready mark also started no review (agents/implementer-cases.md "A ready mark that starts no review") | No review runs on the pull request | Look at the Actions tab first: the review watchdog may have started it. When no review runs, start it by hand with the round left empty, `gh workflow run claude-code-review.yml -R REPO -f pr=N`, then move the issue back to In Review. Never a third ready mark and never `round=1` |
| The implementer's question on the issue (agents/implementer.md "Asking the owner") | The implementer's question | Answer on the issue, then move it to Todo or Backlog (or Canceled) |
| The issue's section "Decision" (an issue in Decide with no pull request) | The question of the section | Answer on the issue with a line `The owner's call, DATE: ...`, then move it to Todo, Backlog or Canceled. An issue in Todo with no such line goes back to Decide and gets no run |
| Nothing that fits | "not clear": name the newest comment | Read the pull request and the issue |

An issue in Decide or Owner action whose pull request merged or closed is not a row: say under the table that its state is stale.

## Under the rows

One line each, per team (the team's key first):

- `Triage: N issues, the oldest AGE (KEY)`: the owner's `/triage`.
- `Fast lane with no run: N issues in Todo, the oldest AGE (KEY)`: an Area's session starts them (`/implement`).
- `hands-off in Todo: N issues (KEY, KEY, ...)`: the owner's own steps.

## Decided for you

After the lines, one list per team, under the heading "Decided for you, past 7 days": the answers that the decider gave in
place of the owner (agents/decider.md), so the owner reads each one with no search. A list with no row is left out. One
row for each issue of step 5, the newest answer first:

| Key | Title | The answer | State |
|---|---|---|---|
| [ABC-12](https://linear.app/acme/issue/ABC-12) | The page keeps its filter | Decider's answer, 2026-12-06: option 2. | In Review |

- **Key** as a link (AGENTS.md "Links in a reply to the owner").
- **The answer**: the first line of the newest `Decider's answer` comment, as written.
- **State**: the issue's state now, with `overturned` after it when the issue carries that label.

Under the list, one line: `To overturn an answer, write a comment on the issue and add the label overturned.` The owner
checks the decider's rule from these answers: `/measure` counts them (agents/README.md "What to measure").

Then stop. The owner acts on GitHub and in Linear; a second `/queue` shows what is left.
