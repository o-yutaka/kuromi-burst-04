#!/usr/bin/env python3
"""BURST-A runner: SOLVERX-TB order-B sweep, Alternative A
(round77-solverxtb.md §2.5). Screens a contiguous global-index
range of the R77PACK1 sweep pack at cheap beams (BEAM1=200,
BEAM2=100 — round66 CHEAP_PARAMS via build_cheap substitution,
i.e. only BEAM1/BEAM2 differ from the gate job text), pass =
polished >= TPRIME (-5.30), then full-beam completions
(BEAM1=8000, BEAM2=4000) for every passer.

Job text is byte-identical to round77 write_k4_job output
(round66 write_job66 with GATE_PARAMS; cheap copies substitute
BEAM1/BEAM2 only). Result parsing replicates round66
parse_result_text verbatim.

Modes:
  both   screen [lo,hi), then fulls for passers (default)
  screen screen only
  full   fulls only; passers read from --screen-tsv (committed
         by an earlier screen run); gidx already present in an
         existing full.tsv in --out are skipped (re-dispatch
         safe)

Outputs in --out:
  screen.tsv   gidx cellid primer status polished constructive
               detA ncomp   (status: scored|infeasible|error)
  full.tsv     gidx cellid primer status polished constructive
               decp detA ncomp
  meta.json    slice/mode/host/start/end/counts
"""
import argparse
import gzip
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

TPRIME = -5.30
CRIBPOS = ("21,22,23,24,25,26,27,28,29,30,31,32,33,"
           "63,64,65,66,67,68,69,70,71,72,73")
RESULT_RE = re.compile(r"RESULT\s+(.*)")
KV_RE = re.compile(r"(\w+)=([^\s]+)")


def parse_result_text(txt):
    line = None
    for ln in txt.splitlines():
        if ln.startswith("RESULT"):
            line = ln
    if line is None:
        return {"error": txt[-400:]}
    if "INFEASE" in line or "INFEASIBLE" in line:
        kv = dict(KV_RE.findall(line))
        return {"primer": kv.get("primer"), "infeasible": True}
    kv = dict(KV_RE.findall(line))

    def fl(k):
        return float(kv[k]) if k in kv else None
    return {"primer": kv.get("primer"), "ncomp": kv.get("ncomp"),
            "detA": kv.get("detA"), "constructive": fl("constructive"),
            "polished": fl("polished"), "dec": kv.get("dec"),
            "decp": kv.get("decp"), "PA": kv.get("PA"),
            "CA": kv.get("CA"), "PAp": kv.get("PAp"),
            "CAp": kv.get("CAp"), "acc": fl("acc"),
            "accp": fl("accp"), "solver_time": fl("time")}


def job_text(ctj, primer, beam1, beam2):
    lines = [f"CT={ctj}",
             f"CRIBPOS={CRIBPOS}",
             "CRIBPT=EASTNORTHEASTBERLINCLOCK",
             "VARIANT=V1",
             "BASE=10",
             f"PRIMER={primer:05d}",
             f"BEAM1={beam1}",
             f"BEAM2={beam2}",
             "MU=-6.0",
             "MU3=-3.9",
             "TRIW=0.7",
             "POLISH=1"]
    return "\n".join(lines) + "\n"


def iter_pack_jobs(packpath, lo, hi):
    """Yield (gidx, cellid, ctj, primer) for gidx in [lo, hi),
    streaming the R77PACK1 pack in canonical order."""
    op = gzip.open if packpath.endswith(".gz") else open
    g = 0
    with op(packpath, "rt") as f:
        header = f.readline()
        assert header.startswith("R77PACK1"), header
        f.readline()  # counts comment
        while True:
            cline = f.readline()
            if not cline:
                break
            if not cline.startswith("C "):
                continue
            parts = cline.split()
            cellid, ctj, n = parts[1], parts[2], int(parts[3])
            pline = f.readline()
            assert pline.startswith("P "), pline[:40]
            if g + n <= lo or g >= hi:
                g += n
                continue
            deltas = pline[2:].strip().split(",")
            primer = 0
            for i, d in enumerate(deltas):
                primer += int(d)
                idx = g + i
                if lo <= idx < hi:
                    yield idx, cellid, ctj, primer
            g += n
            if g >= hi:
                return


class Runner:
    def __init__(self, binary, lm, outdir, workers):
        self.bin = binary
        self.lm = lm
        self.outdir = outdir
        self.workers = workers
        os.makedirs(outdir, exist_ok=True)
        self.tmpdir = os.path.join(outdir, "tmpjobs")
        os.makedirs(self.tmpdir, exist_ok=True)

    def run_one(self, job):
        gidx, cellid, ctj, primer, beam1, beam2 = job
        jp = os.path.join(self.tmpdir, f"j{gidx}.job")
        with open(jp, "w") as f:
            f.write(job_text(ctj, primer, beam1, beam2))
        try:
            cp = subprocess.run([self.bin, jp, self.lm],
                                capture_output=True, text=True,
                                timeout=1800)
            rec = parse_result_text(cp.stdout)
        except Exception as e:
            rec = {"error": f"RUNNER-ERROR {e}"}
        finally:
            try:
                os.remove(jp)
            except OSError:
                pass
        return gidx, cellid, primer, rec

    def run_batch(self, jobs, tsvpath, full):
        done = set()
        if os.path.exists(tsvpath):
            for ln in open(tsvpath):
                p = ln.split("\t")
                if p and p[0].isdigit():
                    done.add(int(p[0]))
        todo = [j for j in jobs if j[0] not in done]
        print(f"batch: {len(todo)} to run ({len(done)} already "
              f"present)", flush=True)
        mode = "a" if done else "w"
        with open(tsvpath, mode) as out:
            with ThreadPoolExecutor(max_workers=self.workers) as ex:
                for gidx, cellid, primer, rec in ex.map(
                        self.run_one, todo):
                    if rec.get("infeasible"):
                        row = (gidx, cellid, primer, "infeasible",
                               "", "", "", "") if not full else \
                              (gidx, cellid, primer, "infeasible",
                               "", "", "", "", "")
                    elif rec.get("error") or rec.get(
                            "polished") is None:
                        row = (gidx, cellid, primer, "error",
                               "", "", "", "") if not full else \
                              (gidx, cellid, primer, "error",
                               "", "", "", "", "")
                    elif full:
                        row = (gidx, cellid, primer, "scored",
                               f"{rec['polished']:.4f}",
                               f"{rec['constructive']:.4f}"
                               if rec.get("constructive") is not None
                               else "",
                               rec.get("decp") or "",
                               rec.get("detA") or "",
                               rec.get("ncomp") or "")
                    else:
                        row = (gidx, cellid, primer, "scored",
                               f"{rec['polished']:.4f}",
                               f"{rec['constructive']:.4f}"
                               if rec.get("constructive") is not None
                               else "",
                               rec.get("detA") or "",
                               rec.get("ncomp") or "")
                    out.write("\t".join(str(x) for x in row) + "\n")
                    out.flush()
        return len(todo)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pack", required=True)
    ap.add_argument("--lo", type=int, required=True)
    ap.add_argument("--hi", type=int, required=True)
    ap.add_argument("--mode", default="both",
                    choices=["both", "screen", "full"])
    ap.add_argument("--screen-tsv", default=None,
                    help="for --mode full: passer source TSV")
    ap.add_argument("--out", required=True)
    ap.add_argument("--bin", default="./solverxt")
    ap.add_argument("--lm", default="./lm.bin")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()

    meta = {"lo": a.lo, "hi": a.hi, "mode": a.mode,
            "host": os.uname().nodename if hasattr(os, "uname")
            else "?", "start": time.time(), "tprime": TPRIME}
    r = Runner(a.bin, a.lm, a.out, a.workers)
    spath = os.path.join(a.out, "screen.tsv")
    fpath = os.path.join(a.out, "full.tsv")

    if a.mode in ("both", "screen"):
        jobs = [(g, c, ct, p, 200, 100) for (g, c, ct, p)
                in iter_pack_jobs(a.pack, a.lo, a.hi)]
        meta["screen_jobs"] = len(jobs)
        print(f"screen slice [{a.lo},{a.hi}): {len(jobs)} jobs",
              flush=True)
        r.run_batch(jobs, spath, full=False)

    if a.mode in ("both", "full"):
        src = spath if a.mode == "both" else a.screen_tsv
        passers = []
        cellmap = {}
        for (g, c, ct, p) in iter_pack_jobs(a.pack, a.lo, a.hi):
            cellmap[g] = (c, ct, p)
        for ln in open(src):
            f = ln.rstrip("\n").split("\t")
            if len(f) >= 6 and f[3] == "scored" and f[4] \
                    and float(f[4]) >= TPRIME:
                g = int(f[0])
                if g in cellmap:
                    c, ct, p = cellmap[g]
                    passers.append((g, c, ct, p, 8000, 4000))
        meta["full_jobs"] = len(passers)
        print(f"full phase: {len(passers)} passers", flush=True)
        r.run_batch(passers, fpath, full=True)

    meta["end"] = time.time()
    with open(os.path.join(a.out, "meta.json"), "w") as f:
        json.dump(meta, f, indent=1)
    print("BURST-A DONE", meta, flush=True)


if __name__ == "__main__":
    main()
