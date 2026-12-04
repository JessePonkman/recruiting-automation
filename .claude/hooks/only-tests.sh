#!/bin/bash
# PreToolUse (Edit|Write): allow only test files. Exit 2 blocks the call.
f=$(jq -r '.tool_input.file_path // empty')
if [[ "$f" =~ (^|/)(tests?|__tests__|spec)/ || "$f" =~ (test_[^/]*|_test\.[^/]*|\.test\.[^/]*|\.spec\.[^/]*)$ ]]; then exit 0; fi
echo "Blocked: this agent may only edit test files (got $f). Report needed production changes to the implementer instead." >&2
exit 2
