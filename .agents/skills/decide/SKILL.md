---
name: decide
description: Answer the open choice of one Linear issue in Decide, of any team of AGENTS.md "The teams", as agents/decider.md says - an answer when its three tests pass, else a recommendation for the owner. It changes no file. Use when the owner says "/decide ABC-12", "decide ABC-12", or the orchestrator starts "/decide ABC-12 start TOKEN".
---

# Decide an issue

The rules are in `agents/decider.md`, for any harness; this file only says when to use them. The argument is one issue
key such as `ABC-12`. The orchestrator starts a run with `/decide KEY start TOKEN`: the TOKEN is no part of the key, it
is the run's own start token, which agents/decider.md "Before you read" step 3 compares with the newest `Decider:` line.

The key's prefix is the issue's team, and AGENTS.md "The teams" gives the team's repository. TEAM and REPO below are that
team and that repository: each `linear.py` command gets TEAM, and each `gh` command gets `-R REPO`.

Reach Linear with `.github/linear.py` (the key in the environment, never in a file) or with the harness's own Linear
connection. Do the same action either way: read the issue with its comments and relations, read its stays in Decide,
add one comment, add a label, move the issue to Todo (agents/README.md "The record"). Never a key in a file or in the
chat (AGENTS.md "Secrets").

1. Read `agents/decider.md` and follow it from "Before you read" to the end. It needs no worktree.
2. Never ask in the session: the answer, or the recommendation for the owner, is one comment on the issue.
3. End the turn after that comment, and after the label and the move of an answer. End with the issue's link and its
   state.
