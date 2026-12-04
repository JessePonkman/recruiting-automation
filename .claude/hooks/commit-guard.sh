#!/bin/bash
# PreToolUse (Bash): before `git commit` scan the work tree for secrets; before `git push` also run the dependency audit.
# Exit 2 blocks the command.
. "$(dirname "$0")/lib.sh"
cmd=$(jq -r '.tool_input.command // empty' <<<"$input")
if [[ $cmd =~ git[[:space:]]+commit ]]; then mode=work       # `git add -A && git commit` runs before staging, so scan the whole work tree
elif [[ $cmd =~ git[[:space:]]+push ]]; then mode=branch
else exit 0; fi
out=$("$(dirname "$0")/security-check.sh" $mode 2>&1) || { echo "Blocked by security-check ($mode):" >&2; echo "$out" >&2; exit 2; }
