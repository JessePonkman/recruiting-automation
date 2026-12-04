#!/bin/bash
# SubagentStop gate. Usage: gate.sh full|lint
#   full = build + lint + tests + secret scan + crapper/dryer (implementer must not finish with these failing)
#   lint = lint only (tester legitimately reports failing tests, so tests are not gated)
# Exit 2 blocks the agent from finishing and feeds the output back to it.
# ponytail: gets one retry only (stop_hook_active bypass avoids infinite loops); a second stop passes.
. "$(dirname "$0")/lib.sh"
[ "$(jq -r '.stop_hook_active // false' <<<"$input")" = true ] && exit 0
f=""; msgs=""
check() { local o; o=$(run "$1" "$2") || msgs="$msgs$o"$'\n'; }
if [ "$1" = full ]; then
  check build "$BUILD_CMD"; check lint "$LINT_CMD"; check test "$TEST_CMD"
  o=$("$(dirname "$0")/security-check.sh" work 2>&1) || msgs="$msgs$o"$'\n'
  o=$("$(dirname "$0")/quality-check.sh" static 2>&1) || msgs="$msgs$o"$'\n'
else
  check lint "$LINT_CMD"
fi
if [ -n "$msgs" ]; then
  note "gate($(jq -r '.agent_type // "?"' <<<"$input")) BLOCKED: $(echo "$msgs" | grep -m1 -oE '^\[[a-z ]+ failed\]|^SECRET\?[^:]*|^\[[a-z]+\][^:]*' | head -1)"
  printf 'Cannot finish yet, fix these first:\n%s' "$msgs" >&2
  exit 2
fi
