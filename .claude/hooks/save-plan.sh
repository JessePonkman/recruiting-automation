#!/bin/bash
# SubagentStop (planner): take the planner's final ```json block, validate it, and save it VERBATIM as <task dir>/plan.json.
# Invalid plan -> exit 2 so the planner fixes it (one retry; on the second stop it is let go and the failure is logged).
. "$(dirname "$0")/lib.sh"
d=$(task_dir)
json=$(jq -r '.last_assistant_message // empty' <<<"$input" | sed -n '/^[[:space:]]*```json/,/^[[:space:]]*```[[:space:]]*$/p' | sed '1d;$d')
# debug aid: when nothing was extracted, keep the raw payload shape so the failure can be diagnosed
[ -z "$json" ] && { jq -c '{keys:keys, lam_len:((.last_assistant_message//"")|length), lam_head:((.last_assistant_message//"")|.[0:400])}' <<<"$input" > "${d}save-plan-debug.json" 2>&1; }
errs=$(printf '%s' "$json" | "$(dirname "$0")/validate-plan.sh" - 2>&1); rc=$?
if [ $rc -eq 0 ]; then
  printf '%s' "$json" | jq . > "${d}plan.json"
  note "planner: plan.json saved ($(jq '.steps|length' "${d}plan.json") steps)"
  exit 0
fi
note "planner: plan REJECTED: $(echo "$errs" | tr '\n' ';')"
[ "$(jq -r '.stop_hook_active // false' <<<"$input")" = true ] && exit 0
printf 'plan.json was NOT saved. Output ONLY a corrected JSON object in a ```json block. Problems:\n%s\n' "$errs" >&2
exit 2
