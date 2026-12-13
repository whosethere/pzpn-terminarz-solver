"""Pokaz reguły X1 (wyjazdy w środku tygodnia) na przykładowej lidze 18 drużyn.

    python tools/travel_demo.py --time-limit 600 --workers 32

Układa terminarz trzy razy z tych samych danych i porównuje wyniki:

  A. bez reguły X1 (tylko jak najmniej przerw),
  B. z regułą X1: jak najmniej przerw, potem jak najmniej kilometrów w kolejkach w środku tygodnia,
  C. jak B, ale dodatkowo z twardym limitem długości wyjazdu w takiej kolejce (--max-km).

Każdy wariant startuje od terminarza poprzedniego (opcja --start programu), więc B nie może
mieć więcej przerw niż A: różnica w kilometrach to wyłącznie skutek reguły X1.

Każdy terminarz sprawdza niezależny sprawdzacz (moduł check). Wyniki trafiają do results/travel/.
To narzędzie do obliczeń bez limitu jury: dajemy tyle czasu i wątków, ile ma maszyna.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from terminarz import travel  # noqa: E402
from terminarz.check import check_schedule  # noqa: E402
from terminarz.instance import parse_instance  # noqa: E402


def solve(name: str, data: dict, rules: str, args, out_dir: Path, start: Path | None) -> dict:
    inp, out = out_dir / f"{name}.input.json", out_dir / f"{name}.result.json"
    inp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    cmd = [sys.executable, "-m", "terminarz.cli", "--input", str(inp), "--output", str(out),
           "--time-limit", str(args.time_limit), "--workers", str(args.workers)]
    if rules:
        cmd += ["--rules", rules]
    if start is not None and start.exists():
        cmd += ["--start", str(start)]  # zaczynamy od terminarza poprzedniego wariantu
    t0 = time.monotonic()
    proc = subprocess.run(cmd, cwd=ROOT / "src", capture_output=True, text=True)
    (out_dir / f"{name}.log").write_text(proc.stderr, encoding="utf-8")
    result = json.loads(out.read_text(encoding="utf-8"))
    result["_seconds"] = time.monotonic() - t0
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=str(ROOT / "examples" / "liga18_podroze.json"))
    ap.add_argument("--time-limit", type=float, default=600.0, help="sekundy na każdy z trzech terminarzy")
    ap.add_argument("--workers", type=int, default=32)
    ap.add_argument("--max-km", type=int, default=330, help="twardy limit wyjazdu w wariancie C")
    args = ap.parse_args()
    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    out_dir = ROOT / "results" / "travel"
    out_dir.mkdir(parents=True, exist_ok=True)
    limited = dict(data, travel=dict(data["travel"], max_midweek_km=args.max_km))
    runs = [("A_bez_X1", data, ""), ("B_z_X1", data, "X1"), (f"C_limit_{args.max_km}km", limited, "X1")]

    inst = parse_instance(data)
    info = travel.parse(inst)
    print(f"{inst.n} drużyn, {inst.num_rounds} kolejek, kolejki w środku tygodnia: {list(info.midweek)}; "
          f"{args.time_limit:g} s i {args.workers} wątków na wariant\n")
    print(f"{'wariant':<16} {'status':<18} {'przerwy':>7} {'km w środku tyg.':>17} {'najdłuższy wyjazd':>18} "
          f"{'> ' + str(args.max_km) + ' km':>9}  sprawdzenie")
    previous: Path | None = None
    for name, variant, rules in runs:
        result = solve(name, variant, rules, args, out_dir, previous)
        if result["status"] == "FEASIBLE":
            previous = out_dir / f"{name}.result.json"
        if result["status"] != "FEASIBLE":
            print(f"{name:<16} {result['status']:<18} {result.get('reason') or result.get('conflict') or ''}")
            continue
        matches = [(m["round"], m["home"], m["away"]) for m in result["matches"]]
        violations = check_schedule(parse_instance(variant), matches)
        trips = travel.midweek_trips(info, matches)
        far = sum(1 for t in trips if t[3] > args.max_km)
        print(f"{name:<16} {result['status']:<18} {result['penalties']['breaks']:>7} {sum(t[3] for t in trips):>17} "
              f"{trips[0][3]:>15} km {far:>9}  {'poprawny' if not violations else violations[0]}")
        r, h, a, km = trips[0]
        print(f"{'':<16} najdłuższy: kolejka {r}, {a} jedzie do {h} ({km} km)")
    print(f"\nterminarze i logi: {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
