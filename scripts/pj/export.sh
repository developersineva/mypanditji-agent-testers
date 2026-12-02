#!/usr/bin/env bash
# Run on YOUR machine after `bash scripts/collect.sh <run id>`: lays each MyPanditji tester's result out like the founder's kit
# keeps it, so a folder can be copied straight into D:\pj-loop\tools\ai-testers\loops\<id>\loop-0N\run\
# Usage: bash scripts/pj/export.sh [runs/<run id>] [out dir]      (defaults: the newest folder of runs/, <that folder>/export)
# Result: <out>/<id>/run/{visit1.md (visit2.md... for a returning tester: every visit<N>.md is copied), task.txt, payments.jsonl, actions.log, agent-output.json, shots/NN.png}   (id = karan_f, nandini_f...)
set -euo pipefail
RUN=${1:-$(ls -dt runs/*/ | head -1)}; RUN=${RUN%/}; OUT=${2:-$RUN/export}
n=0
for d in "$RUN"/pj_*/; do
  name=$(basename "$d"); src="$d/results/$name"
  [ -d "$src" ] || { echo "$name: no results folder (the job failed before the agent started?)"; continue; }
  id=$(python3 -c 'import json,sys; print(next(p["source_id"] for p in json.load(open("personas.json", encoding="utf-8")) if p["id"] == sys.argv[1]))' "$name")
  dst="$OUT/$id/run"; mkdir -p "$dst/shots"
  for f in "$src"/visit[0-9]*.md "$src/task.txt" "$src/payments.jsonl"; do [ -f "$f" ] && cp "$f" "$dst/$(basename "$f")"; done
  [ -f "$src/actions.tsv" ] && cp "$src/actions.tsv" "$dst/actions.log"
  [ -f "$d/results/agent-output.json" ] && cp "$d/results/agent-output.json" "$dst/agent-output.json"
  for p in "$src"/[0-9][0-9]*.png; do [ -f "$p" ] && cp "$p" "$dst/shots/"; done
  shots=$(ls "$dst/shots" | wc -l | tr -d ' ')
  notes=$(cd "$dst" && ls visit[0-9]*.md 2>/dev/null | head -1) || true
  if [ -n "$notes" ]; then echo "$id: $notes + $shots pictures -> $dst"; else echo "$id: NO visit<N>.md ($shots pictures): see agent-output.json"; fi
  n=$((n + 1))
done
[ "$n" -gt 0 ] || { echo "no pj_* results under $RUN: run collect.sh first"; exit 1; }
