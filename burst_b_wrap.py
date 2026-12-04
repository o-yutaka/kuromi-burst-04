#!/usr/bin/env python3
"""BURST-B wrapper: after shard-runner.py has screened a chunk
(and full-completed its passers) into --out, emit compact result
TSVs into --results:
  screen.tsv  copied from out/screen-parts/part-<ch>.tsv
              (idx w conv primer polished constructive detA
               infeasible pass_pol pass_union)
  full.tsv    idx polished constructive decp detA ncomp
              (parsed from out/full-out/p<idx>.out)
  meta.json   chunk, counts, timestamps
"""
import argparse
import importlib.util
import json
import os
import time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkg", required=True, help="pkgb dir")
    ap.add_argument("--out", required=True, help="shard-runner out")
    ap.add_argument("--results", required=True)
    ap.add_argument("--chunk", type=int, required=True)
    ap.add_argument("--start", type=float, default=0.0)
    a = ap.parse_args()
    spec = importlib.util.spec_from_file_location(
        "s76", os.path.join(a.pkg, "sweep76.py"))
    s76 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(s76)
    os.makedirs(a.results, exist_ok=True)
    part = os.path.join(a.out, "screen-parts",
                        f"part-{a.chunk:04d}.tsv")
    nrows = npass = 0
    with open(part) as f, open(os.path.join(
            a.results, "screen.tsv"), "w") as g:
        for ln in f:
            g.write(ln)
            nrows += 1
            fld = ln.rstrip("\n").split("\t")
            if len(fld) == 10 and (fld[8] == "1" or fld[9] == "1"):
                npass += 1
    nfull = 0
    fdir = os.path.join(a.out, "full-out")
    with open(os.path.join(a.results, "full.tsv"), "w") as g:
        if os.path.isdir(fdir):
            for fn in sorted(os.listdir(fdir)):
                if not fn.endswith(".out"):
                    continue
                idx = int(fn[1:-4])
                rec = s76.parse_result_text(
                    open(os.path.join(fdir, fn)).read())
                if rec.get("infeasible"):
                    row = (idx, "infeasible", "", "", "", "")
                elif rec.get("error") or rec.get(
                        "polished") is None:
                    row = (idx, "error", "", "", "", "")
                else:
                    row = (idx, f"{rec['polished']:.4f}",
                           f"{rec['constructive']:.4f}"
                           if rec.get("constructive") is not None
                           else "",
                           rec.get("decp") or "",
                           rec.get("detA") or "",
                           rec.get("ncomp") or "")
                g.write("\t".join(str(x) for x in row) + "\n")
                nfull += 1
    meta = {"payload": "B", "chunk": a.chunk, "screen_rows": nrows,
            "passers": npass, "full_rows": nfull,
            "start": a.start, "end": time.time(),
            "host": os.uname().nodename}
    with open(os.path.join(a.results, "meta.json"), "w") as f:
        json.dump(meta, f, indent=1)
    print("BURST-B WRAP DONE", meta, flush=True)


if __name__ == "__main__":
    main()
