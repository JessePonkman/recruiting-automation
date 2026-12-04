#!/bin/bash
# PreToolUse (Bash): force a human confirmation prompt when the command matches the regex in $1.
cmd=$(jq -r '.tool_input.command // empty')
if [[ "$cmd" =~ $1 ]]; then
  jq -n --arg r "Human confirmation required: $cmd" \
    '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"ask",permissionDecisionReason:$r}}'
fi
