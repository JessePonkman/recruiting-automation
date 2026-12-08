#!/usr/bin/env bash
# Isolated QA stack for the checked-out branch: `scripts/qa.sh up|down|status`. Run from the repo root.
# Shares only the compose Postgres/MinIO; creates its own uniquely named DB + bucket, free ports and a throwaway user.
# Never uses the real Anthropic API or IMAP (keys are blanked), so LLM/email features fail visibly instead of calling out.
set -euo pipefail
cd "$(dirname "$0")/.."
D=.dev-team/qa
ENVF=$D/qa.env
PG="postgres://recruiting:recruiting@localhost:5432"   # compose defaults, see docker-compose.yml

free_port() { python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])'; }
rand() { LC_ALL=C tr -dc "$1" </dev/urandom | head -c "$2" || true; }   # tr gets SIGPIPE, which pipefail would turn into a failure
py() { "${QA_PY:-python3}" "$@"; }

down() {
  [ -f "$ENVF" ] || { echo "no QA stack here ($ENVF missing)"; return 0; }
  . "$ENVF"
  kill "$API_PID" "$WEB_PID" 2>/dev/null || true
  # npx's pid is not the node server's: also stop whatever still listens on our two ports
  for p in $(lsof -t -i "tcp:$API_PORT" -i "tcp:$WEB_PORT" 2>/dev/null || true); do kill "$p" 2>/dev/null || true; done
  psql "$PG/postgres" -qc "DROP DATABASE IF EXISTS \"$DB\" WITH (FORCE)" || true
  [ ! -x "$D/venv/bin/python" ] || QA_PY="$PWD/$D/venv/bin/python"
  S3_BUCKET="$BUCKET" py - <<'PY' || true
import os, boto3
s3 = boto3.resource("s3", endpoint_url="http://localhost:9000", aws_access_key_id="minioadmin",
                    aws_secret_access_key="minioadmin", region_name="us-east-1")
b = s3.Bucket(os.environ["S3_BUCKET"])
try:
    b.objects.delete()
    b.delete()
except Exception as e:
    print("bucket cleanup skipped:", e)
PY
  rm -rf "$D"
  echo "QA stack stopped; DB $DB and bucket $BUCKET dropped."
}

status() {
  [ -f "$ENVF" ] || { echo "no QA stack here"; return 0; }
  . "$ENVF"
  echo "QA stack for branch $BRANCH"
  echo "  app:   http://localhost:$WEB_PORT"
  echo "  api:   http://localhost:$API_PORT/docs"
  echo "  login: $EMAIL / $PASSWORD"
  echo "  db:    $DB   bucket: $BUCKET   logs: $D/*.log"
  echo "  stop:  scripts/qa.sh down"
}

up() {
  if [ -f "$ENVF" ]; then echo "QA stack already up (run: scripts/qa.sh down)"; status; exit 1; fi
  mkdir -p "$D"
  docker compose up -d --wait postgres minio
  if ! py -c 'import fastapi, uvicorn, boto3' 2>/dev/null; then   # own venv, so the user's Python stays untouched
    python3 -m venv "$D/venv"
    QA_PY="$PWD/$D/venv/bin/python"
    py -m pip -q install -e backend
  fi
  [ -d frontend/node_modules ] || (cd frontend && npm ci)
  local sfx
  sfx=$(rand 'a-z0-9' 8)
  DB=qa_$sfx BUCKET=qa-$sfx API_PORT=$(free_port) WEB_PORT=$(free_port)
  PASSWORD=$(rand 'A-Za-z0-9' 16)
  EMAIL=qa@example.test
  psql "$PG/postgres" -qc "CREATE DATABASE \"$DB\""
  export DATABASE_URL="$PG/$DB" S3_BUCKET=$BUCKET S3_CREATE_BUCKET=true JWT_SECRET
  JWT_SECRET=$(rand 'A-Za-z0-9' 32)
  export CORS_ORIGINS="[\"http://localhost:$WEB_PORT\"]" ANTHROPIC_API_KEY= IMAP_HOST= IMAP_USER= IMAP_PASSWORD=
  (cd backend && py -m alembic upgrade head >"../$D/migrate.log" 2>&1)
  (cd backend && printf '%s\n%s\n' "$PASSWORD" "$PASSWORD" | py -m app.cli create_user "$EMAIL" >/dev/null)
  local abs=$PWD/$D   # absolute: each subshell cds elsewhere
  (cd backend; nohup "${QA_PY:-python3}" -m uvicorn app.main:app --port "$API_PORT" >"$abs/api.log" 2>&1 </dev/null & echo $! >"$abs/api.pid")
  (cd frontend; VITE_API_URL="http://localhost:$API_PORT" nohup npx vite --port "$WEB_PORT" --strictPort >"$abs/web.log" 2>&1 </dev/null & echo $! >"$abs/web.pid")
  printf 'DB=%s\nBUCKET=%s\nAPI_PORT=%s\nWEB_PORT=%s\nAPI_PID=%s\nWEB_PID=%s\nEMAIL=%s\nPASSWORD=%s\nBRANCH=%s\n' \
    "$DB" "$BUCKET" "$API_PORT" "$WEB_PORT" "$(cat "$D/api.pid")" "$(cat "$D/web.pid")" "$EMAIL" "$PASSWORD" "$(git branch --show-current)" >"$ENVF"
  for _ in $(seq 60); do
    curl -sf "http://localhost:$API_PORT/docs" -o /dev/null && curl -sf "http://localhost:$WEB_PORT" -o /dev/null && break
    sleep 0.5
  done
  curl -sf "http://localhost:$API_PORT/docs" -o /dev/null && curl -sf "http://localhost:$WEB_PORT" -o /dev/null \
    || { echo "stack did not come up; see $D/*.log"; exit 1; }
  status
}

case "${1:-}" in up) up ;; down) down ;; status) status ;; *) echo "usage: scripts/qa.sh up|down|status"; exit 2 ;; esac
