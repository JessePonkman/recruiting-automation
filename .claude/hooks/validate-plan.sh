#!/bin/bash
# Usage: validate-plan.sh plan.json   (or JSON on stdin with "-"). Exit 1 and list problems if the plan is malformed.
# Agents and hooks read steps[].files, steps[].passes and verify[], so their shape is checked mechanically.
f=${1:--}; [ "$f" = - ] && f=/dev/stdin
if [ "$f" = /dev/stdin ]; then body=$(cat); else body=$(cat "$f"); fi
[ -z "$(printf '%s' "$body" | tr -d '[:space:]')" ] && { echo "plan is empty: no JSON received"; exit 1; }
out=$(printf '%s' "$body" | jq -r '
  if type!="object" then "plan is not a JSON object" else
  ( (if (.task|type)!="string" or (.task|length)==0 then "task: missing or empty" else empty end),
    (if (.steps|type)!="array" or (.steps|length)==0 then "steps: missing or empty" else
       (.steps[] | . as $s | (
          (if (.id|type)!="number" then "a step has no numeric id" else empty end),
          (if (.desc|type)!="string" then "step \($s.id): desc missing" else empty end),
          (if (.files|type)!="array" or (.files|length)==0 then "step \($s.id): files must be a non-empty array INSIDE the step" else empty end),
          (if (.passes|type)!="boolean" then "step \($s.id): passes must be a boolean" else empty end))) end),
    (if (.verify|type)!="array" or (.verify|length)==0 then "verify: needs at least one end-to-end check" else empty end),
    (if has("justification")|not then "justification: key missing (use \"\" if not needed)" else empty end) ) end' 2>&1) || { echo "plan is not valid JSON: $out"; exit 1; }
[ -z "$out" ] && exit 0
echo "$out"; exit 1
