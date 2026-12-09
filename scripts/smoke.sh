#!/usr/bin/env bash
# smoke.sh BASE_URL EMAIL
# Reads the password from SMOKE_PASSWORD (never from an argument).
# Exits non-zero on the first failure, naming the failed check.
# Never echoes the password or the token.
set -euo pipefail

BASE_URL="${1:?Usage: smoke.sh BASE_URL EMAIL}"
EMAIL="${2:?Usage: smoke.sh BASE_URL EMAIL}"

# 1. Health check
health_resp=$(curl -sf "${BASE_URL}/health") || {
    echo "FAIL: health check failed (${BASE_URL}/health)" >&2
    exit 1
}
status=$(printf '%s' "${health_resp}" | python3 -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null || true)
if [[ "${status}" != "ok" ]]; then
    echo "FAIL: health check: unexpected status" >&2
    exit 1
fi

# 2. Login
login_resp=$(python3 -c "
import json, os, sys
sys.stdout.write(json.dumps({'email': sys.argv[1], 'password': os.environ['SMOKE_PASSWORD']}))
" "${EMAIL}" | curl -sf -X POST "${BASE_URL}/auth/login" \
    -H "Content-Type: application/json" \
    -d @-) || {
    echo "FAIL: login check failed" >&2
    exit 1
}
token=$(printf '%s' "${login_resp}" | python3 -c "import sys,json; print(json.load(sys.stdin).get('access_token',''))" 2>/dev/null || true)
if [[ -z "${token}" ]]; then
    echo "FAIL: login: no access_token in response" >&2
    exit 1
fi

# 3. Authenticated read
curl -sf "${BASE_URL}/api/positions" \
    -H "Authorization: Bearer ${token}" > /dev/null || {
    echo "FAIL: GET /api/positions failed" >&2
    exit 1
}

echo "OK: all smoke checks passed"
