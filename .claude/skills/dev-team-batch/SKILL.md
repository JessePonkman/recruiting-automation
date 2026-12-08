---
name: dev-team-batch
description: Run several independent tasks in parallel, each in its own worktree, each ending in its own PR
argument-hint: <task 1> ;; <task 2> ;; <task 3>
---

Tasks (separated by `;;`): $ARGUMENTS

Subagents can't spawn subagents, so each task gets ONE general-purpose agent that plays all the roles itself. In a SINGLE message, launch one Agent call per task with `isolation: "worktree"` and `run_in_background: true`. Prompt for each:

> Task: <task>. You are a one-agent dev team in your own worktree. Read `.claude/agents/planner.md`, `tester.md`, `implementer.md`, `reviewer.md` and `pr-creator.md` and perform those roles in this order, following each one's rules: plan → RED tests (confirm they fail for the right reason, then `git add -A`) → implement until green → review your own diff critically as the reviewer would (rubric, `.claude/hooks/scope-check.sh`, `.claude/hooks/security-check.sh branch`, `.claude/hooks/quality-check.sh static`, ponytail-review skill) → GREEN phase (full suite + the plan's end-to-end `verify` checks + `.claude/hooks/quality-check.sh mutate`) → PR. Fix and retry up to 3 rounds. Keep state in `.dev-team/<slug>/plan.json` and `progress.md`; check the plan with `.claude/hooks/validate-plan.sh .dev-team/<slug>/plan.json` before coding (steps need a `files` array each, a `verify` list and a `justification` key). Append stage lines to `progress.md` yourself. Long changes are allowed but need a real `justification` in the plan and in the PR body. Never merge, never deploy. If blocked or the task is ambiguous, stop and report why instead of guessing. Final reply: PR URL, rubric verdict, e2e results, any `lessons:` worth remembering, open issues.

Tasks must be independent (no shared files/ordering). If two clearly overlap, warn me before launching. When notified, summarize each task: PR URL, status, issues, and its usage (tokens, tool uses, duration) as a cost/time table. Offer the collected `lessons:` for `## Lessons` in `CLAUDE.md`; append only with my OK. Deploying stays manual: use `/dev-team` or the deployer after merge.
