#!/bin/bash
# Usage: scope-check.sh [plan.json]. Report only (always exit 0); the reviewer judges.
# Reports: files changed outside the plan, dependency-manifest changes, and a WARNING for very long changes.
# There is deliberately NO line limit that blocks a change; long changes just need a written justification.
cd "$(git rev-parse --show-toplevel)" || exit 0
[ -f .claude/project.env ] && . .claude/project.env
plan=$1; limit=${LONG_CHANGE_LINES:-400}
base=$(git merge-base HEAD main 2>/dev/null || git merge-base HEAD master 2>/dev/null || git rev-parse HEAD)
changed=$( { git diff --name-only "$base"; git ls-files --others --exclude-standard; } | sort -u)
[ -z "$changed" ] && { echo "scope-check: no changes"; exit 0; }

echo "== files changed =="; echo "$changed"

if [ -n "$plan" ] && [ -f "$plan" ]; then
  out=$(grep -vxF -f <(jq -r '.steps[].files[]?' "$plan") <<<"$changed" | grep -vE '(^|/)(tests?|__tests__|spec)/|test_[^/]*$|_test\.[^/]*$|\.test\.[^/]*$|\.spec\.[^/]*$')
  echo "== outside the plan (tests excluded) =="; echo "${out:-none}"
  just=$(jq -r '.justification // empty' "$plan")
fi

deps=$(grep -E '(^|/)(package(-lock)?\.json|requirements[^/]*\.txt|pyproject\.toml|poetry\.lock|Pipfile(\.lock)?|go\.(mod|sum)|Cargo\.(toml|lock)|Gemfile(\.lock)?|pom\.xml|build\.gradle(\.kts)?|composer\.(json|lock)|yarn\.lock|pnpm-lock\.yaml)$' <<<"$changed")
echo "== dependency manifests changed =="; echo "${deps:-none}"
[ -n "$deps" ] && echo "NOTE: new dependencies must be listed in the plan and justified."

n=$( { git diff --numstat "$base" | awk '{a+=$1+$2} END{print a+0}'; git ls-files --others --exclude-standard | xargs cat 2>/dev/null | wc -l; } | paste -sd+ - | bc)
echo "== size =="; echo "$n changed lines (warn threshold $limit)"
if [ "$n" -gt "$limit" ]; then
  echo "WARNING: very long change ($n lines). Not blocked, but it must be very well justified."
  echo "justification in plan.json: ${just:-<MISSING>}"
fi
exit 0
