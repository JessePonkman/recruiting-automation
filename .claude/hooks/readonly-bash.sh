#!/bin/bash
# PreToolUse (Bash): allow only read-only commands (for planner/reviewer). Exit 2 blocks.
# Chains (&&, ||, ;, |) are allowed when EVERY segment is on the allowlist. Rejected outright: output redirection (except
# 2>&1 and 2>/dev/null), backticks, $(...), and flags that execute or write (find -exec/-delete, --output, --pre, --ext-diff...).
# ponytail: regex allowlist, not a shell parser; anything it can't classify is rejected (fails safe, may over-reject).
cmd=$(jq -r '.tool_input.command // empty')
ok='^[[:space:]]*(git([[:space:]]+-C[[:space:]]+[^[:space:]]+)?[[:space:]]+(diff|log|show|status|blame|ls-files|rev-parse|merge-base)|ls|cat|grep|rg|find|head|tail|wc|echo|(\./)?\.claude/hooks/(scope-check|security-check|quality-check)\.sh)([[:space:]]|$)'
bad='(>|[[:space:]]-(exec|execdir|ok|okdir|delete)([[:space:]]|$)|--(output|pre|ext-diff|textconv)([=[:space:]]|$))'
deny() {
  echo "Blocked: read-only agent may only run read-only commands (git [-C dir] diff/log/show/status/blame/ls-files, ls, cat, grep, rg, find, head, tail, wc, echo, .claude/hooks/{scope,security,quality}-check.sh), optionally chained with && ; | (every part must be allowed). No redirection, \$(), backticks or exec/delete flags. Got: $cmd" >&2
  exit 2
}
[[ "$cmd" == *'`'* || "$cmd" == *'$('* ]] && deny
s=$(sed -E "s/2>&1//g; s#2>/dev/null##g; s/\"[^\"]*\"//g; s/'[^']*'//g" <<<"$cmd")   # drop allowed redirects and quoted strings
[[ "$s" =~ $bad ]] && deny
while IFS= read -r seg; do
  [[ -z "${seg//[[:space:]]/}" ]] && continue
  [[ "$seg" =~ $ok ]] || deny
done < <(sed -E 's/&&|\|\||;|\|/\n/g' <<<"$s")
exit 0
