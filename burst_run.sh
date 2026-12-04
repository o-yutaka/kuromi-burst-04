#!/bin/bash
# BURST run script — executed inside a GitHub Actions job after the
# kuromi-burst-data package has been unpacked into $PKG and this
# repo checked out into $GITHUB_WORKSPACE.
# Env in:  PAYLOAD (A|B|PROBE), SLICE, LO, HI, CHUNK, MODE,
#          PKG (package dir), GITHUB_WORKSPACE (results target),
#          CODE (dir holding burst_a.py / burst_b_wrap.py;
#          defaults to GITHUB_WORKSPACE — the repo-carried copies
#          are authoritative, the zip's copies may be stale)
# Results are written to $GITHUB_WORKSPACE/results/ ; the workflow
# commits them to a res/ branch afterwards.
set -x
CODE="${CODE:-$GITHUB_WORKSPACE}"
RES="$GITHUB_WORKSPACE/results"
mkdir -p "$RES"
START=$(date +%s)
echo "{\"start\": $START, \"slice\": \"$SLICE\", \"payload\": \"$PAYLOAD\"}" > "$RES/meta-start.json"

if [ "$PAYLOAD" = "PROBE" ]; then
  sleep "${PROBE_SLEEP:-150}"
  END=$(date +%s)
  echo "{\"start\": $START, \"end\": $END, \"slice\": \"$SLICE\", \"payload\": \"PROBE\", \"host\": \"$(hostname)\"}" > "$RES/meta.json"
  exit 0
fi

cd "$PKG"
gcc -O3 -march=native -o solverxt solverxt.c -lm || exit 1

if [ "$PAYLOAD" = "A" ]; then
  PACK="r77pack.txt.gz"
  [ -f "$PACK" ] || PACK="r77pack.txt"
  if [ "$MODE" = "full" ]; then
    # re-dispatch: recover this slice's committed screen.tsv
    ok=""
    for b in "res/a-$SLICE-screen" "res/a-$SLICE"; do
      if git -C "$GITHUB_WORKSPACE" fetch origin "+refs/heads/$b:refs/remotes/origin/$b"; then
        if git -C "$GITHUB_WORKSPACE" show "origin/$b:results/screen.tsv" > "$RES/screen.tsv"; then
          # keep any partial full.tsv so burst_a.py skips those gidx
          git -C "$GITHUB_WORKSPACE" show "origin/$b:results/full.tsv" > "$RES/full.tsv" 2>/dev/null || rm -f "$RES/full.tsv"
          ok=1; break
        fi
      fi
    done
    [ -n "$ok" ] || exit 1
    python3 "$CODE/burst_a.py" --pack "$PACK" --lo "$LO" --hi "$HI" \
      --mode full --screen-tsv "$RES/screen.tsv" --out "$RES" \
      --bin ./solverxt --lm ./lm.bin --workers 4
  else
    python3 "$CODE/burst_a.py" --pack "$PACK" --lo "$LO" --hi "$HI" \
      --mode "${MODE:-both}" --out "$RES" \
      --bin ./solverxt --lm ./lm.bin --workers 4
  fi
elif [ "$PAYLOAD" = "B" ]; then
  python3 shard-runner.py --chunks "$CHUNK" --out out --workers 4 \
    --full --sync-every 2000
  python3 "$CODE/burst_b_wrap.py" --pkg . --out out --results "$RES" \
    --chunk "$CHUNK" --start "$START"
fi
echo "run finished rc=$?"
