#!/bin/bash
# Sourced by hooks that receive JSON on stdin. Sets $input, cd's to the session cwd, loads .claude/project.env.
# Kept bash 3.2 compatible (macOS default).
input=$(cat)
_d=$(jq -r '.cwd // empty' <<<"$input" 2>/dev/null); [ -n "$_d" ] && cd "$_d" 2>/dev/null
[ -f .claude/project.env ] && . .claude/project.env

# run <label> <cmd>: no-op if cmd is empty. On failure prints label + last 40 lines of output, returns 1.
run() {
  [ -z "$2" ] && return 0
  local c=${2//\{file\}/$f} out
  out=$(bash -c "$c" 2>&1) && return 0
  printf '[%s failed] %s\n%s\n' "$1" "$c" "$(echo "$out" | tail -40)"
  return 1
}

# task_dir: the active task dir (most recently touched .dev-team/<slug>/). Created on demand, so the hooks never depend on
# the orchestrator remembering to make it: named after the worktree (.claude/worktrees/<slug>) or else the current branch.
task_dir() {
  local d n; d=$(ls -td .dev-team/*/ 2>/dev/null | head -1)
  if [ -z "$d" ]; then
    if [[ "$PWD" == */.claude/worktrees/* ]]; then n=$(basename "$PWD"); else n=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo task); fi
    n=$(printf '%s' "$n" | tr -c 'A-Za-z0-9._-' '-')
    mkdir -p ".dev-team/$n" && d=".dev-team/$n/"
  fi
  echo "$d"
}
# note <text...>: append a timestamped line to the active task's progress.md (no-op without a task dir).
note() { local d; d=$(task_dir); [ -n "$d" ] && printf '%s %s\n' "$(date -u +%H:%M:%SZ)" "$*" >> "${d}progress.md"; return 0; }
