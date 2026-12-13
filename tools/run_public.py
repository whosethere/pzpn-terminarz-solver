"""Uruchamia solver na testach jawnych z pakietu jury i sprawdza wyniki walidatorem jury.

    uv run python tools/run_public.py                 # wszystkie testy
    uv run python tools/run_public.py base K19 K20    # tylko wybrane katalogi albo testy
    uv run python tools/run_public.py --pin           # dodatkowo: wzorce jury w naszym modelu

Solver jest wywoływany tak jak u jury (osobny proces, --input / --output). Wyniki
zostają w results/public/<test>.result.json.

Dodatkowe sprawdzenia modelu:
- test bez rozwiązania: nasz `conflict` musi być jednym z minimalnych konfliktów jury
  (jeśli jest inny, model jest gdzieś zbyt ostry albo zbyt łagodny);
- --pin: każdy terminarz wzorcowy jury musi być dopuszczalny w naszym modelu warunków
  twardych (jeśli nie jest, model jest zbyt ostry i grozi fałszywą sprzecznością).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "pakiet"
sys.path.insert(0, str(PACKAGE))
sys.path.insert(0, str(ROOT / "src"))

from validator.core import validate  # noqa: E402  (walidator jury z pakietu)


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def pin_check(inp: dict, exp: dict) -> str:
    from ortools.sat.python import cp_model

    from terminarz.instance import parse_instance
    from terminarz.model import ScheduleModel

    inst = parse_instance(inp)
    sm = ScheduleModel(inst)
    sm.pin([(m["round"], m["home"], m["away"]) for m in exp["reference_solution"]])
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = 20
    st = s.solve(sm.m)
    return "ok" if st in (cp_model.OPTIMAL, cp_model.FEASIBLE) else f"REJECTED ({s.status_name(st)})"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("only", nargs="*", help="katalogi (np. base, K19) albo nazwy testów")
    ap.add_argument("--time-limit", type=float, default=None)
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--pin", action="store_true", help="sprawdź wzorce jury w naszym modelu")
    args = ap.parse_args()

    out_dir = ROOT / "results" / "public"
    out_dir.mkdir(parents=True, exist_ok=True)
    index = load(PACKAGE / "tests" / "index.json")
    if args.only:
        index = [t for t in index if t["test"] in args.only or t["condition"] in args.only]

    bad = 0
    print(f"{'test':<9} {'verdict':<10} {'status':<18} {'time':>6}  {'breaks':<12} conditions / notes")
    for t in index:
        inp_path, exp_path = PACKAGE / "tests" / t["input"], PACKAGE / "tests" / t["expected"]
        res_path = out_dir / f"{t['test']}.result.json"
        res_path.unlink(missing_ok=True)
        cmd = [sys.executable, "-m", "terminarz.cli", "--input", str(inp_path), "--output", str(res_path)]
        if args.time_limit is not None:
            cmd += ["--time-limit", str(args.time_limit)]
        if args.workers is not None:
            cmd += ["--workers", str(args.workers)]
        t0 = time.monotonic()
        proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT / "src")
        elapsed = time.monotonic() - t0

        inp, exp = load(inp_path), load(exp_path)
        if res_path.exists():
            rep = validate(inp, load(res_path), exp)
            res = load(res_path)
        else:
            rep = validate(inp, None, exp, result_error="no result file")
            res = {}
        notes = []
        ok = rep["verdict"] == "PASS"
        conds = {c: v["score"] for c, v in rep["conditions"].items()}
        if exp["status"] == "INFEASIBLE_PROVEN" and exp.get("minimal_conflicts_complete"):
            mine = sorted(res.get("conflict") or [])
            if mine not in [sorted(c) for c in exp["minimal_conflicts"]]:
                ok = False
                notes.append(f"CONFLICT {mine} is not one of the jury's minimal conflicts")
        if args.pin and exp["status"] == "FEASIBLE":
            pinned = pin_check(inp, exp)
            if pinned != "ok":
                ok = False
            notes.append(f"pin: {pinned}")
        if rep["errors"]:
            notes.append("; ".join(rep["errors"][:3]))
        if proc.returncode != 0:
            notes.append(f"exit code {proc.returncode}: {proc.stderr.strip().splitlines()[-1:]}")
        breaks = ""
        if rep.get("changed_matches") is not None:
            breaks = f"zm. {rep['changed_matches']} (cel {(exp.get('changes') or {}).get('target')})"
        elif rep["breaks"] is not None:
            breaks = f"{rep['breaks']} (cel {t['breaks_target']})"
        bad += not ok
        print(f"{t['test']:<9} {rep['verdict'] if ok else 'BAD:' + rep['verdict']:<10} "
              f"{rep['reported_status'] or '-':<18} {elapsed:>5.1f}s  {breaks:<16} {conds} {' | '.join(notes)}")
    print(f"\n{len(index) - bad} / {len(index)} ok")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
