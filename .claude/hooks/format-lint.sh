#!/bin/bash
# PostToolUse (Edit|Write): format, then lint/typecheck. Lint failures go back to the agent (exit 2).
# ponytail: runs the commands as configured per edit; use {file} in project.env to scope them if slow.
. "$(dirname "$0")/lib.sh"
f=$(jq -r '.tool_input.file_path // empty' <<<"$input")
[[ "$f" == */.dev-team/* ]] && exit 0
run format "$FORMAT_CMD" >/dev/null
run lint "$LINT_CMD" >&2 || exit 2
