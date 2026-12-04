#!/bin/bash
# PreToolUse (Bash): block commands matching the extended regex in $1. Exit 2 blocks.
cmd=$(jq -r '.tool_input.command // empty')
if [[ "$cmd" =~ $1 ]]; then
  echo "Blocked by policy (matches /$1/): $cmd" >&2
  exit 2
fi
