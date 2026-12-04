#!/bin/bash
# SubagentStop (all agents): append one mechanical line per stage to progress.md: agent, tokens, tool uses, seconds, verdict.
# tokens = fresh input + cache-creation + output, deduped by message id; tools = distinct tool_use ids.
# (The transcript splits one model message across several lines, so each count needs its own dedupe key.)
. "$(dirname "$0")/lib.sh"
a=$(jq -r '.agent_type // "agent"' <<<"$input"); t=$(jq -r '.agent_transcript_path // empty' <<<"$input")
stats="? tok, ? tools, ?s"
if [ -f "$t" ]; then
  stats=$(jq -rs '
    ([.[]|select(.type=="assistant" and .message.id!=null)]|unique_by(.message.id)) as $a
    | ([$a[].message.usage|(.input_tokens//0)+(.cache_creation_input_tokens//0)+(.output_tokens//0)]|add//0) as $tok
    | ([.[]|select(.type=="assistant")|.message.content[]?|select(.type=="tool_use")|.id]|unique|length) as $tools
    | ([.[]|select(.timestamp!=null)|.timestamp|sub("\\.[0-9]+";"")|fromdateiso8601]) as $ts
    | "\(($tok/1000*10|round)/10)k tok, \($tools) tools, \((($ts|max)-($ts|min))//0)s"' "$t" 2>/dev/null || echo "? tok, ? tools, ?s")
fi
v=$(jq -r '.last_assistant_message // empty' <<<"$input" | grep -m1 -iE '^verdict:' | sed 's/^[Vv]erdict: *//')
note "$a | $stats${v:+ | verdict: $v}"
