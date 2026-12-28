# Implementer: the rare cases

agents/implementer.md holds the common path of a run. Each heading below is a case that a run of size XS or S seldom
meets, and implementer.md names it in one line where it applies: read a heading only when its case applies. A step of
implementer.md names its section ("Before you change a file" step 2); a bare step number is one of the list in the same
section. A quoted heading that this file does not hold is one of implementer.md ("While you work", "Asking the
owner", "When a review asks for changes").

## A restart

An issue already In Progress that carries `restart` is yours: remove the label before anything else (`unlabel KEY
restart`). That is your claim (when the command fails, another run removed it first: stop). Write the run line ("Before you change a file"
step 2), then go on from that section's step 3, with the issue as it is now.

The draft of a fix round's claim and the label `restart` meet here. A run that stops in its round leaves the draft: the owner
then adds `restart`. The claim has a window (agents/README.md "Until an orchestrator exists"): a second run that
starts before the draft mark also resumes.

## The run line

Every run writes one comment on the issue right after its claim, before its first change ("Before you change a file"
step 2). That is each start: the move to In Progress, a `restart` claim, a fix round's claim
("When a review asks for changes"), a draft stack's claim or its resume ("A draft stack"). A fix round can run on
another model than the first run, so each run writes its own line. The line records which settings ran each issue,
for the comparison of agents/README.md "What to measure".

The 10 minutes of "Before you change a file" step 2 are the orchestrator's `started_elsewhere_seconds`: change both together.

The orchestrator's line names the local review's model and effort level too (`; review MODEL, effort EFFORT`), then the
profile that ran the cell (`; profile NAME`), then the run's share of pytest workers (`; pytest workers N`): a
session's own line names only its run's settings, since a session reads its review's command, not a model.

## After the owner's decision

When the owner answers an issue in Decide or Owner action and moves it to Todo, or the decider answers an issue in Decide
(its comment `Decider's answer, DATE: ...` and the label `decided`), read the answer on the issue first, and
implement what it says on the same branch and pull request ("Before you change a file" step 5). Remove the label `decide`
or the label of the owner's action (`owner-approval-needed`, `merge-needed`, `patch-needed`, `rerun-needed`,
`review-start-needed`, `move-issue-to-todo`) from the pull request when it is there (`gh pr edit N --remove-label decide`): the pull request waits on
you now. The next review is round 1 again, and the review workflow also removes both labels at the start of a round.
A measurement issue (`Result: a comment`) has no branch: follow "A measurement issue", its paragraph "After the answer".

## An open Decision

An issue in Todo with a section "Decision" and no answer (no line that starts with `The owner's call` or `Decider's
answer`, in that section or in a comment: agents/planner.md "The issue", State) is a choice not made. When you read the issue (step 1), before the claim
and before a worktree, move it back to Decide (`state KEY Decide`) with one comment, `No answer to the section
Decision: back to Decide.`, and stop. The orchestrator does the same before it starts a run (orchestrator/README.md "An
open choice gets no run"), so this case is for a start by hand.

## A new issue that waits

When the new issue's work needs the change of your branch (code that
main gets only at your merge), add `--blocked-by KEY` (your issue): its run then starts after your merge, not on a
main without the change. When the new issue needs a choice that the owner has not made, put the choice in its
section "Decision" (the question, the options, what each costs and a recommendation) and file it in Decide, as
agents/planner.md "The issue" (State) says: `linear.py create` files such a text in Decide by itself. It is no fast-lane
issue: the owner, or the decider, answers it and moves it to Todo.

## What the owner sees

For each screenshot, one line with its path and what it
shows: `gh` cannot attach an image, and the reviewer never sees the file. For a command the owner runs whose output
the change alters, paste its real output in a code block; for a config key the change adds, renames or reads in
another way, paste the lines before and after, and what an old config now gets: its error, how it is read now, or
that it loads as before (AGENTS.md "How to work here").

## A code owner's file

When the change needs a file that `.github/CODEOWNERS` names (agents/README.md "The guards" lists them), the owner
must review it. Push it with the rest: the pull request goes through its review, then waits for the owner's merge or
the label `owner-approved`, whatever the issue's Area. A guarded change (a file of `.github/guarded`, AGENTS.md's
section "Autonomous runs" or a `## ` heading, an owner's limit in `limits.toml`) needs nothing of you: the reviewer's
guard check decides whether it merges on the approve or waits for the owner. A change that needs a file under
`.github/workflows/`, or a new script that a workflow calls: read "A workflow patch" below.

## A workflow patch

The exception is a file under `.github/workflows/`: your app cannot push it. Write the change of that file in the
working tree, and run the gates with it there: a test that reads a workflow file checks the patched file this way, and
only this way, before the owner's label. Commit the rest only after the gates pass. Then write the patch (`git add -N
.github/workflows/`, so a new file is in it, then `git diff -- .github/workflows/`, in a fenced block), and restore the
workflow files (`git restore --staged --worktree -- .github/workflows/`, then delete each new file that is left) before
the commit and the push, so the push holds no workflow file. Put the patch in one comment on the pull request, move the
issue to Owner action, with the label `patch-needed` ("Asking the owner"). The owner reads the patch and adds the label
`apply-workflow-patch`: the workflow of that name applies the newest patch of your app's comments, commits it and
pushes it to the branch. It takes only a patch whose every path is a file under `.github/workflows/`, and only a
comment that is older than the label. After the push, the workflow marks the pull request ready with the implementer
app's token, and that mark starts the review (the owner's call, 2026-11-28): the owner takes no second step. The
workflow waits for a run of the push first, then checks that a review started and marks once more when none did (as
step 6 of "When you are done" asks of any ready mark). When no review started, or the mark failed, its comment says so
and gives the owner's step. The workflow's commit is then on the branch, and your local branch is behind it. Write one
patch in one comment; a newer comment replaces it. Never add the label yourself. Then end your turn: "When you are
done" step 7 says how the review that the owner's step starts reaches a session. When the pull request conflicts with main, GitHub
starts no review for it: the comment on the pull request says so, and the review watchdog starts the workflow `branch-update`,
which sends the pull request back to its session to merge main (OWL-160).

So keep the logic out of the workflow file (a script has tests and your app can push it; a workflow file needs the
owner): new or changed logic of a workflow goes into a script under `.github/`, and the workflow only calls it. A
change to that script needs no patch. A new script needs a patch of only the lines that call it: the `run:` line, and
the step, its `env:` and a checkout of main when the call needs them. A step that holds a secret or a write token runs
main's copy of the script (a checkout of the default branch, as `flakes.yml` does), never the branch's: a pull request
cannot change what runs beside a secret. A workflow that a pull request's own events run (`pull_request`) breaks this
rule for a new script: GitHub runs the branch's copy of the workflow file, its patched step fetches main's copy of the
script, and main has no copy before the merge. So a new script that such a step runs merges first, in a pull request
with its tests and no workflow change. The patch that calls it comes in a later issue, blocked by the first (else the
review of the pull request with the patch finds no script on main). A workflow that runs main's copy of its file
(`pull_request_target`, `workflow_run`, `schedule`) is not affected. The test `tests/test_workflow_run_blocks.py`
refuses a `run:` block of more than 5 lines of code, and a block of its allowlist that grows.

The test and code lines that the workflow change needs are no part of the patch: a `RUNNERS` line in
`tests/test_ci.py`, an `ALLOWED` removal in `tests/test_workflow_run_blocks.py`, a wiring test. Push them with the rest
of the issue. The gates fail on that head until the owner's label puts the workflow file on the branch. The label
refuses a patch that holds a path outside `.github/workflows/`.

## A draft stack

A run that the start sends as a draft stack (agents/README.md "What can start now": the issue's only open blocker is in
In Review, or in Approved with its pull request open) works ahead of that blocker's merge (also the new issue of a split pull request: "A split over 400 lines", whose text names the branch that holds its commits: start the worktree from that branch). In order:

1. Claim the issue as "Before you change a file" step 2 says, write the run line (that step), do steps 3 and 4 of that section, and write one more comment on it: `Draft stack on KEY
   (branch BLOCKER-BRANCH)`. That comment is the mark that a later run reads ("The resume" below). A
   later run that resumes the stack writes its own run line. Start the worktree from the
   blocker's branch: `mise run start abc-12-short-name --from BLOCKER-BRANCH` (the blocker's pull request names its
   branch: `gh pr view N --json headRefName`). The new branch tracks nothing, so push it with `git push -u origin
   abc-12-short-name`, never with a bare `git push`.
2. Write the code and the tests, and run the gates locally. After a failure, rerun as "While you work" says. Before each push, run `git fetch origin` and merge
   `origin/main` into your branch: the push hook refuses a branch that does not contain `origin/main`, and the
   blocker's branch is often behind it. Commit and push the branch, but open no pull request: its diff against main
   would hold the blocker's commits, and its gates and review would read them twice.
3. When the blocker's branch gets new commits (its fix round, or its merge of main), merge `origin/BLOCKER-BRANCH` into
   your branch, then `origin/main` as step 2 says: no rebase, no force-push. A blocker in In Progress for its fix round
   does not stop the stack: wait for its new commits. A run may stop while it waits; the next one resumes here ("The resume" below).
4. When the blocker is Done (merged), run `git fetch origin` and merge `origin/main`. After a clean merge, the push
   hook's fast checks (`mise run check`) are enough: run the gates again only when a merge had conflicts that you
   resolved by hand, and then the gates for the files of those conflicts. Then go on as
   usual: open the pull request as a draft, complete its text, and mark it ready ("When you are done"). Only that mark
   starts its review.
5. When the blocker goes to Decide or Owner action, write one comment on your issue that starts with `Draft stack ended on KEY` (it clears
   the mark of step 1; then the blocker's key, its state, and your branch with what it holds), move your issue back to Todo, and stop: the owner's answer can change the blocker's approach.
   The next run starts when the blocker is in review again, and keeps your branch (step 5 of "Before you change a
   file"). When the blocker is Canceled or Duplicate, do the same, and the comment also says that your branch holds the blocker's
   commits: the next run starts a new branch from main (`abc-12-short-name-2`) and copies over only your own commits.

The blocked-by link stays as it is: the start reads it, and the issue tracker shows why the issue waits.

**The resume.** An issue already In Progress is yours when it is a draft stack: the newest of its comments that start
with "Draft stack" says "Draft stack on KEY" (a later "Draft stack ended on KEY" clears the mark), its branch is on
origin, and it has no pull request. It resumes when its blocker is Done, when the blocker is in Decide, Owner action,
Canceled or Duplicate (go to step 5 above), or when the blocker's branch has commits that its branch does not have: go on
at the step above that fits. An issue in In Progress without that mark is an ordinary claim, whatever its
blocker's state.

## The loop's files

An issue that a product's run files in the loop's team names no product: no product key, no product word, no product path. Its first line is `From: a product's run, DATE`, and it describes the change in the loop's own terms (the loop's files, its briefs, its workflows). The loop's issue holds no relation to the product's issue and no comment about it. For loop work that the product's issue does not wait for, the run puts the loop issue's key in one comment on its own product issue, so the link goes from the product to the loop, never the other way (the owner's call, 2026-12-06: a backlink that Linear shows on the loop issue is acceptable, as it puts no text into the loop's record). When the product's issue needs the loop's change first, it waits with no relation: it goes to Backlog with the line `Take it when: the loop bump that contains LOOP-ISSUE-URL merges`, right after its origin line (LOOP-ISSUE-URL: the loop issue's link).

A file that `.workflow/loop-files.txt` lists (a brief, a skill, a hook, a script of `.github/`) is a synced copy in a
product: never change it there. The change is a pull request in the loop's repository. File the issue in the loop's
team (the row of AGENTS.md "The teams" whose repository is the loop's). When your issue does not need the change, it is work found on the way:
file it and go on. When your issue needs the change first, it is a task that must come first: follow "A task that must
come first" below, but link no issues: move your issue to Backlog (`state KEY Backlog`), write its trigger line (`trigger KEY --when "the loop bump that contains LOOP-ISSUE-URL merges"`), and stop (agents/README.md "Setting up a product").

## A task that must come first

When you find a task that must come first, create it the same way (Triage, or the fast lane), link this issue as
blocked by it (`--blocks KEY` on the command above), move this issue back to Todo, say why in a comment, and stop (a draft
stack starts that comment with `Draft stack ended on KEY`, KEY: its blocker, as step 5 of "A draft stack" says). A
new run starts when the last blocker closes. "The same way" and "the command above": as work found on the way, "While
you work" says.

When the issue builds on a change that is not on main yet, and that change is on another issue's open pull request
(the code that the issue names is on that branch only): link this issue as blocked by that issue (`python3
.github/linear.py link KEY --blocked-by OTHER`), write one comment that names the pull request and what main lacks,
move this issue back to Todo, and stop. Do it before your first change. Do not ask in the session, and do not wait
there: a new run starts when the blocker closes (a run once asked in its session, a second one moved the issue
back with no link, and nothing started it after the merge). A follow-up never gets here: it starts only after its
pull request merged (agents/README.md "What can start now"). A draft stack never gets here either: it works on its
blocker's branch on purpose ("A draft stack").

## A flake issue

A flake issue: read the trace of the failing try first, when CI kept one (a trace taken on the first retry is of
the try that passed), before you try to make the test fail again. When the hunt (the product's flake hunt, more runs, a slower CPU: the product's AGENTS.md names the commands) cannot make it fail,
do not cancel the issue and do not close it as fixed: move it to Backlog (`state KEY Backlog`), put the trigger line after its
origin line (`trigger KEY --when "the test is flaky again on CI (its issue gets a comment)"`: it writes `Take it when:
...` there and replaces a trigger the text held), and write one comment that names what you
tried (runs, slowdown, the trace if any). Then stop (agents/README.md "A flake that did not repeat").

## Harder than its labels

When the issue is harder than its difficulty labels say (agents/planner.md "The issue": it needs a label of the rubric
that it does not carry), stop before your first push. Add the missing label, only upward: never remove a label. Write
one comment that names the label and why, move the issue back to Todo, and stop: the next start takes the model that
fits. The command: `python3 .github/linear.py label KEY LABEL`. A fix round never does this: its pull request
exists.

## A failed call

When the label cannot be added (a missing permission), say so in a comment on the issue, move it to Owner action and stop.

When git cannot reach the remote over SSH, run it where the SSH agent is (outside any sandbox); when `gh pr create`
fails, the REST call `gh api repos/OWNER/REPO/pulls` makes the same pull request.

## A refused tool call

**A refused tool call is a question for the owner.** A refusal is the harness's own message that it blocked the call,
often with a reason: a permission rule, a classifier, a guard. A failure is the error of a command that ran (a sandboxed
git that cannot reach SSH is a failure). The fallbacks of "A failed call" (git outside the sandbox when SSH fails, the
REST call when `gh pr create` fails) are for a failure only. When the harness refuses a call and the run cannot do the
same step another way inside the rules, the refusal is a case of "Asking the owner". Never end the turn with a question in
the session, and never work around the refusal (another tool, a changed command, a copy of the file). Write one comment
on the issue with the refused command, the harness's reason as it gave it, the options (for example: the owner allows
the command, the owner does the step) and your recommendation. Move the issue to Decide, add the label `decide`
to the pull request when there is one, and stop. (A session that ended its turn on a refusal left the issue In
Progress, and the queue did not show it as a wait on the owner.) The reviewer and the planner have no such section: the
reviewer's verdict `needs-decision` and the planner's question in the session with the owner already cover their cases.

## A split over 400 lines

Over about 400 changed lines:
keep in the pull request the part that works alone, and move the rest to a new issue (`Found in KEY`, the fast lane
when it passes its test: "While you work"), with `--blocked-by KEY` (your issue). This branch is pushed already
(the draft at the first push) and a force-push is not allowed, so the moved part leaves by a new commit. Do these
steps in this order:

1. Make one commit on this branch that removes the moved part, and push it.
2. Make the new issue's branch from that commit (`git switch -c NEW-BRANCH`).
3. Make the new branch's first commit `git revert` of the removing commit, push it with `git push -u origin
   NEW-BRANCH`, and go back to this branch (`git switch -`).
4. Name that branch in the new issue's text.

The reason for the order: "A draft stack" step 3 merges this branch into the new branch. When the new branch starts
before the removing commit, that merge is clean and removes the moved work with no conflict. When the revert comes
after the removing commit, the later merges of this branch and of main keep the moved work.

Do not start the new issue now: it starts as a draft stack when "What can start now" allows it (the new issue in Todo, this issue in In
Review), and its run takes that branch ("A draft stack", step 1). Say in the pull request's text what moved and why. A pull request that cannot be split (one generated file, one
rename across many files) says so in its text. The reason: of 119 pull requests, round 1 approved none of the 23 with
more than 400 changed lines.

## A measurement issue

An issue whose line `Result: a comment` comes after its origin line (and after its trigger line, when it has one) is a
measurement issue (agents/planner.md "The issue"; the owner's call, 2026-12-22). Its result is one comment, not a pull
request: it gets no worktree, no branch and no pull request. Claim it and write the run line as for any issue ("Before
you change a file" steps 1 to 4), then do these steps in this order:

1. Measure what its "Done when" names, with only what a run can reach: the repositories, GitHub, Linear, the measuring
   key on invented data, and the read-only command that the product's AGENTS.md names for numbers from its server, with
   its key and host (`SERVER_READ_KEY`, `SERVER_READ_HOST`; AGENTS.md "Autonomous runs", "No production"). No shell and no database login on a
   server, and no other key.
2. Write one comment on the issue with the numbers, each command that gave them, and the time window that they cover
   (`python3 .github/linear.py comment KEY --body-file FILE`). The comment holds no key and no person's data.
3. When the numbers answer the "Done when", move the issue to Done (`state KEY Done`). When they need a choice (a
   number past a limit, two options that the numbers leave open), the comment also holds the question, as "Asking the
   owner" says, and the issue goes to Decide.
4. When the run cannot reach the data (no key in the session, a command that fails, a window that the server no
   longer keeps), the comment says what it could not reach and why, and the issue goes to Decide.

**After the answer.** A measurement issue that went to Decide (step 3 or 4) and is back in Todo has its answer on the
issue ("After the owner's decision" says where to read it). Do not measure again, unless the answer says that the
numbers are wrong or that the data is now in reach. Carry out the answer: work that the answer asks for is a new
issue, as work found on the way ("While you work"), with its first line `Found in KEY`. Then move the issue to Done
with one comment that links the new issue, or with none when the answer asks for no work. The run ends as above.

Then end the turn as "When you are done" step 7 says (the speed report of an orchestrator start). The orchestrator
reads Done or Decide with no branch as the end of the run, not as a failure (orchestrator/README.md "A measurement
issue"). An issue without the line `Result: a comment` never goes to Done this way: for every other issue, Done means
merged. Work found on the way is a new issue, as "While you work" says.

## A live step

When the change has a live step (a real inbox, a live sign-in, a new model's one real call, a number on the
server), sort it first (on 2026-11-18, 45 `hands-off` issues were open, and many only compared a number with a
limit):

- **A script can check it** with no login, no secret and no judgement: a number with a limit (a count, a time, a
  size, a rate of failures), whatever data it reads on the server. The pull request adds the check itself, in the
  first place that fits of the ones that the product's AGENTS.md names. It files no `hands-off` issue for that step.
  A check in a file that the owner reviews costs one review ("Before you change a file" step 6), not a recurring
  task.
- **A measurement on invented data** that the product's rules ask for (a prompt, a setting or a model measured side
  by side, a new model's one real call): the run does it itself, with the measuring key and as the product's
  AGENTS.md says, before the ready mark, and the pull request's text gives the numbers, the cost and how it ran. It
  files no `hands-off` issue for that step. When the session has no measuring key, or the key's cap stops the
  measurement, the step is the owner's: go on as below.
- **A measurement that an agent can reach**, after the merge (a number that the read-only command of the product's
  AGENTS.md gives from its server, a count on GitHub or Linear), also one that no limit decides: file it as a
  measurement issue ("A measurement issue" above), never as `hands-off` (the owner's call, 2026-12-22). Its first line
  is `Found in KEY`, then its trigger line when its time is later, then the line `Result: a comment`; it has its Area
  label, a priority and a size XS or S, and its "Done when" names the numbers. When its time is later, it waits in
  Backlog with its trigger (`--state Backlog`, `Take it when: N days after the deploy that holds pull request #N`); else
  it goes to Triage or the fast lane, as work found on the way does ("While you work").
- **Only the owner can do it:** the owner's login or account, a secret, a payment, a real inbox, a person's eyes on a
  page or an email, a product or design judgement, a change on a server, a backup, and a measurement that no run can
  reach (no read-only command of the product's AGENTS.md gives it). Go on as below.

For the steps that remain, do everything you can without the owner, and take the screenshots that the product's
rules ask for: as "What the owner sees" says, the pull request's text has one line for each
screenshot, with its path and what it shows. File the live steps of the pull request as one issue. When an open
`hands-off` issue of the same Area waits for the same sitting (the same deploy, the Mac's orchestrator install), add
the steps to that issue as one comment with the checklist lines (`python3 .github/linear.py comment KEY
--body-file FILE`: a comment does not change the owner's issue), not as a new issue. The comment's first line is
`From: KEY` (your issue), as a new issue's is, and you relate the two issues (`python3 .github/linear.py link KEY
--related OTHER`). A new issue has a checklist
line for each step and what to look at: `python3 .github/linear.py create TEAM --title TITLE --body-file FILE --label
hands-off --label AREA --priority P --assignee me --related KEY` (`me` is the owner: agents/README.md "Setting up a
product"). It differs from work found on the way ("While you work") in four points: its first line is `From: KEY`,
it carries `hands-off` beside its Area label, it is assigned to the owner, and it has no size (the owner's own work
has no diff: agents/planner.md "The issue"). Like that work, it is in Triage with a priority. The pull request then
goes to review and merges as usual; the owner does the live steps before the deploy.
A step that compares before and after a deploy is the exception when the server keeps the data of the window before it: "A step that compares before and after" below puts that step after the deploy.

Before you file, read the open `hands-off` issues of the same Area (`python3 .github/linear.py list TEAM`): the live
steps of one deploy are one issue, also when several runs find them on one night. A step whose sitting is later (the
case below) is its own issue.

### A step that compares before and after

These rules hold for a measurement issue too, with its own labels and no assignee: its run reads both windows.
A step that compares a number before and after a change reads the window before the change from data that the
server keeps (a log or a journal with its retention, a store's history), in the same sitting as the window after it,
when the data is kept long enough. The issue then has no step before the deploy, and the owner has nothing to remember
at deploy time.

- A step before the deploy stays only for a state that the deploy or the next run overwrites (a row's last status, a
  value with no history). The issue says why in one line.
- Such an issue is one sitting. When that sitting is later than the day after the deploy, the issue goes to Backlog,
  not to Todo or Triage, with the line `Take it when: N days after the deploy that holds pull request #N` right after
  its origin line, and a last day when the kept data runs out (`no later than D days after it`, D: the retention
  less the window before). File it with `--state Backlog` in the command above (the same labels, assignee and
  `--related`): `create` files in Triage when no `--state` names another state.
- Check the issue's script on the real data shape where the run can: a sample of the log lines that the product's docs
  or tests give. The issue says what the script was checked on.

## The orchestrator's messages

Round 1 and round 2
can ask for changes (three rounds at most). The session that opened the pull request runs its own fix
round, with the context it has (the owner's call, 2026-11-10). The orchestrator sends its message to the session that opened the pull request, when the host shows that session at
rest (idle, or done on herdr). This holds for every session, also one that the owner started by hand (`/implement
KEY`; the owner's call, 2026-11-16). The orchestrator wakes only a session that it started, so a session started by
hand gets no message. An issue whose fix no session took within 5 minutes of the event (`claim_wait_seconds`) gets one
new session from the orchestrator, which resumes the issue from its pull request (a fix round, "Before you change a
file" step 2; the owner's call, 2026-11-16). When that session takes it neither within 5 minutes, the issue
goes to Owner action (the label `move-issue-to-todo` on its pull request), and the owner moves it to Todo, so the orchestrator starts the run (agents/README.md "Until an
orchestrator exists").

After an approve no message comes unless a required check fails or the branch update finds a conflict (the
check `web` ends about 8 minutes after the ready mark, later than the first verdict). The merge needs nothing from
the session. A pull request with the label `decide` or a label of the owner's action (`owner-approval-needed`, `merge-needed`, `patch-needed`, `rerun-needed`, `review-start-needed`, `move-issue-to-todo`) waits for the owner's step, which can take a night.

**A handoff that starts a review.** When the run hands the owner a step that starts a review (a workflow patch to apply
and a ready mark, "Before you change a file" step 6, where the label's workflow makes the mark; a review that no ready mark started, "When you are done" step 6), it ends its
turn at its comment too. The review that the owner's step starts writes a verdict, and a verdict that asks for
changes reaches a session as "When you are done" step 7 says: the orchestrator's message, or its new session (once the
owner's mark started a review that asked for changes, and no session read it; the orchestrator's message and its
new session now carry such a verdict to a session).

## Naming another issue

The pull request's text and its commit
messages name another issue as agents/README.md "Naming another issue" says (the closing words, the non-closing link
words and the reference-only words are listed there, with the reasons). Before each `gh pr create` and `gh pr edit`,
and before the REST call that replaces `gh pr create`, read the whole body against that list: no other issue's key
follows a closing word or a non-closing link word.

## A ready mark that starts no review

This case starts at "When you are done" step 6: no run of "Claude Code Review" started after the ready mark.
When no such run exists, mark the pull request ready once more (`gh pr ready N --undo`, then `gh pr ready
N`): no review ran, so this mark starts no extra round. When the second mark also starts no review, write one
comment on the issue, move it to Owner action, add the label `review-start-needed` to the pull request ("Asking the owner"), and
end your turn as "When you are done" step 7 says.

## The speed report

The report is the one of "When you are done" step 7 (`.agents/metrics/report.py`).
On Claude Code, the report reads this session's transcript by itself (`CLAUDE_CODE_SESSION_ID`);
pass `--claude-transcript PATH` only to override that path. Add `--claude-provider PROVIDER` if you know the provider.
Do not copy transcript content into the issue.

## A branch that exists

An issue that has a branch already (a restart, a fix round, the
owner's answer) keeps it: one issue, one branch, one pull request. Work in `.claude/worktrees/BRANCH` when it exists
(read `git status` first: a stopped run can leave changes that nobody checked), else run `mise run start BRANCH`, which
takes the branch with its commits instead of a new one from main. Never open a second pull request for the issue.

## A machine that outlives the run

A run that started a machine or a server that outlives the run (a practice VM: the product's AGENTS.md names them
and the command that stops each) stops it before the ready mark of "When you are done" step 6 (in a fix round too, before each mark),
and at any other end of the run, also when a step failed. Do it before that section's step 7 ends the turn, not after it. Such a
machine holds the machine's ports and blocks the owner's own runs (one once stood for two days).

## After an approve

A failed required check, or a conflict that the branch update found, can send an approved pull request back to
a fix round ("When a review asks for changes").
When the pull request was approved, the workflow's
comment starts the count again: the review after your fix is round 1, and its approve turns auto-merge on again. When
the pull request changes a code owner's file, or a guarded file whose guard check did not pass, that approve sends the
issue back to Owner action with the label `owner-approval-needed` and a failed check `verdict` until the owner's label, as for the first approve (agents/README.md "The guards").

After an approve, push nothing more to the branch: a commit after it leaves the new head without the check `verdict` and
starts the loop again. A pull request that is only behind main needs no update: nothing merges main into it, and GitHub
merges it as it is. The branch update is not yours either: the workflow `branch-update` finds a conflict with
main after another pull request merged, and sends the pull request back; then you merge main as in a fix round.
The review workflow gives the approve's check to a merge of main by itself, as long as the merge is the automatic one,
whatever main changed.

## Failed gates on an approved head

An exception, only when the file `.github/workflows/verdict-rerun.yml` exists on main (a `workflow_run` workflow runs from
main, so check main's copy, not your branch's: `git fetch -q origin main && git cat-file -e
origin/main:.github/workflows/verdict-rerun.yml`): when the
gates failed on an approved head and no change of yours would fix them (a flaky check that your branch did not cause),
do not push and do not mark the pull request ready. A run that failed only in a setup step, or that GitHub failed at startup with no
job, or whose `web` job failed in the browser suite with no test failed after its retry, gets one rerun with no person (the workflow `gates-retry`; the review watchdog when `gates-retry` missed it); for any other failure the owner reruns the failed job (an app cannot). A red label run only copies the head's newest full `gates` run (agents/README.md "Setting up a product"): the owner reruns that full run, because a rerun of the label run copies the same result and fails again. When the full run passes, a new label run clears the red label run's check: the owner adds a label that no workflow or script reads (not `recheck`, `owner-approved`, `apply-workflow-patch`, `decide` or a label of the owner's action), and then removes it: that starts it (agents/README.md "Setting up a product"). When the gates
then pass on the same head, that workflow writes the check `verdict` from the approve, with no new review. First read the
failed `gates` run of the head (`gh run list --branch BRANCH --workflow gates.yml --json databaseId,headSha,attempt,status,conclusion,updatedAt`,
then match `headSha`; a completed run's `updatedAt` is its end time). When it ended less than 2 minutes ago, or its attempt 2 is queued or in progress, `gates-retry`'s
rerun can come or runs. When it failed in attempt 1 with no job (`gh api repos/OWNER/REPO/actions/runs/ID/jobs --jq .total_count`
prints 0) and ended less than 25 minutes ago, the review watchdog's rerun can come: when `gates-retry` failed at startup too (as
on 2026-11-09), the watchdog's next pass (the cron, or the end of a `gates` or review run, which waits for the 5 minutes) reruns such a run 5 minutes or more after its end. In
either case, do not wait in the session (the owner's call, 2026-11-16: no session waits) and do not mark the
pull request draft: end your turn. While a rerun runs or can still come (25 minutes for the watchdog's), the orchestrator starts no session and
escalates nothing (the owner's call, 2026-11-18). A rerun that passes writes the check `verdict` from the approve, and a
rerun that fails sends a message again (step 7 of "When you are done"). This holds for an attempt 2 of either workflow: both
rerun with GitHub Actions' own token, after which `verdict-rerun` may not start. When the attempt 2 passed and the check
`verdict` still fails after 5 minutes, the owner reruns the gates once more (agents/README.md "Review rounds"). A check `verdict` that failed with the title "Waits for the owner's label" is no such failure: the gates passed, and the head waits for the owner's label. Then read the check `verdict` of the head (`gh pr checks N`): when it passes already, or failed with that title, the owner's rerun came before your run, and
the issue is in Approved, merged, or in Owner action for a code owner's file (or a guarded file whose guard check did not pass) without the owner's label (its check `verdict` fails until the label); do nothing more and
stop. Else, when no rerun can come or runs, say in a
comment on the issue that the gates failed for a cause outside the branch, move the issue to Owner action and add the label
`rerun-needed` to the pull request ("Asking the owner"), then stop: the owner's rerun is the answer. Without that
file on main, or when the failure is yours, fix it and mark the pull request ready again ("When a review asks for
changes").
