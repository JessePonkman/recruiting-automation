#!/bin/bash
# Single PreToolUse entry point (wired in settings.json), dispatching on the calling subagent's `agent_type`.
# Why here and not in each agent's frontmatter: tested on Claude Code 2.1.335, `hooks:` in agent frontmatter did NOT fire
# (the tester wrote a production file, the reviewer ran `touch`), while settings.json hooks fire for subagent calls too.
# Main-session calls have no agent_type and are never restricted here.
# ponytail: Bash is only guarded for planner/reviewer (allowlist), pr-creator and deployer. The tester's Bash is unrestricted,
#           so it could still write production files via shell redirection; tighten with a Bash allowlist if that bites.
input=$(cat)
a=$(jq -r '.agent_type // empty' <<<"$input"); t=$(jq -r '.tool_name // empty' <<<"$input")
d=$(dirname "$0")
run() { local s=$1; shift; printf '%s' "$input" | "$d/$s" "$@"; }   # forwards stdout/stderr/exit code
case "$a:$t" in
  tester:Edit|tester:Write) run only-tests.sh ;;
  planner:Bash|reviewer:Bash) run readonly-bash.sh ;;
  pr-creator:Bash)
    run deny-bash.sh 'git push.*(--force|-f( |$)|--delete)|git push[^;&|]* (main|master)( |$)|gh pr merge|git reset --hard' || exit $?
    run commit-guard.sh ;;
  deployer:Bash) run ask-bash.sh 'prod|rollback|rollout undo|--force' ;;
esac
