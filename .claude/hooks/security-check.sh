#!/bin/bash
# Usage: security-check.sh staged|work|branch|audit
#   staged = scan staged changes; work = scan all changes vs the base branch incl. untracked (default);
#   branch = work + dependency audit (AUDIT_CMD); audit = dependency audit only.
# Exit 1 if a likely secret is found or the audit fails. Never prints the secret itself, only file + rule.
# ponytail: regex scan of ADDED lines only; set SECRET_SCAN_CMD (e.g. gitleaks) in project.env for deeper scanning.
# Add "secret-scan: ignore" on a line to whitelist a false positive.
cd "$(git rev-parse --show-toplevel)" || exit 0
[ -f .claude/project.env ] && . .claude/project.env
mode=${1:-work}; bad=0
base=$(git merge-base HEAD main 2>/dev/null || git merge-base HEAD master 2>/dev/null || git rev-parse HEAD)

if [ "$mode" != audit ]; then
  if [ "$mode" = staged ]; then
    diff=$(git diff --cached -U0)
  else
    diff=$(git diff "$base" -U0; for u in $(git ls-files --others --exclude-standard); do echo "+++ b/$u"; sed 's/^/+/' "$u" 2>/dev/null; done)
  fi
  added=$(awk '/^\+\+\+ /{f=substr($0,7)} /^\+[^+]/{print f": "substr($0,2)}' <<<"$diff")
  pats=(
    "AWS access key::AKIA[0-9A-Z]{16}"
    "private key::-----BEGIN [A-Z ]*PRIVATE KEY-----"
    "GitHub token::(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{20,})"
    "Slack token::xox[baprs]-[A-Za-z0-9-]{10,}"
    "API key (sk-)::sk-[A-Za-z0-9_-]{20,}"
    "Google API key::AIza[0-9A-Za-z_-]{35}"
    "hardcoded credential::(api[_-]?key|secret|token|passw(or)?d)[\"']?[[:space:]]*[:=][[:space:]]*[\"'][^\"']{12,}[\"']"
  )
  for p in "${pats[@]}"; do
    hits=$(grep -Ei -e "${p#*::}" <<<"$added" | grep -vi 'secret-scan: ignore' | cut -d: -f1 | sort -u | tr '\n' ' ')
    [ -n "$hits" ] && { echo "SECRET? ${p%%::*} in: $hits"; bad=1; }
  done
  names=$(grep '^+++ b/' <<<"$diff" | cut -c7- | grep -E '(^|/)(\.env(\.[^/]*)?|id_rsa|[^/]*\.(pem|p12|pfx))$' | grep -vE '\.env\.(example|sample|template)$')
  [ -n "$names" ] && { echo "SECRET? sensitive file name(s): $(echo $names)"; bad=1; }
  if [ -n "$SECRET_SCAN_CMD" ]; then
    out=$(bash -c "$SECRET_SCAN_CMD" 2>&1) || { echo "[secret scan failed] $SECRET_SCAN_CMD"; echo "$out" | tail -20; bad=1; }
  fi
fi

if [ "$mode" = branch ] || [ "$mode" = audit ]; then
  if [ -n "$AUDIT_CMD" ]; then
    out=$(bash -c "$AUDIT_CMD" 2>&1) || { echo "[dependency audit failed] $AUDIT_CMD"; echo "$out" | tail -30; bad=1; }
  else
    echo "note: AUDIT_CMD not set in .claude/project.env, dependency audit skipped"
  fi
fi

[ $bad = 0 ] && echo "security-check ($mode): OK"
exit $bad
