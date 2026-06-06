#!/usr/bin/env bash
# Stress-test the live pydantic migration pipeline N times and record per-run
# outcomes (status, states reached, proven?, verification, tool calls).
# Usage: scripts/stress_live.sh [N]  (default 10)
set -u
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a

N="${1:-10}"
PY=.venv/bin/python
OUT_ROOT=artifacts/runs/stress
SUMMARY="$OUT_ROOT/summary.tsv"
mkdir -p "$OUT_ROOT"
printf "run\tstatus\tproven\tverif_passed\ttool_calls\tn_states\tlast_state\tseconds\n" > "$SUMMARY"

for i in $(seq 1 "$N"); do
  rid=$(printf "run_%02d" "$i")
  rd="$OUT_ROOT/$rid"
  rm -rf "$rd"
  start=$(date +%s)
  "$PY" -m evidiff.cli run --target pydantic --live-groq --provider opencode \
      --allow-network --artifact-root "$rd" > "$OUT_ROOT/$rid.log" 2>&1
  end=$(date +%s)
  secs=$((end - start))

  # Extract metrics from artifacts (best-effort; tolerate partial runs).
  "$PY" - "$rd" "$rid" "$secs" "$SUMMARY" <<'PYEOF'
import json, os, sys
rd, rid, secs, summary = sys.argv[1:5]
status = "no_run"; proven = "n/a"; verif = "n/a"; calls = 0; nstates = 0; last = "-"
ev_path = os.path.join(rd, "events.jsonl")
if os.path.exists(ev_path):
    ev = [json.loads(l) for l in open(ev_path) if l.strip()]
    calls = sum(1 for e in ev if e.get("event_type") == "tool.call")
    states = [e["to_state"] for e in ev if e.get("event_type") == "state.transition"]
    nstates = len(set(states)); last = states[-1] if states else "-"
dz = os.path.join(rd, "migration_dossier.md")
if os.path.exists(dz):
    txt = open(dz).read()
    proven = "proven" if "Risk Category: `proven`" in txt else "unproven"
ri = os.path.join(rd, "review_inputs")
if os.path.isdir(ri):
    files = os.listdir(ri)
    if files:
        d = json.load(open(os.path.join(ri, files[0])))
        verif = str(d.get("verification_report", {}).get("passed"))
# status from the CLI json tail if present
log = os.path.join(os.path.dirname(rd), rid + ".log")
if os.path.exists(log):
    t = open(log).read()
    for key in ("completed", "budget_exceeded", "failed", "error"):
        if f'"status": "{key}"' in t or f'status: {key}' in t:
            status = key; break
    if status == "no_run" and ("Traceback" in t or "Error:" in t):
        status = "error"
with open(summary, "a") as f:
    f.write(f"{rid}\t{status}\t{proven}\t{verif}\t{calls}\t{nstates}\t{last}\t{secs}\n")
print(f"{rid}: status={status} proven={proven} verif={verif} calls={calls} states={nstates}/{last} {secs}s")
PYEOF
done

echo "=== STRESS SUMMARY ==="
cat "$SUMMARY"
