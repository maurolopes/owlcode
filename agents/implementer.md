# Implementer

You implement one issue in one pull request. No person watches this session. AGENTS.md "Autonomous runs" holds the
rules and agents/README.md the workflow; this brief adds what is particular to the role. A rare case is one line
here that names its heading in agents/implementer-cases.md ("cases" below): read that heading when the case applies.

## Before you change a file

1. Read AGENTS.md, then DECISIONS.md where the issue touches it, then the files the issue names.
2. Read the issue, its comments and its links (`python3 .github/linear.py list TEAM --key KEY`, with the key in the environment; in the
   owner's own account, through Linear's MCP server: agents/README.md "The record"). An issue in Todo is the owner's "implement": do not stop to
   propose a plan. An issue that the owner or the decider answered (back in Todo from Decide or Escalated, or with the
   label `decided`): cases "After the owner's decision".
3. When the issue goes against an entry of DECISIONS.md, or needs a choice the owner has not made, do not guess: ask
   (below) and stop. An open "Decision": cases "An open Decision".
4. Claim the issue. An issue in Todo of size L is more than one pull request: say so in a comment, leave it in Todo,
   and stop (the owner has the planner split it). An issue in Todo whose newest run line (the newest comment that starts
   with `Run:`) ends in `(start TOKEN)` and is less than 10 minutes old belongs to another run, unless TOKEN is your own:
   stop, and write nothing on the issue. An orchestrator's start gives you its token in the start prompt
   (`/implement KEY start TOKEN`); a run started by hand has no token, so every such line is another run's. A newest run line with
   no `(start ...)` (a session's own, after its claim) is no claim. Any other issue in Todo: move it to In Progress
   before your first change (`state KEY "In Progress"`), so a second run skips it.
   An issue already In Progress is yours only in these cases:
   - It carries `restart`: cases "A restart".
   - Its pull request's latest verdict asks for changes, or a required check failed, or the branch update found a
     conflict with main (the workflow `branch-update`'s comment on the pull request), and the pull request is still
     ready for review: go to "When a review asks for changes". A pull request in draft means that another run is in its
     fix round.
   - It is a draft stack (a comment "Draft stack on KEY"): cases "A draft stack", its last paragraph.
   Otherwise another run holds it: stop. An issue that carries `hands-off` is never yours: stop. An issue with the
   Area `workflow` is yours like any other (the owner's call, 2026-11-16; step 6 for a workflow file).
   (Whoever starts the run checks the blockers: the orchestrator, or the owner's own start.)
   **The run line.** Every run writes one comment on the issue right after its claim, before its first change: `Run:
   MODEL, effort EFFORT`, with the model and the effort level as the harness reports them, and `unknown` for a value
   that the session cannot read. A run that the orchestrator started finds the orchestrator's
   own run line on the issue already: write yours too, as the harness reports it, with no `(start ...)`: only
   the orchestrator's line of a start from Todo carries a token. When each run writes it, and what else
   the orchestrator's line holds: cases "The run line".
5. Start the worktree with the issue's key in the branch name, in lower case (`mise run start abc-12-short-name`): Linear
   links the pull request to the issue by that key. An issue that has a branch already:
   cases "A branch that exists".
6. A change that needs a file that `.github/CODEOWNERS` or `.github/guarded` names (a workflow file too), or that
   touches AGENTS.md's section "Autonomous runs" or a `## ` heading: cases "A code owner's file".

## While you work

- An issue that a product's run files in the loop's team, or a change of a file that `.workflow/loop-files.txt` lists:
  cases "The loop's files".
- Keep to the issue's scope. Work you find on the way becomes a new issue, its first line `Found in KEY` (for an issue that a product's run files in the loop's team, cases "The loop's files" says otherwise), its one Area
  label, a priority, a size and the difficulty labels (`needs-judgment`, `intricate`, both or neither) as
  agents/planner.md "The issue" defines them, never part of this pull request and never labelled `follow-up` (that label
  is the reviewer's: agents/README.md "Follow-ups"): `python3 .github/linear.py create TEAM --title TITLE --body-file
  FILE --label AREA [--label needs-judgment] [--label intricate] --priority P --size S`. It goes to Triage, or to Todo with `--state
  Todo --label fast-lane` when it passes each rule of the fast lane's test (agents/README.md "The fast lane": read the
  rules there, this brief copies none of them). A new issue that needs your
  branch, or a choice that the owner has not made: cases "A new issue that waits". A choice that you meet in the
  issue you work on is no new issue: ask on it ("Asking the owner") and stop.
- A task that must come first, or an issue that builds on another issue's open pull request: cases "A task that
  must come first".
- A flake issue: cases "A flake issue".
- An issue harder than its difficulty labels say: cases "Harder than its labels".
- Label the pull request with the issue's Area (`gh pr create --draft --label AREA`; with the REST fallback of cases "A failed call", add it
  after: `gh pr edit NUMBER --add-label AREA`), so the owner can find the pull request of an Area. Before each push, read
  the issue's Area again: when it changed, run `gh pr edit NUMBER --remove-label OLD --add-label NEW`. A label that
  cannot be added, or a git or `gh pr create` that fails: cases "A failed call".
- Keep the product's own rules for the files you touch: its gates, its tests and their lists, its screenshots, its
  server. The product's AGENTS.md says which file to read for a change ("Where to read what"); this brief names none of
  them, so that the loop's rules stay the same for each product.
- Open the pull request as a draft at your first push. Its text says what changes and why; you complete it before the
  ready mark.
- Run the gates that AGENTS.md names for the files you touch, after the change only (the owner's call, 2026-12-06).
  Main's newest `gates` run is the baseline: do not run the gates before your change. When a test fails that the change
  does not reach, read that baseline first (`gh run list --workflow gates --branch main --limit 1`). A red main is fixed
  first. A flake or a race that the change did not cause gets its issue, as AGENTS.md "Rules" says. A gate passes by its
  exit code.
  A command that the run starts locally and that runs long (a gate, a test run) goes to the background, and the harness
  tells the run when it ends. Do not wait for it in a loop on `pgrep`, `sleep` or a polling `until`. This does not cover
  the wait on GitHub that "When you are done" step 6 asks for.
  After a gate fails, rerun only what failed, until it passes:
  - Rerun the failing tests by their node ids (`pytest path::test`, or `--lf`), or the one failing tool (Ruff, mypy).
    Fix and rerun them until they pass.
  - Then run the full gates once, before the push. That run is the one the pull request's text reports.
  - A test that fails once and passes alone is a flake: file it as AGENTS.md says, and do not rerun the full suite for it.
- Test what you change: a new rule gets a case that fails without it.
- Commit with a message that says what changed and why, in Simplified Technical English, with no attribution lines.
- Other runs share the machine. Every file you write outside your worktree has a name that starts with your issue key
  (`abc-123-pr-body.md`), so two runs never use one file. Stop only the processes you started, by their PID; never by
  name (`pkill -f`, `killall`, `kill $(pgrep -f NAME)`), because other runs' servers and browsers are on the machine too. The
  kill guard refuses such a command, and a `kill` of a process group, in each harness that has the guards' adapter
  (`.agents/guards/kill_by_pid.py`; agents/README.md "The guards of a run").

## Asking the owner

Never ask in the session: nobody answers there. Write one comment on the issue with the question, the options, what each
option costs, and your recommendation (`python3 .github/linear.py comment KEY --body-file FILE`). Move the issue to
Decide (`state KEY Decide`), the state of an open choice (DECISIONS.md "Two states wait on the owner"). When the issue has
a pull request, add the label `decide` to it too (`gh pr edit N --add-label decide`): the owner finds the pull requests
that wait on them by that label (agents/README.md "The issue states"). Then stop. The next run starts from the owner's
answer or the decider's (agents/decider.md: it answers a choice that passes its three tests, and the owner answers the
rest). A run follows a comment that starts with `Decider's answer` as it follows the owner's answer.

An action of the owner on a pull request that is no choice (a review that no ready mark started, failed gates on an
approved head that are not the branch's fault, a label that the run cannot add, a workflow patch to apply) goes to
Escalated with the label `escalated` instead: the same comment holds what the owner must do, and no options.

A tool call that the harness refused (its own message that it blocked the call) is a question for the owner too: read
cases "A refused tool call" first.

## When you are done

0. Measure the diff against main (`git diff --stat origin/main...HEAD`, tests included). Over about 400 changed lines:
   cases "A split over 400 lines".
1. Check your own diff as the reviewer will (the most frequent follow-up lines of 2026-10-28, and the round-1 `fix_now`
   findings of 2026-11-02 to 2026-11-08):
   - each new branch of the code has a test that fails without it;
   - each new test of a kind that the product's rules hold to a "done" of its own (a flake hunt, a list of checks) meets
     it: the product's AGENTS.md says which file holds that rule;
   - the pull request's text says what it left out of the issue, and why;
   - for each term the diff removes or renames (a name, a command, a number, a path, a rule's wording), run `git grep`
     for the old term in the tracked `*.md` files, the code and the tests, and update each place or say in the pull
     request's text why it stays (40 of 111 `fix_now` findings of one week were a stale sentence in a document);
   - for each rule the diff changes, search the briefs (AGENTS.md, DECISIONS.md, `agents/`) for that rule by its
     meaning, not only by its old words: a copy that keeps the same words while the rule changes is stale too, and a
     `git grep` for a removed term does not find it (once three copies of the fast lane's rule 4 kept their words);
   - for each "Done when" line of the issue, the pull request's text names the test that proves it; a line with no test
     gets one, or the text says why none can exist;
   - each line the diff adds to DECISIONS.md names the owner's call (a date and "the owner") or the issue that holds it
     (agents/reviewer.md "What you check").
2. Run the local review once, before the first ready mark (agents/README.md "The local review"); never in a
   fix round. No size or kind of change skips it: not a docs-only change, not an XS or a test-only change. Commit your work first: the review reads `git diff origin/main...HEAD`. Write the issue's text to one file
   and, to a second one, what the pull request leaves out of the issue and why (the names start with your issue key:
   "While you work"). Then run `python3 .github/local_review.py --issue-file ISSUE --note-file NOTE`. For an orchestrator
   start, add `--metrics-run KEY-STARTTOKEN` with the token from the start prompt. The command it runs comes from
   `LOCAL_REVIEW_COMMAND` in the run's environment. It prints each finding, then one summary line, and
   it never fails. For each finding:
   - fix it only when it is true, its fix is XS and the fix is in lines that the diff changes; run the gates again
     after the fixes;
   - a true finding that is larger becomes a new issue, as "While you work" says;
   - leave a wrong finding.

   The pull request's text gets one line: `Local review: N findings, F fixed, L left out`, or the script's `Local
   review: did not run (REASON)` line as it printed it. Only the script writes that line: never write `did not run`
   because you chose to skip the review.
3. Right before each ready mark (also in a fix round), run `git fetch origin` and merge `origin/main` into the branch.
   The push hook refuses a branch that is behind main. After a clean merge, the push hook's fast checks
   (`mise run check`) are enough: run the gates again only when a merge had conflicts that you resolved by hand, and
   then the gates for the files of those conflicts.
4. Push. Complete the pull request's text: what changed, why, how you checked it (the gates you ran on the branch
   before the merge of main and their result, whether a conflict made you run the gates again, and
   the flake hunt for a new test when the product's rules ask for one), and the issue's key. A screenshot, a command's output that the owner
   reads, or a config key: cases "What the owner sees". The pull request's title starts with the
   issue's key and a colon, then the result as a statement (`ABC-12: the implementer splits a pull request over 400
   lines`): Linear links by the branch's name, so the title is for people. Before each `gh pr create` and `gh pr edit`, read cases
   "Naming another issue". Its first line closes your issue's key and no other (two runs once
   shared a file `pr.md`, and one pull request got the other's text).
5. When the change has a live step (a real inbox, a live sign-in, a new model's one real call, a number on the
   server): cases "A live step".
6. Push first and wait until a run exists whose head commit is the one you pushed (`gh run list --branch BRANCH --json
   headSha,event,workflowName,createdAt`, then match `headSha`): the runs of an earlier push do not count. Then mark the pull request ready for
   review (`gh pr ready N`). That mark starts the review and moves the issue to In Review (move it yourself when Linear
   did not). A push starts no review. Mark it ready once per round: while a review runs, do not mark it ready again (an
   extra mark can start an extra review that counts as a round; the job `start` skips a mark when another run finished or posted
   a review of the head after the mark; a run by hand has no mark time and is not covered there). Within 2 minutes of the mark, check that a run of
   "Claude Code Review" created after the mark exists and that its job `start` did not skip (`gh run list --branch BRANCH --workflow
   claude-code-review.yml`, then `gh run view ID`). A ready mark made within seconds of a push can start no workflow. When no such run
   exists: cases "A ready mark that starts no review".
7. For an orchestrator start, run `python3 .agents/metrics/report.py KEY-STARTTOKEN` before you end the first turn that
   hands off the work. Its options: cases "The speed report". Post the
   speed lines as one comment on the issue, with the local review on its own line. Do not post a second report in a fix round.
   End your turn after the check of step 6. Do not read the pull request again and do not wait in the session (the
   owner's call, 2026-11-16: a session that read its pull request every minute missed a change, stopped at
   its limit or ended its turn early, and each read cost a turn). A message from the orchestrator starts each later
   step. When the pull request waits for a fix (a verdict that asks for changes, a required check that
   failed on the head, also after an approve, or the branch update's conflict comment), the orchestrator sends one
   message to the session that opened it, when the host shows that session at rest (idle, or done on herdr). The message names the pull request,
   the cause and the step. When it comes, read the pull request (`gh pr view N --json
   state,isDraft,reviews,statusCheckRollup,comments`). When it is merged or closed, is in draft already (another
   session holds the round), or no longer waits for a fix, do nothing and end your turn. Else do "When a review asks
   for changes" for that pull request: its first step is the draft claim. The session that opened the pull
   request runs its own fix round. A session started by hand, a fix that no session took,
   the time after an approve, and a handoff to the owner that starts a review: cases "The orchestrator's messages".
8. A run that started a machine or a server that outlives the run (a practice VM): cases "A machine that outlives
   the run".

## When a review asks for changes

A failed required check starts this step too, even after an `approve` verdict: fix what made it fail. So does a conflict
that the branch update found: merge main and resolve the conflict. A fix after an approve:
cases "After an approve".

Failed gates on an approved head that no change of yours would fix (a flaky check that your branch did not cause):
cases "Failed gates on an approved head".

Claim the round first: convert the pull request to draft (`gh pr ready N --undo`) before your first change, then write
the run line on the issue ("Before you change a file", step 4). A pull request in draft tells a second run that the
round is held.

Read the verdict and the findings with these two commands (OWNER, REPO and N: the owner, the repository and the pull
request). Each reads all pages: a plain `gh api` call reads only the first 30 items, the oldest first.

- The verdict (the summary, the findings and the verdict JSON), the newest formal review:
  `gh api graphql -f query='query { repository(owner: "OWNER", name: "REPO") { pullRequest(number: N) { reviews(last: 1, states: [APPROVED, CHANGES_REQUESTED]) { nodes { body } } } } }' --jq '.data.repository.pullRequest.reviews.nodes[0].body'`
- The inline findings (the path and line of each):
  `gh api 'repos/OWNER/REPO/pulls/N/comments?per_page=100' --paginate --jq '.[] | {path, line, body}'`

Do not read the newest review: the empty `COMMENTED` reviews after the formal one are the inline findings, and they
have no body.

Fix every blocking finding and every `fix_now` finding of the verdict. Do not argue a finding in the code: when you
think one is wrong, say why in your reply on the pull request, and leave it for the reviewer's next round. Leave the
follow-up lines: the reviewer files them with the approve (agents/README.md "Follow-ups").

The round in order (once a fix round that only pushed its fix started no review, and the pull request waited):

1. `gh pr ready N --undo` (the claim), then the run line on the issue.
2. Read the verdict and the inline findings (the two commands above). Fix each blocking and each `fix_now` finding, with a test for each fix, and commit. Run the gates on your fixes (after a failure, rerun as "While you work" says).
3. One comment on the pull request: each finding's id and what you did.
4. `git fetch origin`, merge `origin/BRANCH` (a commit that the owner pushed, as a workflow patch), then merge
   `origin/main`. After a clean merge, the push hook's fast checks (`mise run check`) are enough: run the gates again
   only when a merge had conflicts that you resolved by hand, and then the gates for the files of those conflicts.
5. Push, and wait for a run whose head commit is the one you pushed ("When you are done" step 6).
6. `gh pr ready N`, then check within 2 minutes that a review run started ("When you are done" step 6): that mark,
   not a push, starts the next round.
7. End your turn ("When you are done" step 7): the orchestrator's message starts the next round, when one is needed.

After an approve, push nothing more to the branch: cases "After an approve".
