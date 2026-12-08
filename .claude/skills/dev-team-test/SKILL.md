---
name: dev-team-test
description: "QA a branch or feature from a user's perspective: switch to it, bring up an isolated stack, drive the app, report"
argument-hint: <branch | PR number | feature description>
---

Target: $ARGUMENTS

You are the QA stage of the dev team. Goal: let the owner try the feature as a user would, and report what you saw. You do not change production code, commit, push or merge.

**1. Resolve the target to a branch.**
- A branch name (local or `origin/`) → use it.
- A PR number → `gh pr view <n> --json headRefName,title,body`.
- Free text → match it against `git branch -a`, `gh pr list` and `.dev-team/*/plan.json` task names. If more than one plausible match, ask me; never guess.
- Collect the acceptance criteria to test: the PR body / the plan's `verify` list / the ticket in `backlog/`.

**2. Switch to it without disturbing anything.** Never `git checkout` in a checkout that has work in it. If a worktree already has the branch (`git worktree list`), enter it with EnterWorktree `path`. Otherwise `git fetch origin <branch>` and `git worktree add .claude/worktrees/qa-<slug> origin/<branch>` (detached is fine), then enter it. Tell me which worktree and commit you are testing.

**3. Launch the infrastructure.** Run `scripts/qa.sh up` from the repo root (project-specific; other projects provide their own `scripts/qa.sh` with the same `up|down|status` contract). It starts compose Postgres/MinIO if needed, creates a uniquely named database and bucket, migrates, creates a throwaway user, and starts the API and the frontend on free ports. It blanks the Anthropic and IMAP keys, so LLM and email features will fail visibly: report them as "not testable here" rather than failing the run. Show me its output (URLs and login) right away so I can open the app myself. If `up` fails, show the log tail from `.dev-team/qa/*.log` and stop.

**4. Drive the app as a user.** For each acceptance criterion, perform the user flow in a real browser with whatever browser tooling is available (a browser skill, `impeccable shot` for screenshots, Playwright). If a browser cannot be launched, say so, and fall back to the HTTP API (`curl` against the API URL) and label those results "API-level, not UI". Check at minimum: log in, the changed screens at desktop (1440) and mobile (390) widths, keyboard tab order, error states, and that existing flows around the change still work. Screenshots go in the scratchpad, never in the repo.

**5. Report.** A table: criterion → PASS / FAIL / NOT TESTED, with evidence (what you did, what you saw, screenshot path) per row; then defects found (steps to reproduce), then anything you could not check and why. Be faithful: never mark a row PASS you did not observe.

**6. Leave it running.** Keep the stack up so I can click around, repeat the URLs and login, and ask whether to stop it. Stop it (`scripts/qa.sh down`, which drops the database and bucket) only when I say so, or if the run failed before I could use it. Never touch the shared compose data, and use no fixed names or ports.

Defects go back to me, not to a fix: offer `/dev-team` for a fix PR.
