---
name: dev-team
description: Run the full dev pipeline (plan → red tests → implement → review → green tests → PR → deploy) for a task
argument-hint: <task or ticket description>
---

Orchestrate the dev team for this task: $ARGUMENTS

**Setup**
1. Must be inside a git repo with at least one commit; if not, stop and tell me.
2. Derive a short kebab-case `<slug>` from the task. Enter an isolated worktree named `<slug>` with the EnterWorktree tool (load it via ToolSearch if needed) so all agents work on one isolated branch and parallel tasks never collide.
3. Create `.dev-team/<slug>/` (git-ignored). It holds `plan.json` (steps with `passes` flags) and `progress.md` (append-only log). **Both are written by hooks, not by you** (`save-plan.sh` and `log-stage.sh`, which also create the directory if it is missing). Pass this dir path to every agent so it can resume from it.

**Pipeline** (Agent tool, in order; agents share no context, so give each the task, the task dir, and the previous agent's full output):
1. **planner** → its stop hook validates the JSON and saves it verbatim as `plan.json` (a malformed plan is bounced back to the planner automatically). Never write or edit `plan.json` yourself. Check that `plan.json` exists and the progress log has a `plan.json saved` line; if not, tell me the hooks failed and stop. Show me the plan (including `open_questions` and any `justification`) and wait for approval.
2. **tester, RED phase** → failing tests from the plan. Then run `git add -A` (staging only, no commit) so the reviewer can detect later edits to these tests as unstaged changes.
3. **implementer** → make the tests pass (the stop gate enforces build/lint/tests/secret scan).
4. **reviewer** → rubric verdict. On CHANGES REQUESTED, send findings back to implementer, then re-review. Max 3 rounds, then stop and ask me.
5. **tester, GREEN phase** → full suite + end-to-end `verify` checks + mutation testing. Unkillable mutants (dead/redundant code) go to the implementer. On failure, send back to implementer, then re-test (re-review if production code changed). Max 3 rounds, then stop and ask me.
6. **pr-creator** → open the PR, show me the URL.
7. **deployer** → only after I confirm the PR is merged. Ask me first; do not assume.

**Logging and cost (mechanical).** Do not write stage lines yourself. A `SubagentStop` hook appends one line per stage to `progress.md` (agent, tokens, tool uses, seconds, reviewer verdict), and the stop gate adds a `BLOCKED` line whenever it bounces an agent. After each stage, check that its line appeared; if one is missing, tell me the logging hook failed. You may append free-text context (round number, PR URL) with `echo "<time> orchestrator: ..." >> progress.md`. If a command is blocked by a hook, rerun it as simpler separate commands; never try to bypass a hook.

**At the end**
- Summary: what was done, PR URL, deploy status, and a cost/time table per stage (heaviest stage first) with totals, built from `progress.md` (not from memory).
- Lessons: collect the reviewers' `lessons:` lines (and anything the loops taught you). Drop ones already under `## Lessons` in `CLAUDE.md`. Show me the new ones and, only with my OK, append them to that section (in the worktree, so they travel with the PR).

Rules: stop and report on any blocked or ambiguous step instead of guessing. Keep the worktree until the PR is merged.
