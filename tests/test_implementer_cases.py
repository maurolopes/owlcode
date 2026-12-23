"""OWL-138: agents/implementer.md holds the common path of a run, and agents/implementer-cases.md the rare cases.

The move lost no rule: each sentence of the brief as it was before the move (the commit BEFORE) is in one of the two
files, except the sentences of REWRITTEN, which the move changed on purpose. A later change that rewrites or removes a
moved sentence adds it to REWRITTEN with its reason, as a later change of any rule updates its test."""
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BRIEF = REPO / "agents" / "implementer.md"
CASES = REPO / "agents" / "implementer-cases.md"
BEFORE = "216c3a6"  # main before OWL-138: the last commit with the whole brief in implementer.md
LIMIT = 20_000  # the common path stays under 20 kB (OWL-138 "Done when")

# The old brief's sentences that the move changed on purpose, each with the reason.
REWRITTEN = {
    "When the blocker is Canceled, do the same, and the comment also says that your branch holds the blocker's commits: the next run starts a new branch from main (`abc-12-short-name-2`) and copies over only your own commits.":
        'OWL-219: a blocker in Duplicate ends a draft stack like a canceled one',
    'Its pull request\'s latest verdict asks for changes, or a required check failed, or the branch update found a conflict with main (the workflow `branch-update`\'s comment on the pull request), and the pull request is still ready for review: go to "When a review asks for changes".':
        'OWL-156: the resume does steps 3 and 4 first, after the claim at step 2',
    "(Whoever starts the run checks the blockers: the orchestrator, or the owner's own start.)":
        'OWL-156: shortened to keep the brief under 20 KB; the starter is the orchestrator or the owner',
    'An issue whose fix no session took within 5 minutes of the event (`claim_wait_seconds`) gets one new session from the orchestrator, which resumes the issue from its pull request (a fix round, "Before you change a file" step 4; the owner\'s call, 2026-11-16).':
        'OWL-156: the claim is step 2 of "Before you change a file" now',
    'Claim the round first: convert the pull request to draft (`gh pr ready N --undo`) before your first change, then write the run line on the issue ("Before you change a file", step 4).':
        'OWL-156: the claim is step 2 of "Before you change a file" now',
    'When the new issue needs a choice that the owner has not made, file it with no open choice in its text, and file a `Question:` issue that blocks it, as agents/planner.md "The issue" (State) says: the owner then moves the work issue to Todo with no search for a decision.':
        'OWL-127: the choice is the new issue\'s section "Decision", and the issue goes to Decide (DECISIONS.md "Two states wait on the owner")',
    "When it failed in attempt 1 with no job (`gh api repos/OWNER/REPO/actions/runs/ID/jobs --jq .total_count` prints 0) and ended less than 25 minutes ago, the review watchdog's rerun can come: when `gates-retry` failed at startup too (as on 2026-11-09), the watchdog's pass every 15 minutes reruns such a run 5 minutes or more after its end.":
        "OWL-133: the watchdog also starts on the end of a gates or review run, so its pass is no longer every 15 minutes",
    'It carries `restart`: remove the label before anything else (`unlabel KEY restart`).':
        'now cases "A restart", which names the case in its own words',
    'Write the run line (below), then go on from step 5, with the issue as it is now.':
        'cases "A restart" names the step of implementer.md',
    'It is a draft stack ("A draft stack" below): the newest of its comments that start with "Draft stack" says "Draft stack on KEY" (a later "Draft stack ended on KEY" clears the mark), its branch is on origin, and it has no pull request.':
        'cases "A draft stack", its paragraph "The resume"',
    'It resumes when its blocker is Done, when the blocker is in Decide, Escalated or Canceled (go to step 5 of that section), or when the blocker\'s branch has commits that its branch does not have: go on at that section\'s step that fits.':
        'the paragraph is inside "A draft stack" now: "step 5 above"',
    "The 10 minutes are the orchestrator's `started_elsewhere_seconds`: change both together.":
        'cases "The run line" names the step',
    'Claim the issue as step 4 says, write the run line (step 4), and write one more comment on it: `Draft stack on KEY (branch BLOCKER-BRANCH)`.':
        'the section has a step 4 of its own now, so the step names its section',
    'That comment is the mark that a later run reads (step 4 of "Before you change a file").':
        'the mark is read in "The resume" of the same section now',
    'A run may stop while it waits; the next one resumes here (step 4).': 'as above: "The resume"',
    'works ahead of that blocker\'s merge (also the new issue of a split pull request: "When you are done", step 0, whose text names the branch that holds its commits: start the worktree from that branch).':
        'the split is cases "A split over 400 lines" now',
    'When your issue needs the change first, it is a task that must come first: follow the bullet "When you find a task that must come first" above, but link no issues: move your issue to Backlog (`state KEY Backlog`), write its trigger line (`trigger KEY --when "the loop bump that contains LOOP-ISSUE-URL merges"`), and stop (agents/README.md "Setting up a product").':
        'the bullet is cases "A task that must come first" now',
    'Work you find on the way becomes a new issue, its first line `Found in KEY` (for an issue that a product\'s run files in the loop\'s team, the line above says otherwise), its one Area label, a priority, a size and the difficulty labels (`needs-judgment`, `intricate`, both or neither) as agents/planner.md "The issue" defines them, never part of this pull request and never labelled `follow-up` (that label is the reviewer\'s: agents/README.md "Follow-ups"): `python3 .github/linear.py create TEAM --title TITLE --body-file FILE --label AREA [--label needs-judgment] [--label intricate] --priority P --size S`.':
        'the line above is cases "The loop\'s files" now',
    'Label the pull request with the issue\'s Area (`gh pr create --draft --label AREA`; with the REST fallback below, add it after: `gh pr edit NUMBER --add-label AREA`), so the owner can find the pull request of an Area.':
        'the fallback is cases "A failed call" now',
    'The fallbacks of "While you work" (git outside the sandbox when SSH fails, the REST call when `gh pr create` fails) are for a failure only.':
        'the fallbacks are cases "A failed call" now',
    'When the harness refuses a call and the run cannot do the same step another way inside the rules, the refusal is a case of this section.':
        'the section is cases "A refused tool call" now, a case of "Asking the owner"',
    'For the steps that remain, do everything you can without the owner, and take the screenshots that the product\'s rules ask for: as step 4 says, the pull request\'s text has one line for each screenshot, with its path and what it shows.':
        'the screenshot line is cases "What the owner sees" now',
    'When the second mark also starts no review, write one comment on the issue, move it to Escalated, add the label `escalated` to the pull request ("Asking the owner"), and end your turn as step 7 says.':
        'cases "A ready mark that starts no review" names the section of step 7',
    '**A handoff that starts a review.** When the run hands the owner a step that starts a review (a workflow patch to apply and a ready mark, "Before you change a file" step 6, where the label\'s workflow makes the mark; a review that no ready mark started, step 6 above), it ends its turn at its comment too.':
        'cases "The orchestrator\'s messages" names the section of step 6',
    'The review that the owner\'s step starts writes a verdict, and a verdict that asks for changes reaches a session as this step says: the orchestrator\'s message, or its new session (once the owner\'s mark started a review that asked for changes, and no session read it; the orchestrator\'s message and its new session now carry such a verdict to a session).':
        'cases "The orchestrator\'s messages" names step 7',
    'A run that started a machine or a server that outlives the run (a practice VM: the product\'s AGENTS.md names them and the command that stops each) stops it before the ready mark of step 6 (in a fix round too, before each mark), and at any other end of the run, also when a step failed.':
        'cases "A machine that outlives the run" names the section of step 6',
    'Do it before step 7 ends the turn, not after it.': "as above, for step 7",
    'Without that file on main, or when the failure is yours, fix it and mark the pull request ready again as above.':
        'cases "Failed gates on an approved head" names the fix round',
    'Answer in one comment on the pull request: each finding\'s id and what you did.': 'the same as step 3 of "The round in order"',
    'Run the gates on your fixes (after a failure, rerun as "While you work" says), merge main if it moved, then push.':
        'the same as steps 2, 4 and 5 of "The round in order"',
    'Then mark the pull request ready again (`gh pr ready N`), and check the mark as "When you are done" step 6 says: that mark, not a push, starts round 2.':
        'step 6 of "The round in order" says it: "that mark, not a push, starts the next round"',
    '6. `gh pr ready N`, then check within 2 minutes that a review run started ("When you are done" step 6).': "as above",
    'When the change needs a file that `.github/CODEOWNERS` names, or touches AGENTS.md\'s section "Autonomous runs" or a `## ` heading (agents/README.md "The guards" lists them), the owner must review it.':
        "OWL-130: CODEOWNERS names only the owner's files; AGENTS.md's section is a guarded change",
    "Push it with the rest, as the other change of the fast lane's rule 4 (`limits.toml`): the pull request goes through its review, then waits for the owner's merge or the label `owner-approved`, whatever the issue's Area.":
        "OWL-130: an owner's limit in limits.toml is a guarded change, which the guard check decides",
    'When the pull request changes a code owner\'s file, that approve sends the issue back to Escalated with the label `escalated` and the owner merges it, as for the first approve (agents/README.md "The guards").':
        "OWL-130: a guarded file whose guard check did not pass waits too",
    "Then read the check `verdict` of the head (`gh pr checks N`): when it passes already, the owner's rerun came before your run, and the issue is in Approved, merged, or in Escalated for a code owner's file without the owner's label (the owner merges it); do nothing more and stop.":
        "OWL-130: as above, a guarded file whose guard check did not pass",
    "Only the owner can do it: the owner's login or account, a secret, a real inbox, a person's eyes on a page or an email, a product or design judgement, a measurement on the owner's data, a backup, a server, and a measurement that no limit decides (one that a person must read).":
        "OWL-249: a measurement that an agent can reach is a measurement issue, and `hands-off` is only for what a person must do",
}


def flat(text: str) -> str:
    """The text as one line: no line breaks, no list marks, no headings and no bold marks, so a sentence that moved into
    a list or out of one, or that wraps at another word, still matches. Headings are left out."""
    text = re.sub(r"(?m)^#+ .*$", "", text)  # a heading is no rule, and the move adds headings
    text = re.sub(r"(?m)^\s*(?:-|\d+\.)\s+", "", text)
    return " ".join(text.replace("**", "").split())


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.)])\s+(?=[A-Z*`(])", flat(text)) if s]


def old_brief() -> str:
    done = subprocess.run(["git", "show", f"{BEFORE}:agents/implementer.md"], cwd=REPO,
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, f"the commit {BEFORE} is not in this clone (a shallow checkout?): {done.stderr}"
    return done.stdout


def _renamed_in_owl_128() -> dict[str, str]:
    """OWL-128: Escalated is renamed Merge and the label `escalated` is renamed `merge`: each old sentence that names
    one of them is gone from the briefs as it was written, and its new wording is the same rule."""
    new = flat(BRIEF.read_text()) + " " + flat(CASES.read_text())
    return {s: "OWL-128: the state Escalated is now Merge, and the label `escalated` is now `merge`"
            for s in sentences(old_brief()) if ("Escalated" in s or "`escalated`" in s) and s not in new}


REWRITTEN.update(_renamed_in_owl_128())


def test_the_common_path_is_under_20_kb():
    assert len(BRIEF.read_bytes()) < LIMIT


def test_each_sentence_of_the_old_brief_is_in_the_brief_or_in_the_cases():
    new = flat(BRIEF.read_text()) + " " + flat(CASES.read_text())
    rewritten = {flat(s) for s in REWRITTEN}
    lost = [s for s in sentences(old_brief()) if s not in new and not any(s in r or r in s for r in rewritten)]
    assert lost == [], "\n\n".join(lost)


def test_each_rewritten_sentence_was_in_the_old_brief():
    """An entry of REWRITTEN that the old brief never held hides nothing: it is a typo or a stale line."""
    old = flat(old_brief())
    assert [s for s in REWRITTEN if flat(s) not in old] == []


def test_each_rewritten_sentence_is_gone_and_has_its_reason():
    """An entry whose sentence is still in a file word for word hides nothing; each entry says why it changed."""
    new = flat(BRIEF.read_text()) + " " + flat(CASES.read_text())
    assert [s for s, why in REWRITTEN.items() if flat(s) in new or not why] == []


def headings() -> list[str]:
    return re.findall(r"(?m)^## (.+)$", CASES.read_text())


def test_each_pointer_of_the_brief_names_a_heading_of_the_cases():
    named = re.findall(r'cases "([^"]+)"', " ".join(BRIEF.read_text().split()))
    assert named and sorted(set(named) - set(headings())) == []


def test_each_case_is_named_where_it_applies():
    """A heading that no line names is a case that no run reads."""
    brief = " ".join(BRIEF.read_text().split())
    cases = " ".join(CASES.read_text().split())
    alone = [h for h in headings() if f'cases "{h}"' not in brief and cases.count(f'"{h}"') == 0]
    assert alone == []


def test_the_brief_names_the_cases_file_and_the_cases_name_the_brief():
    assert "agents/implementer-cases.md" in BRIEF.read_text()
    assert "agents/implementer.md holds the common path" in CASES.read_text()
