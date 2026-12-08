# Agent instructions

The project instructions live in [`CLAUDE.md`](CLAUDE.md); read it first. It works for any coding agent (Claude Code, Grok Build, ...).

## Harness layout (shared by Claude Code and Grok Build)

- `.claude/skills/<name>/SKILL.md`: the workflows `dev-team`, `dev-team-batch`, `dev-team-test` (plus vendored `ponytail*`). Both tools read this folder, so there is no `.grok/` copy to keep in sync.
- `.claude/agents/*.md`: the pipeline roles (planner, tester, implementer, reviewer, pr-creator, deployer).
- `.claude/hooks/*.sh` + `.claude/settings.json`: the guardrails. They are plain shell scripts wired by `settings.json`.
- `.claude/project.env`: the single place for build, lint, test and audit commands.
- `scripts/qa.sh up|down|status`: the isolated QA stack used by `dev-team-test`.

## Using it from Grok Build

- Run `/hooks-trust` once so project hooks are allowed; without it the guardrails do not run.
- Not verified in Grok: the skills and agents are read from `.claude/`, but the tool-name mapping inside the agent files (Claude tool names) and the hook payload format have not been tested there. Run a small `/dev-team` task and check that `.dev-team/<slug>/progress.md` gets its stage lines before trusting the gates.
