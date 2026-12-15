#!/usr/bin/env bash
# Stop the host-run Text Embeddings Inference process started by tei-up.sh.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

pidfile=".run/tei.pid"
if [[ ! -f "$pidfile" ]]; then
	exit 0
fi

pid="$(cat "$pidfile")"
if kill -0 "$pid" 2>/dev/null; then
	kill "$pid" 2>/dev/null || true
	for _ in $(seq 1 20); do
		if ! kill -0 "$pid" 2>/dev/null; then
			break
		fi
		sleep 0.25
	done
	if kill -0 "$pid" 2>/dev/null; then
		kill -9 "$pid" 2>/dev/null || true
	fi
	echo "tei stopped (pid ${pid})"
fi
rm -f "$pidfile"
