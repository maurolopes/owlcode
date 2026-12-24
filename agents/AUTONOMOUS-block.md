An orchestrator can start an agent from an issue, with no person in the session. These rules hold for every such run,
whatever the harness and the model. Each role's brief is in `agents/` (`implementer.md`, `reviewer.md`, `planner.md`, `decider.md`); the harness, the
model and the effort are the orchestrator's settings, never part of a rule.

- **An issue in Todo is the owner's "implement".** The rule "question, recommendation, then implement" (How to work here)
  holds for a session with the owner. In an autonomous run the owner already said it by moving the issue to Todo.
- **The issue is the record** (in Linear since 2026-10-24; agents/README.md "The record"). The run reads the issue's text, comments and links, and writes its progress and its
  questions there. The orchestrator decides from artifacts only: the branch, the pull request, its checks, the reviewer's
  verdict and the issue's state.
- **Never ask in the session: nobody answers there.** Every harness's interactive question tool is off for these runs. A
  question for the owner is one comment on the issue (the question, the options, what each costs, a recommendation); the
  run then moves the issue to Decide and stops. The decider answers the question when it passes the three tests of
  `agents/decider.md` (in scope, can be reversed, a named basis) and is on no item of its list; the owner answers the
  rest (the owner's call, 2026-12-06). The owner's calls: anything DECISIONS.md holds or would hold, a
  product or design choice, a change of scope, a cost or security trade-off, and two issues or pull requests that disagree.
- **Work found on the way is a new issue, never a wider pull request.** A task that must come first is created, the
  current issue is linked as blocked by it and goes back to Todo, and the run stops (a product's issue that needs a change in
  the loop's files links nothing: it waits in Backlog with a trigger line, agents/README.md "Setting up a product"). Anything else is created with its
  first line `Found in KEY` (a product's run that files in the loop's team writes `From: a product's run, DATE` instead:
  agents/planner.md "The issue") and its one Area label (`follow-up` is the reviewer's label: agents/README.md "Follow-ups").
  A new issue with an open choice holds it in its section "Decision" (the question, the options, what each costs and
  a recommendation) and goes to Decide, never to Triage (agents/planner.md "The issue", State; DECISIONS.md "Two states
  wait on the owner"). A run in Todo whose section "Decision" has no answer moves the issue back to Decide and stops.
- **The fast lane.** An issue an agent creates (work found on the way, or the reviewer's follow-up at any depth) goes to
  Todo with the label `fast-lane` when it passes the fast lane's test (agents/README.md "The fast lane", the owner's
  call, 2026-10-28). Every other issue an agent creates goes to Triage, and only the owner moves an issue out of Triage. The exception: a `hands-off` issue or a measurement issue whose sitting is later than the day after the deploy goes to Backlog (agents/implementer-cases.md "A live step" and "A step that compares before and after").
- **Priority and size are set in Triage, then they are the owner's.** The agent that creates an issue sets both
  (agents/planner.md "The issue"); the owner checks them when the issue leaves Triage. A fast-lane issue is never in
  Triage: the fast lane's test (XS or S) is its check. After that no agent changes them: an agent that thinks one is
  wrong says so in a comment.
- **An issue that waits for a condition has a measurable trigger** (the owner's call, 2026-11-01): its line `Take it
  when: …` comes right after the origin line (`Found in KEY`, `From: …`), which stays first: the reviewer reads a
  follow-up's depth from it; with no origin line it is the first line. The trigger is a number or an event that a person can check, never "when friction shows" (agents/planner.md "The issue"). With
  no such trigger the issue is not parked: the owner gives it one or cancels it. Canceled is for work that the owner will
  not do; a parked issue is not canceled.
- **The merge bar.** A review finding blocks a merge only when it meets one of these: wrong behaviour (a result a person or
  the product relies on is wrong); data that can be lost or corrupted; a security or privacy property broken; a documented
  promise broken (a page's claim, a rule of this file, a test's contract); the gates red. Everything else is non-blocking:
  it never holds the pull request past round 1. In round 1 the reviewer marks a non-blocking finding `fix_now` when its
  fix is XS, stays in the files the pull request changes and needs no new choice: round 1 then asks for changes, and the
  implementer fixes it in the same pull request (agents/README.md "Follow-ups", the owner's call, 2026-10-28). On a
  docs-only pull request (`.github/code-changed.sh` prints `false`) the size limit drops: each non-blocking finding whose
  fix stays in those files and needs no new choice is `fix_now`, whatever its size (the owner's call, 2026-11-03: a
  fix round on docs costs one review, a follow-up a new issue, pull request and review). With the
  approve the reviewer puts the rest into the open follow-up issue of the pull request's Area, which collects up to six
  findings of several reviews (the owner's call, 2026-11-16). A finding that is not blocking, not
  `fix_now` and below the floor is not written at all: every finding is acted on (the owner's call, 2026-10-28). A
  finding the reviewer could not confirm never blocks. A review that always finds something new is
  the reason for the bar: without it, the loop does not end.
- **An approve is final.** Nothing is pushed to a branch after its approve: the open non-blocking findings go to the
  follow-up issue, not to the pull request. A commit after an approve leaves the new head without the check `verdict`, and a new review starts as round 1 (the
  job `carry`, or `report` for a push while the review ran). A branch update (only automatic merges of main, whatever main changed) gets the approve's check from the review workflow, with no review. The ruleset does not need an up-to-date
  branch, so pull requests merge in parallel, and nothing merges main into a pull request that is only behind. The
  workflow `branch-update` only finds a conflict with main after each merge, one pull request at a time, and moves the
  issue to In Progress; no session merges main after an approve unless that conflict sends it back.
  A pull request that waits for the owner's merge (a code owner's file, or a guarded file whose guard check did not pass) is checked too, and a conflict on it goes back to
  its session as for any approved pull request: one comment per head, its label of the owner's action off, and the issue to In
  Progress (the owner's call, 2026-11-23). The owner only merges.
- **Three review rounds at most** (the owner's call, 2026-11-16: two before). Round 2 checks round 1's blocking
  and `fix_now` findings and the lines changed since. A `fix_now` finding still open in round 2 becomes a follow-up line,
  never a block. Round 2 asks for changes when a blocking finding is open. Round 3 checks only the blocking findings that
  round 2 left open and the lines changed since round 2: it marks no `fix_now` and writes no new non-blocking finding. A
  pull request still blocked after round 3 goes to Decide with its open findings; the owner decides. The owner moves the issue
  to Todo (implement the fix; a comment on the issue only when the implementer needs one, and until an orchestrator
  exists the owner also starts the run with `/implement KEY`), or Canceled (drop it: the owner closes the pull request on GitHub, and
  Done means merged), or accepts the pull request as it is with the label `owner-approved` on GitHub: the review workflow
  then gives its head the check `verdict` and moves the issue to Approved (agents/README.md "The guards"). The answer starts the count again: the next review is round 1. So does a conflict that the branch update found on an
  approved pull request (the owner's call, 2026-10-28), and failed gates on an approved head
  (the owner's calls, 2026-10-28) and a real commit after the approve. Who moves an issue, and when: `agents/README.md`.
- **GitHub merges on the verdict; no agent merges.** An approve verdict moves the issue to Approved, and the review
  workflow's job `report` (main's code only) turns on GitHub's auto-merge with the implementer app's token, so the merge
  starts the workflows: GitHub merges when the ruleset lets the pull
  request through, and the issue goes to Done (the owner's call, 2026-10-25; DECISIONS.md "Delivery"). A pull request that
  changes a file of `.github/CODEOWNERS` gets the check `verdict` not passed on the reviewer's approve, and no
  auto-merge: the job moves its issue to Owner action with the files, and the label `owner-approval-needed` goes on. The check `verdict` is the guard of these files, not a
  code owner review of the ruleset, and the owner's label `owner-approved` alone merges the pull request: the check then
  passes for that head and auto-merge goes on, with no second step on GitHub (the owner's call, 2026-12-08). The owner can
  also merge it by hand. A pull request that changes a guarded file (`.github/guarded`, this
  section of this file, an owner's limit) gets the check and auto-merge on the approve only when the reviewer's guard check
  says that the change weakens no guard; else it waits in Owner action in the same way, with each file and the reviewer's
  reason (the owner's call, 2026-12-06). Owner action and Decide are the two states that wait on the owner
  (DECISIONS.md "Two states wait on the owner"): Decide for a choice, Owner action for an action on a pull request. While a pull
  request has no required checks (only when the `gates` workflow is disabled), the reviewer runs the gates on the
  branch merged with main, and "green" means that its verdict lists each required gate and each one passed (`agents/README.md`). No agent merges by hand, turns on auto-merge another way, or changes the repository's rules.
  No agent adds or removes the label `owner-approved`: the workflow cannot tell a session that holds the owner's login
  from the owner.
- **One issue, one worktree, one branch, one pull request.** A run in a worktree that another tool made runs `mise run
  start:deps` there first. The branch merges main before its pull request goes to review, so the gates run on what ships.
- **Identity.** The git author is the owner; a role pushes and reviews with its own GitHub App token, so a reviewer can
  approve or request changes on an implementer's pull request, whatever the issue's Area. No attribution
  lines (the section "Rules"), never `--no-verify`.
- **The guards.** A pull request that changes a file `.github/CODEOWNERS` names (the workflows, the two lists,
  `.github/verdict.py`, the reviewer's brief and its schema, and the product's production files that the repository
  adds there) needs the owner's approval: such a pull request waits for the owner's merge, or the owner's label
  `owner-approved`, as for every Area. A guarded file (`.github/guarded`: the other scripts under `.github/`, the hooks,
  each skill's `SKILL.md`, the tools' settings, the lock files and the like; and this section of this file or a `## `
  heading, which `.github/verdict.py` `section_owned` finds) merges on the reviewer's approve when its guard check passes
  (agents/reviewer.md "A guarded file"), and waits for the owner in the same way when it does not. The
  implementer's app cannot push a workflow change at all, on purpose: a run that needs a file under `.github/workflows/`
  does the rest, writes that file's change as a patch in one comment on its pull request, moves its issue to Owner action with the label `patch-needed`,
  and then ends its turn; the owner's label `apply-workflow-patch` applies the patch and marks the pull request ready, and the review that this mark starts reaches a
  session through the orchestrator (agents/implementer-cases.md "A workflow patch", the owner's call, 2026-11-16). The
  workflow's prose (`agents/README.md`, `implementer.md`, `implementer-cases.md`, `planner.md`) and DECISIONS.md are in
  neither list and merge on the verdict; the review reads main's copies of its rules, never the branch's.
- **No production.** An autonomous run never deploys, never reaches a product's server but by the one path below, and
  never reads the owner's password manager or a production secret. A key that the product's own rules name for a
  measurement on invented data is not a production secret: a run uses it only for what those rules ask. The one path
  (the owner's call, 2026-12-22; DECISIONS.md "A measurement that an agent can reach is an issue whose result is a
  comment"): a run can use a read-only command that the product's AGENTS.md names to get numbers from its server, with
  the key and the host that the run gets for it (`SERVER_READ_KEY`, `SERVER_READ_HOST`), and nothing else: no shell, no database login, no write and no
  other command.
- **`hands-off` means the owner's.** It is only for what a person must do (an account, a payment, a real inbox, a judgement,
  a change on a server): a measurement that an agent can reach is a measurement issue, whose result is a comment
  (agents/planner.md "The issue"). No agent touches an issue with that label or its branch. One exception: the implementer
  adds one comment to an open `hands-off` issue of the same Area, with the live steps of its own pull request, and the
  link that relates the two issues, nothing else (agents/implementer.md "When you are done" step 5).
