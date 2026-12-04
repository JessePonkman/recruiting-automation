#!/bin/bash
# Usage: quality-check.sh static|mutate
#   static = crapper (CRAP score) + dryer (duplication) on the changed Python source files. Fast enough for gates.
#   mutate = mutator (mutation testing) on the same files. Slow; run it once in the tester's GREEN phase.
# Exit 1 on any finding. Tools are vendored in $QUALITY_TOOLS_DIR (default tools/); each creates its own .venv on first run
# (needs network once). Enable/disable with QUALITY_TOOLS in .claude/project.env ("" disables all).
# Thresholds: CRAP_MAX (default 10), DRY_THRESHOLD (default 0.8). Output is kept short; full reports are in .metrics/.
# ponytail: only changed non-test .py files are analyzed (explicit paths, not --changed, so "no changes" is handled here);
#           dryer's exit code is 0 even when it finds duplicates, so we fail on its "DUPLICATE" lines instead.
cd "$(git rev-parse --show-toplevel)" || exit 0
[ -f .claude/project.env ] && . .claude/project.env
tools=${QUALITY_TOOLS-"crapper dryer mutator"}; dir=${QUALITY_TOOLS_DIR:-tools}
mode=${1:-static}; bad=0

base=$(git merge-base HEAD main 2>/dev/null || git merge-base HEAD master 2>/dev/null || git rev-parse HEAD)
files=($( { git diff --name-only --diff-filter=d "$base"; git ls-files --others --exclude-standard; } | sort -u \
  | grep -E '\.py$' | grep -vE '(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|_test\.py$|^tools/' ))
[ ${#files[@]} -eq 0 ] && { echo "quality-check ($mode): no changed Python source files, skipped"; exit 0; }

enabled() { [[ " $tools " == *" $1 "* ]]; }
tool() {  # tool <name> <args...>: runs vendored tool, prints output, returns its exit code
  local n=$1; shift
  [ -x "$dir/$n/$n" ] || { echo "note: $dir/$n/$n not found, $n skipped" >&2; return 0; }
  "$dir/$n/$n" "$@" 2>&1
}

if [ "$mode" = static ]; then
  if enabled crapper; then
    out=$(tool crapper --threshold "${CRAP_MAX:-10}" "${files[@]}") || {
      echo "[crapper] CRAP score above ${CRAP_MAX:-10}: split the function, test it, or both (worst first):"
      echo "$out" | head -15; bad=1; }
  fi
  if enabled dryer; then
    out=$(tool dryer --threshold "${DRY_THRESHOLD:-0.8}" "${files[@]}")
    if [ $? -ne 0 ] || grep -q '^DUPLICATE' <<<"$out"; then
      echo "[dryer] duplicated code at similarity >= ${DRY_THRESHOLD:-0.8}: remove the duplication:"
      echo "$out" | head -20; bad=1
    fi
  fi
elif [ "$mode" = mutate ]; then
  if enabled mutator; then
    out=$(tool mutator "${files[@]}") || {
      echo "[mutator] surviving mutants or failing baseline (exit != 0). Survivors: .metrics/mutate/*.edn"
      echo "Kill them with better tests; a mutant no test can kill is usually dead or redundant code."
      echo "$out" | tail -25; bad=1; }
  fi
fi

[ $bad = 0 ] && echo "quality-check ($mode): OK"
exit $bad
