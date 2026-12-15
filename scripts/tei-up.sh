#!/usr/bin/env bash
# Start Text Embeddings Inference locally with Metal acceleration.
#
# Used for local Apple Silicon development; production runs TEI as a separate
# service. Logs and PID live under .run/.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

mkdir -p .run

if [[ -f .env ]]; then
	set -a
	# shellcheck disable=SC1091
	. ./.env
	set +a
fi

: "${ROSALIND_TEI_HOST:=127.0.0.1}"
: "${ROSALIND_TEI_PORT:=8005}"
: "${ROSALIND_TEI_MODEL:=BAAI/bge-m3}"
: "${ROSALIND_TEI_MAX_BATCH_TOKENS:=8192}"
: "${ROSALIND_TEI_MAX_CLIENT_BATCH_SIZE:=8}"
: "${ROSALIND_TEI_TOKENIZATION_WORKERS:=2}"
: "${ROSALIND_TEI_CACHE_DIR:=$HOME/.rosalind/tei}"
: "${ROSALIND_TEI_WAIT_SECONDS:=180}"

pidfile=".run/tei.pid"
logfile=".run/tei.log"
base_url="http://${ROSALIND_TEI_HOST}:${ROSALIND_TEI_PORT}"

if [[ ! -f "$pidfile" ]] || ! kill -0 "$(cat "$pidfile")" 2>/dev/null; then
	if ! command -v text-embeddings-router >/dev/null 2>&1; then
		echo "text-embeddings-router not found; run 'just tei-install' first" >&2
		exit 1
	fi
	mkdir -p "$ROSALIND_TEI_CACHE_DIR"
	nohup text-embeddings-router \
		--model-id "$ROSALIND_TEI_MODEL" \
		--hostname "$ROSALIND_TEI_HOST" \
		--port "$ROSALIND_TEI_PORT" \
		--huggingface-hub-cache "$ROSALIND_TEI_CACHE_DIR" \
		--max-batch-tokens "$ROSALIND_TEI_MAX_BATCH_TOKENS" \
		--max-client-batch-size "$ROSALIND_TEI_MAX_CLIENT_BATCH_SIZE" \
		--tokenization-workers "$ROSALIND_TEI_TOKENIZATION_WORKERS" \
		>"$logfile" 2>&1 &
	echo $! >"$pidfile"
	echo "tei started (pid $!) -> ${logfile}"
else
	echo "tei already running (pid $(cat "$pidfile"))"
fi

for _ in $(seq 1 "$ROSALIND_TEI_WAIT_SECONDS"); do
	if curl -fsS "${base_url}/health" >/dev/null 2>&1; then
		echo "tei healthy at ${base_url}"
		exit 0
	fi
	if [[ -f "$pidfile" ]] && ! kill -0 "$(cat "$pidfile")" 2>/dev/null; then
		echo "tei exited during startup; see ${logfile}" >&2
		tail -n 40 "$logfile" >&2 || true
		rm -f "$pidfile"
		exit 1
	fi
	sleep 1
done

echo "tei did not become healthy within ${ROSALIND_TEI_WAIT_SECONDS}s; see ${logfile}" >&2
exit 1
