"""Pomiar w warunkach jury: każdy test w osobnym kontenerze z limitami z karty zadania.

    docker build -t terminarz .
    python tools/bench_docker.py                      # testy jawne + testy zapisane z API
    python tools/bench_docker.py base L5 K3           # tylko wybrane warunki albo testy
    python tools/bench_docker.py --corpus public --parallel 4 --workers 4

Kontener: bez sieci, 2 rdzenie, 1 GB, 128 procesów, UID 10000, system plików tylko do
odczytu (zapis w /tmp do 64 MB i w katalogu wyniku). Po upływie limitu czasu jury
(10 s dla 8 drużyn, 20 s dla K3/K4/K23, 60 s dla reszty) kontener jest zabijany i liczy
się plik wyniku, który już istnieje - tak jak w ocenie końcowej.

Dla każdego testu raport podaje: werdykt walidatora jury, oceny warunków, czas do
pierwszego pliku wyniku, czas całkowity i szczyt pamięci. Na końcu szacunek punktów.

Testy z API (katalog runs/) nie mają plików odpowiedzi jury, więc cele (baseline, target)
i status odtwarzamy z zapisanych werdyktów API.
"""
from __future__ import annotations

import argparse
import copy
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "pakiet"
sys.path.insert(0, str(PACKAGE))

from validator.catalog import CATALOG  # noqa: E402
from validator.core import validate  # noqa: E402

STAGE_TWO = ("K3", "K4", "K23")


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def jury_limit(data: dict) -> float:
    if any(c in data.get("scored", []) for c in STAGE_TWO):
        return 20.0
    return 10.0 if len(data["teams"]) <= 8 else 60.0


# ---------------------------------------------------------------- zestawy testów
def public_corpus() -> list[dict]:
    out = []
    for t in load(PACKAGE / "tests" / "index.json"):
        out.append({"name": t["test"], "kind": t["condition"], "source": "public",
                    "input": load(PACKAGE / "tests" / t["input"]),
                    "expected": load(PACKAGE / "tests" / t["expected"]), "accepted_conflict": None})
    return out


def api_corpus(selection: str = "best") -> list[dict]:
    """Jeden przebieg z werdyktem PASS na test. latest nie wybiera najłatwiejszej permutacji wg wyniku."""
    best: dict[str, tuple[float, Path]] = {}
    for d in sorted((ROOT / "runs").glob("*_*")):
        if not (d / "verdict.json").exists() or not (d / "result.json").exists():
            continue
        v = load(d / "verdict.json")
        if v.get("verdict") != "PASS":
            continue
        name = d.name.split("_", 1)[1]
        total = sum((c.get("score") or 0) for c in (v.get("conditions") or {}).values())
        if selection == "latest" or name not in best or total >= best[name][0]:
            best[name] = (total, d)
    out = []
    for name, (_, d) in sorted(best.items()):
        v, res, inp = load(d / "verdict.json"), load(d / "result.json"), load(d / "input.json")
        exp: dict = {"status": res["status"]}
        for cond in (v.get("conditions") or {}).values():
            for line in cond.get("details") or []:
                m = re.match(r"(\d+) (breaks|changed matches); baseline (\d+), target (\d+)", line)
                if m:
                    key = "breaks" if m.group(2) == "breaks" else "changes"
                    exp[key] = {"baseline": int(m.group(3)), "target": int(m.group(4))}
        accepted = None
        if res["status"] == "INFEASIBLE_PROVEN" and res.get("conflict") is not None:
            accepted = sorted(res["conflict"])
            exp["minimal_conflicts"] = [accepted]  # zaakceptowany przez API; lista niepełna
        out.append({"name": name, "kind": name.rsplit("_", 1)[0], "source": "api",
                    "input": inp, "expected": exp, "accepted_conflict": accepted})
    return out


def shuffled_cases(test: dict, count: int, seed: int):
    """Zachowuje nazwy, identyfikatory i numery kolejek. Zmienia kolejność list wejściowych.

    Każda permutacja jest powtarzalna niezależnie od filtrów, kolejności i liczby procesów.
    Werdykt wzorcowy i zbiór konfliktów pozostają ważne.
    """
    yield test
    for i in range(1, count + 1):
        rng = random.Random(f"{seed}/{test['source']}/{test['name']}/{i}")
        data = copy.deepcopy(test["input"])
        for key in sorted(data):
            if isinstance(data[key], list) and key != "scored":
                rng.shuffle(data[key])
        yield dict(test, name=f"{test['name']}_s{i}", input=data)


# ---------------------------------------------------------------- jeden test
def run_container(data: dict, args, limit: float, tag: str = "case") -> dict:
    """Uruchamia program w kontenerze z ograniczeniami jury i zabija go po upływie limitu.

    Zwraca wynik z pliku (albo None), czas pojawienia się pierwszego pliku, czas całości i wyjście stderr.
    """
    work = Path(tempfile.mkdtemp(prefix=f"bench_{tag}_"))
    (work / "in").mkdir()
    (work / "out").mkdir()
    work.chmod(0o755)
    (work / "in").chmod(0o755)
    (work / "out").chmod(0o777)  # kontener działa jako UID 10000
    (work / "in" / "input.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (work / "in" / "input.json").chmod(0o644)
    name = f"bench_{uuid.uuid4().hex[:10]}"
    cmd = ["docker", "run", "--rm", "--name", name, "--network=none", f"--cpus={args.cpus}",
           f"--memory={args.memory}", "--pids-limit=128", "--user", "10000", "--read-only",
           "--tmpfs", "/tmp:size=64m", "-v", f"{work / 'in'}:/in:ro", "-v", f"{work / 'out'}:/out"]
    if args.workers:
        cmd += ["-e", f"TERMINARZ_WORKERS={args.workers}"]
    for pair in args.env:
        cmd += ["-e", pair]
    cmd += [args.image, "--input", "/in/input.json", "--output", "/out/result.json"]
    if args.time_limit:
        cmd += ["--time-limit", str(args.time_limit)]
    result_file = work / "out" / "result.json"
    t0 = time.monotonic()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    first_file = None
    killed = False
    while proc.poll() is None:
        if first_file is None and result_file.exists():
            first_file = time.monotonic() - t0
        if time.monotonic() - t0 > limit:
            subprocess.run(["docker", "kill", name], capture_output=True)
            killed = True
            break
        time.sleep(0.05)
    try:
        _, stderr = proc.communicate(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        _, stderr = proc.communicate()
    elapsed = time.monotonic() - t0
    if first_file is None and result_file.exists():
        first_file = elapsed
    try:
        result = load(result_file) if result_file.exists() else None
    except ValueError:
        result = None
    shutil.rmtree(work, ignore_errors=True)
    peak = re.search(r"peak memory (\d+) MB", stderr or "")
    own_first = re.search(r"first answer written after ([\d.]+) s", stderr or "")
    return {"result": result, "first_file": first_file, "elapsed": elapsed, "killed": killed,
            "exit": proc.returncode, "stderr": stderr or "",
            "peak_mb": int(peak.group(1)) if peak else None,
            "program_first": float(own_first.group(1)) if own_first else None}


def run_test(t: dict, args) -> dict:
    limit = jury_limit(t["input"])
    run = run_container(t["input"], args, limit, t["name"])
    result, stderr, elapsed = run["result"], run["stderr"], run["elapsed"]
    first_file, killed = run["first_file"], run["killed"]
    if result is None:
        rep = validate(t["input"], None, t["expected"], result_error="no result file")
    else:
        rep = validate(t["input"], result, t["expected"])

    scores = {}
    for code, cond in rep["conditions"].items():
        sc = cond["score"]
        if sc is None and code in ("K19", "K20") and t["accepted_conflict"] is not None and result:
            # bez solvera jury: zaliczamy tylko konflikt identyczny z tym, który API już przyjęło
            sc = 1.0 if sorted(result.get("conflict") or []) == t["accepted_conflict"] else None
        scores[code] = sc
    return {"name": t["name"], "kind": t["kind"], "source": t["source"], "teams": len(t["input"]["teams"]),
            "legs": t["input"].get("legs", 1), "limit": limit, "verdict": rep["verdict"],
            "status": rep["reported_status"], "expected_status": t["expected"]["status"],
            "scores": scores, "breaks": rep["breaks"], "changes": rep.get("changed_matches"),
            "first_file": first_file, "program_first": run["program_first"],
            "elapsed": elapsed, "killed": killed, "exit": run["exit"], "peak_mb": run["peak_mb"],
            "strategy_log": [line for line in stderr.splitlines() if any(
                marker in line for marker in (" patterns", "K23 forced changes", "K23 unrestricted",
                                              "K3 cap ", "K23 cycles", "better schedule (", "adaptive ",
                                              "repair in at most", "local repair in rounds", "closing repair in rounds",
                                              "K3 strategy", "K23 pairs",
                                              "K3 floor", "K3 minimum", "L5 floor", "conflict core",
                                              "L5 profile", "ladder:", " failed ("))],
            "errors": rep["errors"][:3], "stderr_tail": (stderr or "").strip().splitlines()[-2:]}


# ---------------------------------------------------------------- raport
def report(rows: list[dict], show_all: bool) -> float:
    print(f"{'test':<10} {'src':<6} {'n/r':<5} {'verdict':<7} {'status':<18} {'1. plik':>7} {'czas':>6} "
          f"{'limit':>5} {'MB':>5}  oceny")
    per_code: dict[str, list[float]] = {}
    problems = 0
    for r in sorted(rows, key=lambda r: (r["source"], r["kind"], r["name"])):
        vals = [v for v in r["scores"].values()]
        perfect = r["verdict"] == "PASS" and all(v == 1.0 for v in vals)
        for code, v in r["scores"].items():
            if v is not None:
                per_code.setdefault(code, []).append(max(v, -1.0))
        if not perfect:
            problems += 1
        if show_all or not perfect or r["killed"]:
            extra = ""
            if r["breaks"] is not None:
                extra += f" przerwy={r['breaks']}"
            if r["changes"] is not None:
                extra += f" zmiany={r['changes']}"
            if r["killed"]:
                extra += " ZABITY-PO-LIMICIE"
            if r["verdict"] != "PASS":
                extra += f" {r['errors'] or r['stderr_tail']}"
            first = f"{r['first_file']:.1f}" if r["first_file"] is not None else "-"
            print(f"{r['name']:<10} {r['source']:<6} {r['teams']}/{r['legs']:<3} {r['verdict']:<7} "
                  f"{r['status'] or '-':<18} {first:>7} {r['elapsed']:>6.1f} {r['limit']:>5.0f} "
                  f"{r['peak_mb'] or 0:>5}  {r['scores']}{extra}")
    total = 0.0
    print("\nwarunek  testy  średnia  punkty")
    for code in sorted(per_code, key=lambda c: (c[0], int(c[1:]))):
        vals = per_code[code]
        frac = max(0.0, sum(vals) / len(vals))
        pts = frac * CATALOG[code].points
        total += pts
        print(f"{code:<8} {len(vals):>5}  {frac:>7.3f}  {pts:>5.2f} / {CATALOG[code].points}")
    base = [r for r in rows if r["kind"] == "base"]
    base_ok = sum(r["verdict"] == "PASS" for r in base)
    slow = max((r["first_file"] or 99) / r["limit"] for r in rows)
    peak = max((r["peak_mb"] or 0) for r in rows)
    print(f"\ntesty bazowe: {base_ok} / {len(base)} zaliczone")
    print(f"testy z niepełną oceną: {problems} / {len(rows)}; zabite po limicie: {sum(r['killed'] for r in rows)}")
    print(f"najwolniejszy pierwszy plik: {slow:.0%} limitu; szczyt pamięci: {peak} MB")
    print(f"szacunek punktów z testów: {total:.2f} / {sum(CATALOG[c].points for c in per_code)}")
    return total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("only", nargs="*", help="warunki (np. base, L5) albo nazwy testów")
    ap.add_argument("--corpus", choices=("public", "api", "all"), default="all")
    ap.add_argument("--api-selection", choices=("best", "latest"), default="best",
                    help="najlepszy albo ostatni zapisany PASS dla każdego testu API")
    ap.add_argument("--shuffle", type=int, default=0, help="ile dodatkowych permutacji list na test")
    ap.add_argument("--seed", type=int, default=20261212, help="ziarno permutacji")
    ap.add_argument("--image", default="terminarz")
    ap.add_argument("--cpus", default="2")
    ap.add_argument("--memory", default="1g")
    ap.add_argument("--workers", type=int, default=None, help="nadpisz TERMINARZ_WORKERS w kontenerze")
    ap.add_argument("--time-limit", type=float, default=None, help="nadpisz budżet czasu programu")
    ap.add_argument("--env", action="append", default=[], metavar="NAZWA=WARTOŚĆ",
                    help="zmienna środowiskowa dla programu (do strojenia), można powtarzać")
    ap.add_argument("--parallel", type=int, default=4, help="ile kontenerów naraz")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--all", action="store_true", help="pokaż wszystkie testy, nie tylko niepełne")
    ap.add_argument("--json", help="zapisz surowe wyniki do pliku")
    args = ap.parse_args()

    tests = (public_corpus() if args.corpus in ("public", "all") else []) + \
            (api_corpus(args.api_selection) if args.corpus in ("api", "all") else [])
    if args.only:
        tests = [t for t in tests if t["name"] in args.only or t["kind"] in args.only]
    if not tests:
        ap.error("brak pasujących danych, sprawdź --corpus i katalog runs/")
    if args.shuffle < 0 or args.repeat < 1:
        ap.error("--shuffle musi być nieujemne, --repeat dodatnie")
    tests = [case for t in tests for case in shuffled_cases(t, args.shuffle, args.seed)] * args.repeat
    print(f"{len(tests)} testów, obraz {args.image}, {args.cpus} rdzenie, {args.memory}, "
          f"{args.parallel} kontenery naraz", flush=True)
    with ThreadPoolExecutor(args.parallel) as pool:
        rows = list(pool.map(lambda t: run_test(t, args), tests))
    report(rows, args.all)
    if args.json:
        Path(args.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
