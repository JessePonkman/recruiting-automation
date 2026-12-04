#!/bin/bash
# Usage: snapshot.sh start|check [tests-ok]   (SubagentStart / SubagentStop pair)
# Catches writes the PreToolUse guard cannot see (shell redirection, sed -i, cp, python -c ...).
#   start: record a content hash of every project file (minus build/test artifacts; minus test files when "tests-ok").
#   check: re-record; any difference means the agent changed files it must not touch -> exit 2 (one retry) and log it.
# ponytail: hashes every non-ignored file per run (O(files)); fine for small/medium repos, narrow with git pathspecs if slow.
. "$(dirname "$0")/lib.sh"
id=$(jq -r '.agent_id // empty' <<<"$input"); [ -z "$id" ] && exit 0
art='^\.dev-team/|^\.metrics/|^target/|^\.claude/worktrees/|(^|/)__pycache__/|\.pyc$|(^|/)\.coverage|(^|/)\.pytest_cache/|(^|/)\.venv/|\.egg-info/'
tests='(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|_test\.[^/]*$|\.test\.[^/]*$|\.spec\.[^/]*$'
m=$2
snap() {
  git ls-files -co --exclude-standard | grep -vE "$art" | { [ "$m" = tests-ok ] && grep -vE "$tests" || cat; } \
    | while IFS= read -r f; do [ -f "$f" ] && printf '%s %s\n' "$(git hash-object "$f")" "$f"; done | sort -k2
}
f=".dev-team/.snap/$id"
case $1 in
  start) mkdir -p .dev-team/.snap; snap > "$f" ;;
  check)
    [ -f "$f" ] || exit 0
    changed=$(diff "$f" <(snap) | grep '^[<>]' | cut -c3- | awk '{print $2}' | sort -u)
    [ -z "$changed" ] && { rm -f "$f"; exit 0; }
    note "$(jq -r '.agent_type // "agent"' <<<"$input") modified files it must not touch: $(echo $changed)"
    [ "$(jq -r '.stop_hook_active // false' <<<"$input")" = true ] && { rm -f "$f"; exit 0; }
    printf 'You changed files you are not allowed to change:\n%s\nRevert them now (git checkout -- <file> for tracked files, delete new files) and report any needed change to the implementer instead.\n' "$changed" >&2
    exit 2 ;;
esac
