#!/usr/bin/env python3
"""Generator własnych testów: losowe ligi w kształcie testów jury i sprawdzenie odpowiedzi programu
sędziami niezależnymi od solvera.

    python tools/fuzz.py --family small --count 400 --jobs 14          # poprawność, bez Dockera
    python tools/fuzz.py --family k3 k4 k23 --count 30 --docker --cpus 1 --jobs 4   # czasy w warunkach jury
    python tools/fuzz.py --replay results/fuzz/failures/small_7_12     # powtórka zapisanego przypadku
    python tools/fuzz.py --family k3 k23 --count 20 --keep results/fuzz/corpus   # zapisz wygenerowane dane
    python tools/fuzz.py --corpus results/fuzz/corpus --docker --cpus 1          # te same dane jeszcze raz

Powtarzalność: rodzina `small` jest w pełni wyznaczona przez ziarno (ten sam numer = te same dane).
Duże ligi powstają z terminarza szukanego przez ograniczony czas, więc ten sam numer może dać inne
dane; do porównań między przebiegami służą `--keep` i `--corpus`.

Skąd wiadomo, jaka odpowiedź jest poprawna:
  * terminarz „podłożony”: najpierw powstaje losowy poprawny terminarz (z modelu kontrolnego
    `tools/oracle.py`, sprawdzony walidatorem jury), a warunki testu są z niego odczytane.
    Taki test ma rozwiązanie z definicji: odpowiedź INFEASIBLE_PROVEN jest wtedy dowodem błędu;
  * każdy terminarz z programu sprawdza walidator jury;
  * każdą odpowiedź „brak rozwiązania” sprawdza model kontrolny: cały test nie ma rozwiązania,
    wskazany konflikt jest sprzeczny i po usunięciu dowolnego warunku przestaje być sprzeczny;
  * dla małych lig model kontrolny liczy najlepszą możliwą liczbę przerw;
  * „bliźniak”: ten sam test po przemianowaniu drużyn i przetasowaniu list musi dać tę samą odpowiedź.

Zapisywane są tylko przypadki z zastrzeżeniami: `results/fuzz/failures/<nazwa>/`.
"""
from __future__ import annotations

import argparse
import collections
import copy
import itertools
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / "src", ROOT / "pakiet", ROOT / "tools"):
    sys.path.insert(0, str(_p))

import oracle  # noqa: E402
from validator.core import validate  # noqa: E402
from validator.instance import parse_instance as jury_parse  # noqa: E402

FAILURES = ROOT / "results" / "fuzz" / "failures"
STAGE_TWO = ("K3", "K4", "K23")
SOFT = ("K6", "K7", "K8", "K9", "K10")
BREAKS = ("K3", "K5", "L5")
FAMILIES = ("small", "league", "dense", "k3", "k4", "k23")
CRITICAL = ("FALSE_INFEASIBLE", "INVALID_SCHEDULE", "NO_RESULT", "WRONG_STATUS")


def team_names() -> list[str]:
    names: set[str] = set()
    for path in (ROOT / "pakiet" / "tests").glob("*/*.input.json"):
        names.update(json.loads(path.read_text(encoding="utf-8"))["teams"])
    return sorted(names) + [f"Klub {k}" for k in range(1, 9)]


NAMES = team_names()


def jury_limit(data: dict) -> float:
    if any(c in data.get("scored", []) for c in STAGE_TWO):
        return 20.0
    return 10.0 if len(data["teams"]) <= 8 else 60.0


# ---------------------------------------------------------------- terminarz podłożony
class Plant:
    """Znany poprawny terminarz, z którego odczytujemy warunki testu."""

    def __init__(self, teams: list[str], rounds: int, matches: list[tuple[int, str, str]]):
        self.teams, self.R, self.matches = teams, rounds, sorted(matches)
        self.venue = {t: {} for t in teams}
        self.meet: dict[frozenset, list[int]] = collections.defaultdict(list)
        for r, h, a in self.matches:
            self.venue[h][r], self.venue[a][r] = "H", "A"
            self.meet[frozenset((h, a))].append(r)

    def host(self, t: str, r: int) -> bool:
        return self.venue[t].get(r) == "H"


def make_plant(raw: dict, rng: random.Random, seconds: float, workers: int) -> Plant | None:
    """Losowy terminarz zgodny z regułami ligi i warunkami już wpisanymi w `raw`."""
    ans = oracle.solve(raw, random_seed=rng.randrange(1 << 30), time_limit=seconds, workers=workers)
    if ans.status != "FEASIBLE":
        return None
    n = len(raw["teams"])
    per_leg = n - 1 if n % 2 == 0 else n
    return Plant(raw["teams"], per_leg * raw.get("legs", 1), ans.matches)


class Ids:
    """Identyfikatory warunków: jak u jury raz kolejne numery, raz losowe trzycyfrowe."""

    def __init__(self, rng: random.Random):
        self.rng, self.used, self.wild = rng, set(), rng.random() < 0.4

    def new(self, prefix: str) -> str:
        k = 0
        while True:
            ident = f"{prefix}{self.rng.randrange(100, 1000) if self.wild else k}"
            k += 1
            if ident not in self.used:
                self.used.add(ident)
                return ident


def add_tv(raw: dict, plant: Plant, rng: random.Random, ids: Ids, count: int, rounds: list[int] | None = None,
           field: str = "tv_picks") -> None:
    pool = [m for m in plant.matches if rounds is None or m[0] in rounds]
    taken = {(p["round"], frozenset(p["teams"])) for p in raw.get("tv_picks", [])}
    pool = [m for m in pool if (m[0], frozenset(m[1:])) not in taken]
    for r, h, a in rng.sample(pool, min(count, len(pool))):
        pick = {"id": ids.new("TV"), "round": r, "teams": rng.sample([h, a], 2)}
        if rng.random() < 0.5:
            pick["home"] = h
        raw.setdefault(field, []).append(pick)


def add_closures(raw: dict, plant: Plant, rng: random.Random, ids: Ids, count: int, max_rounds: int = 1) -> None:
    for _ in range(count):
        t = rng.choice(plant.teams)
        free = [r for r in range(1, plant.R + 1) if not plant.host(t, r)]
        if free:
            rounds = sorted(rng.sample(free, min(len(free), rng.randint(1, max_rounds))))
            raw.setdefault("home_forbidden", []).append({"id": ids.new("Z"), "team": t, "rounds": rounds})


def add_required(raw: dict, plant: Plant, rng: random.Random, ids: Ids, count: int) -> None:
    for _ in range(count):
        t = rng.choice(plant.teams)
        home = [r for r in range(1, plant.R + 1) if plant.host(t, r)]
        if home:
            rounds = sorted(rng.sample(home, min(len(home), rng.randint(1, 2))))
            raw.setdefault("home_required", []).append({"id": ids.new("N"), "team": t, "rounds": rounds})


def add_forbidden(raw: dict, plant: Plant, rng: random.Random, ids: Ids, count: int) -> None:
    for _ in range(count):
        a, b = rng.sample(plant.teams, 2)
        free = [r for r in range(1, plant.R + 1) if r not in plant.meet[frozenset((a, b))]]
        rounds = sorted(rng.sample(free, min(len(free), rng.randint(1, max(1, plant.R - 2)))))
        raw.setdefault("forbidden_match", []).append({"id": ids.new("F"), "teams": [a, b], "rounds": rounds})


def add_separated(raw: dict, plant: Plant, rng: random.Random, ids: Ids, count: int, gap: int | None = None) -> None:
    for _ in range(count):
        for _try in range(50):
            a, b, c, d = rng.sample(plant.teams, 4)
            dist = min(abs(x - y) for x in plant.meet[frozenset((a, b))] for y in plant.meet[frozenset((c, d))])
            want = gap if gap is not None else rng.randint(2, max(2, plant.R - 1))
            if dist >= min(want, 2):
                raw.setdefault("separated_matches", []).append(
                    {"id": ids.new("R"), "matches": [[a, b], [c, d]], "min_gap": min(want, dist)})
                break


def structure(raw: dict, rng: random.Random, ids: Ids, pairs: int, group: int, group_limit: int | None) -> None:
    """Warunki, które trzeba znać przed ułożeniem terminarza: pary i grupy bezpieczeństwa."""
    teams = rng.sample(raw["teams"], len(raw["teams"]))
    if pairs:
        raw["security_pairs"] = [{"id": ids.new("B"), "teams": [teams.pop(), teams.pop()]} for _ in range(pairs)]
    if group:
        members = rng.sample(raw["teams"], group)
        raw["security_groups"] = [{"id": ids.new("G"), "teams": members,
                                   "max_home": group_limit if group_limit is not None else (group + 1) // 2}]


# ---------------------------------------------------------------- zmiany psujące (wynik nieznany z góry)
def mutate(raw: dict, plant: Plant, rng: random.Random, ids: Ids) -> str:
    """Jedna zmiana, której terminarz podłożony nie spełnia. Zwraca nazwę zmiany."""
    R, teams = plant.R, plant.teams
    kinds = ["move_tv", "flip_home", "random_tv", "home_chain", "closure", "pair", "forbid", "gap", "puzzle",
             "puzzle", "streak"]
    kind = rng.choice(kinds)
    picks = raw.get("tv_picks", [])
    if kind == "move_tv" and picks:
        rng.choice(picks)["round"] = rng.randint(1, R)
    elif kind == "flip_home" and picks:
        p = rng.choice(picks)
        a, b = p["teams"]
        p["home"] = b if plant.host(a, p["round"]) else a
    elif kind == "random_tv":
        a, b = rng.sample(teams, 2)
        raw.setdefault("tv_picks", []).append({"id": ids.new("TV"), "round": rng.randint(1, R), "teams": [a, b],
                                               "home": a})
    elif kind == "home_chain":
        t, start = rng.choice(teams), rng.randint(1, max(1, R - 3))
        rounds = list(range(start, min(R, start + rng.randint(1, 3)) + 1))
        raw.setdefault("home_required", []).append({"id": ids.new("N"), "team": t, "rounds": rounds})
    elif kind == "closure":
        t = rng.choice(teams)
        home = [r for r in range(1, R + 1) if plant.host(t, r)]
        rounds = sorted(rng.sample(home, min(len(home), rng.randint(1, 4))))
        raw.setdefault("home_forbidden", []).append({"id": ids.new("Z"), "team": t, "rounds": rounds})
    elif kind == "pair":
        busy = {t for p in raw.get("security_pairs", []) for t in p["teams"]}
        free = [t for t in teams if t not in busy]
        if len(free) >= 2:
            raw.setdefault("security_pairs", []).append({"id": ids.new("B"), "teams": rng.sample(free, 2)})
    elif kind == "forbid":
        a, b = rng.sample(teams, 2)
        keep = rng.sample(range(1, R + 1), rng.randint(1, 2))
        raw.setdefault("forbidden_match", []).append(
            {"id": ids.new("F"), "teams": [a, b], "rounds": [r for r in range(1, R + 1) if r not in keep]})
    elif kind == "gap":
        a, b, c, d = rng.sample(teams, 4)
        raw.setdefault("separated_matches", []).append(
            {"id": ids.new("R"), "matches": [[a, b], [c, d]], "min_gap": rng.randint(max(2, R - 3), R)})
    elif kind == "puzzle":
        # łamigłówka jury: wszystkie mecze kolejki poza jednym są wybrane przez telewizję,
        # więc ostatnia para musi zagrać właśnie wtedy, a telewizja chce jej w innej kolejce
        r = rng.randint(1, R)
        games = [m for m in plant.matches if m[0] == r]
        left = games.pop(rng.randrange(len(games)))
        have = {(p["round"], frozenset(p["teams"])) for p in picks}
        for _, h, a in games:
            if (r, frozenset((h, a))) not in have:
                raw.setdefault("tv_picks", []).append({"id": ids.new("TV"), "round": r, "teams": [h, a]})
        other = rng.choice([x for x in range(1, R + 1) if x != r])
        raw["tv_picks"] = [p for p in raw.get("tv_picks", []) if frozenset(p["teams"]) != frozenset(left[1:])]
        raw["tv_picks"].append({"id": ids.new("TV"), "round": other, "teams": list(left[1:])})
    elif kind == "streak":
        raw["max_streak"] = 2
    return kind


# ---------------------------------------------------------------- rodziny testów
def base_raw(n: int, legs: int, rng: random.Random) -> dict:
    raw = {"schema_version": "1.0", "teams": rng.sample(NAMES, n), "legs": legs}
    if n % 2:
        raw["allow_byes"] = True
    return raw


def gen_small(rng: random.Random, workers: int) -> dict | None:
    """Kształt testów bazowych i K1, K5-K8, K13-K20: mała liga, dużo warunków, część bez rozwiązania."""
    n = 8 if rng.random() < 0.85 else rng.choice([6, 10])
    legs = 2 if rng.random() < 0.25 else 1
    ids, raw = Ids(rng), base_raw(n, legs, rng)
    group = 3 if rng.random() < 0.25 else 0
    limit = 1 if group and legs == 1 and rng.random() < 0.4 else None
    structure(raw, rng, ids, pairs=rng.choice([0, 1, 2, 2]), group=group, group_limit=limit)
    if rng.random() < 0.15:
        raw["max_streak"] = 2
    plant = make_plant(raw, rng, 3.0, workers)
    if plant is None:
        return None
    add_tv(raw, plant, rng, ids, rng.randint(2, 12))
    if rng.random() < 0.25:
        add_closures(raw, plant, rng, ids, rng.randint(1, 3), max_rounds=3)
    if rng.random() < 0.25:
        add_required(raw, plant, rng, ids, rng.randint(1, 3))
    if rng.random() < 0.25:
        add_forbidden(raw, plant, rng, ids, rng.randint(1, 2))
    if rng.random() < 0.25:
        add_separated(raw, plant, rng, ids, rng.randint(1, 2))
    scored = rng.choice([[], [], ["K5"], ["K5"], ["K6"], ["K7"], ["K8"], ["K5", "K6"], ["K5", "K7"], ["K8"],
                         ["K10"], ["K9"], ["K5", "K6", "K7", "K8"], ["K13"], ["K18"], ["K19"], ["K20"]])
    if legs == 2:
        scored = [c for c in scored if c != "K9"] + rng.choice([["K1"], ["K9"], []])
    if "K7" in scored:
        raw["max_breaks_per_team"] = rng.choice([1, 1, 2])
    if "K10" in scored:
        raw["top_matches"] = [rng.sample(raw["teams"], 2) for _ in range(rng.randint(2, 4))]
    raw["scored"] = scored
    changes = [mutate(raw, plant, rng, ids) for _ in range(rng.choice([0, 0, 1, 1, 2]))]
    return {"input": raw, "planted": not changes, "note": ",".join(changes)}


def gen_league(rng: random.Random, workers: int) -> dict | None:
    """Kształt testów L1, L2, L4, L5: liga 16 drużyn (czasem 12-20), pary, grupa, wybory telewizji."""
    n = 16 if rng.random() < 0.8 else rng.choice([12, 14, 18, 20])
    legs = rng.choice([1, 1, 2])
    ids, raw = Ids(rng), base_raw(n, legs, rng)
    structure(raw, rng, ids, pairs=3, group=3 if rng.random() < 0.4 else 0, group_limit=None)
    plant = make_plant(raw, rng, 8.0 * legs, workers)
    if plant is None:
        return None
    add_tv(raw, plant, rng, ids, rng.randint(6, 19))
    raw["scored"] = [rng.choice(["L1", "L4", "L5", "L5"]) if legs == 1 else "L2"]
    changes = [mutate(raw, plant, rng, ids) for _ in range(rng.choice([0, 0, 0, 1]))]
    return {"input": raw, "planted": not changes, "note": ",".join(changes)}


def gen_dense(rng: random.Random, workers: int) -> dict | None:
    """Duża liga obłożona warunkami dużo gęściej niż testy jury: szukamy odpowiedzi UNKNOWN
    i przekroczeń czasu tam, gdzie jury dotąd nie zaglądało."""
    n = rng.choice([16, 16, 17, 18, 20, 20, 24, 25])
    legs = rng.choice([1, 1, 2])
    ids, raw = Ids(rng), base_raw(n, legs, rng)
    structure(raw, rng, ids, pairs=rng.randint(2, n // 4), group=rng.choice([0, 3, 4, 5]), group_limit=None)
    if rng.random() < 0.2:
        raw["max_streak"] = 2
    plant = make_plant(raw, rng, 8.0 + n * legs / 2, workers)
    if plant is None:
        return None
    add_tv(raw, plant, rng, ids, rng.randint(n, 4 * n))
    add_closures(raw, plant, rng, ids, rng.randint(8, 30), max_rounds=3)
    add_required(raw, plant, rng, ids, rng.randint(0, 12))
    add_forbidden(raw, plant, rng, ids, rng.randint(0, 8))
    add_separated(raw, plant, rng, ids, rng.randint(0, 5))
    raw["scored"] = ["K4"] if n % 2 else [rng.choice(["L1", "L4", "K3", "L5"]) if legs == 1 else rng.choice(["L2", "K3"])]
    changes = [mutate(raw, plant, rng, ids) for _ in range(rng.choice([0, 0, 1]))]
    return {"input": raw, "planted": not changes, "note": ",".join(changes)}


def stage_two(n: int, legs: int, rng: random.Random, workers: int, tv: int = 15) -> tuple[dict, Plant, Ids] | None:
    """Kształt testów etapu 2: 15 wyborów telewizji, 4 pary, grupa 4 drużyn, 8 zamknięć, 1 odstęp."""
    ids, raw = Ids(rng), base_raw(n, legs, rng)
    raw["allow_byes"] = bool(n % 2)
    raw["max_streak"] = 3
    small = n <= 10
    structure(raw, rng, ids, pairs=2 if small else 4, group=0 if small else 4, group_limit=2)
    raw.setdefault("security_groups", [])
    plant = make_plant(raw, rng, 6.0 + n * legs / 2, workers)
    if plant is None:
        return None
    add_tv(raw, plant, rng, ids, 8 if small else tv)
    add_closures(raw, plant, rng, ids, 8)
    add_separated(raw, plant, rng, ids, 1, gap=3)
    return raw, plant, ids


def gen_k3(rng: random.Random, workers: int) -> dict | None:
    n = rng.choice([16, 20, 24]) if rng.random() < 0.8 else rng.choice([18, 22])
    made = stage_two(n, rng.choice([1, 2]), rng, workers)
    if made is None:
        return None
    made[0]["scored"] = ["K3"]
    return {"input": made[0], "planted": True, "note": ""}


def gen_k4(rng: random.Random, workers: int) -> dict | None:
    n = rng.choice([9, 17, 25]) if rng.random() < 0.8 else rng.choice([11, 13, 15, 19, 21, 23])
    made = stage_two(n, rng.choice([1, 2]), rng, workers)
    if made is None:
        return None
    made[0]["scored"] = ["K4"]
    return {"input": made[0], "planted": True, "note": ""}


def gen_k23(rng: random.Random, workers: int) -> dict | None:
    """Zmiana w sezonie: stary terminarz spełnia stare warunki, po rozegranych kolejkach dochodzą nowe."""
    n = rng.choice([16, 25]) if rng.random() < 0.8 else rng.choice([17, 20, 24])
    made = stage_two(n, 1, rng, workers)
    if made is None:
        return None
    raw, plant, ids = made
    played = 6 if rng.random() < 0.8 else rng.randint(3, 9)
    later = list(range(played + 1, plant.R + 1))
    raw.update(scored=["K23"], mode="in_season", played_rounds=played,
               previous_schedule=[{"round": r, "home": h, "away": a} for r, h, a in plant.matches])
    news = []
    for _ in range(rng.choice([1, 1, 1, 2])):          # zamknięcie stadionu w kolejce, w której drużyna gra u siebie
        if rng.random() < 0.65:
            t = rng.choice(plant.teams)
            home = [r for r in later if plant.host(t, r)]
            if home:
                raw["home_forbidden"].append({"id": ids.new("Z"), "team": t, "rounds": [rng.choice(home)]})
                news.append("closure")
    for _ in range(rng.choice([1, 1, 1, 2])):          # nowy wybór telewizji: mecz z przyszłości w innej kolejce
        r, h, a = rng.choice([m for m in plant.matches if m[0] > played])
        fixed = {frozenset(p["teams"]) for p in raw["tv_picks"] + raw.get("new_tv_picks", [])}
        if frozenset((h, a)) in fixed:
            continue
        raw.setdefault("new_tv_picks", []).append(
            {"id": ids.new("TV"), "round": rng.choice([x for x in later if x != r]), "teams": [h, a],
             "home": rng.choice([h, a])})
        news.append("tv")
    if not news:
        return None
    return {"input": raw, "planted": False, "note": ",".join(news)}


GENERATORS = {"small": gen_small, "league": gen_league, "dense": gen_dense, "k3": gen_k3, "k4": gen_k4, "k23": gen_k23}


def make_case(family: str, seed: int, index: int, workers: int = 1) -> dict | None:
    """Przypadek numer `index` rodziny `family`.

    Dla rodziny `small` to samo ziarno daje te same dane; duże ligi zależą też od tego, jaki
    terminarz model kontrolny znalazł w zadanym czasie (patrz `--keep` i `--corpus`).
    """
    for attempt in range(20):
        rng = random.Random(f"{seed}:{family}:{index}:{attempt}")
        case = GENERATORS[family](rng, workers)
        if case is not None and not jury_parse(case["input"]).problems:
            case.update(name=f"{family}_{seed}_{index}", family=family)
            return case
    return None


def twin(raw: dict, rng: random.Random) -> dict:
    """Ten sam test po przemianowaniu drużyn i przetasowaniu kolejności drużyn i warunków."""
    teams = raw["teams"]
    names = dict(zip(teams, rng.sample(teams, len(teams))))

    def walk(x):
        if isinstance(x, str):
            return names.get(x, x)
        if isinstance(x, list):
            return [walk(y) for y in x]
        if isinstance(x, dict):
            return {k: (v if k in ("id", "scored", "mode", "schema_version") else walk(v)) for k, v in x.items()}
        return x

    out = walk(copy.deepcopy(raw))
    for key, value in out.items():
        if isinstance(value, list) and key != "scored":
            rng.shuffle(value)
    return out


# ---------------------------------------------------------------- uruchomienie programu
def run_native(data: dict, limit: float, workers: int) -> dict:
    """Program w tym środowisku, zatrzymany po limicie jury; liczy się plik, który już istnieje."""
    work = Path(tempfile.mkdtemp(prefix="fuzz_"))
    inp, out = work / "input.json", work / "result.json"
    inp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    t0 = time.monotonic()
    proc = subprocess.Popen([sys.executable, "-m", "terminarz.cli", "--input", str(inp), "--output", str(out),
                             "--workers", str(workers)], env=env, stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE, text=True)
    killed = False
    try:
        _, stderr = proc.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        proc.kill()
        killed = True
        _, stderr = proc.communicate()
    elapsed = time.monotonic() - t0
    try:
        result = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
    except ValueError:
        result = None
    shutil.rmtree(work, ignore_errors=True)
    return {"result": result, "elapsed": elapsed, "killed": killed, "exit": proc.returncode, "stderr": stderr or ""}


def run_program(data: dict, opts) -> dict:
    limit = jury_limit(data)
    if opts.docker:
        import bench_docker
        args = SimpleNamespace(cpus=opts.cpus, memory="1g", workers=None, env=[], image=getattr(opts, "image", "terminarz"), time_limit=None)
        run = bench_docker.run_container(data, args, limit, "fuzz")
    else:
        run = run_native(data, limit, opts.workers)
    run["limit"] = limit
    return run


# ---------------------------------------------------------------- sprawdzenie odpowiedzi
def restricted(raw: dict, keep: set[str]) -> dict:
    out = copy.deepcopy(raw)
    for key, value in raw.items():
        if isinstance(value, list) and value and all(isinstance(x, dict) and "id" in x for x in value):
            out[key] = [x for x in value if x["id"] in keep]
    return out


def examine(case: dict, run: dict, opts) -> tuple[list[str], dict]:
    """Zwraca listę zastrzeżeń (pusta = odpowiedź bez zarzutu) i liczby do raportu."""
    raw, result = case["input"], run["result"]
    small = len(raw["teams"]) <= 10
    scored = raw.get("scored", [])
    problems: list[str] = []
    info: dict = {"status": None, "elapsed": round(run["elapsed"], 2), "limit": run["limit"],
                  "peak_mb": run.get("peak_mb")}
    if run["killed"]:
        problems.append(f"TIME: program still running at the {run['limit']:.0f} s limit")
    elif run["elapsed"] > 0.93 * run["limit"]:
        problems.append(f"TIME_CLOSE: finished after {run['elapsed']:.1f} s of {run['limit']:.0f} s")
    if result is None:
        return problems + ["NO_RESULT: no readable result file; stderr: " + run["stderr"].strip()[-300:]], info
    status = info["status"] = result.get("status")
    oracle_time = opts.oracle_seconds if small else opts.oracle_seconds * 6

    if status == "FEASIBLE":
        rep = validate(raw, result)
        if rep["verdict"] != "PASS":
            return problems + [f"INVALID_SCHEDULE: {rep['summary']}: {rep['errors'][:3]}"], info
        problems += [f"PENALTIES: {w}" for w in rep["warnings"] if "penalties" in w]
        info["breaks"], info["changes"] = rep["breaks"], rep["changed_matches"]
        softs = tuple(c for c in scored if c in SOFT)
        breaks_scored = any(c in scored for c in BREAKS)
        # kolejność celów programu: reguły miękkie, potem przerwy; wyjątek: K9 ustępuje przerwom
        first = tuple(c for c in softs if not (c == "K9" and breaks_scored))
        if small and not raw.get("mode") and (softs or breaks_scored):
            if first and oracle.solve(raw, require_soft=first, time_limit=oracle_time, workers=2).status != "FEASIBLE":
                # Wszystkich naraz spełnić się nie da. Program ma wtedy spełnić ich jak najwięcej,
                # a przy tej liczbie mieć jak najmniej przerw: sprawdzamy oba poziomy.
                info["softs_conflict"] = True
                met = sum(1 for c in first if rep["conditions"][c]["score"] == 1.0)
                for size in range(len(first) - 1, 0, -1):
                    sets = [c for c in itertools.combinations(first, size)
                            if oracle.solve(raw, require_soft=c, time_limit=oracle_time, workers=2).status == "FEASIBLE"]
                    if not sets:
                        continue
                    if met < size:
                        problems.append(f"SOFT: {size} of {first} can be satisfied together ({sets[0]}), got {met}")
                    elif breaks_scored:
                        mins = [oracle.solve(raw, require_soft=c, minimize="breaks", time_limit=oracle_time, workers=2)
                                for c in sets]
                        if all(b.optimal for b in mins):
                            info["best_breaks"] = min(b.value for b in mins)
                            if rep["breaks"] > info["best_breaks"]:
                                problems.append(f"QUALITY: {rep['breaks']} breaks with {met} soft rules met, "
                                                f"proven minimum {info['best_breaks']}")
                    break
            else:
                for code in first:
                    if rep["conditions"][code]["score"] != 1.0:
                        problems.append(f"SOFT: {code} can be satisfied (together with {first}) but is not")
                if breaks_scored:
                    best = oracle.solve(raw, require_soft=first, minimize="breaks", time_limit=oracle_time, workers=2)
                    if best.optimal:
                        info["best_breaks"] = best.value
                        if rep["breaks"] > best.value and not problems:
                            problems.append(f"QUALITY: {rep['breaks']} breaks, proven minimum {best.value}")
        if raw.get("mode") == "in_season" and opts.changes_seconds:
            best = oracle.solve(raw, minimize="changes", time_limit=opts.changes_seconds, workers=opts.oracle_workers)
            if best.value is not None:
                info["best_changes"], info["best_changes_proven"] = best.value, best.optimal
                if best.value < rep["changed_matches"]:
                    problems.append(f"QUALITY: {rep['changed_matches']} changed matches, the control model "
                                    f"found {best.value}{' (proven minimum)' if best.optimal else ''}")
    elif status == "INFEASIBLE_PROVEN":
        if case["planted"]:
            return problems + ["FALSE_INFEASIBLE: the test was built from a valid schedule"], info
        whole = oracle.solve(raw, time_limit=oracle_time, workers=2)
        if whole.status == "FEASIBLE":
            return problems + ["FALSE_INFEASIBLE: the control model found a schedule"], info
        if whole.status != "INFEASIBLE":
            info["unverified"] = True
        ids = set(jury_parse(raw).condition_ids())
        conflict = result.get("conflict")
        if not isinstance(conflict, list) or any(c not in ids for c in conflict):
            problems.append(f"CONFLICT: bad conflict field {conflict!r}")
        else:
            info["conflict"] = len(conflict)
            core = oracle.solve(restricted(raw, set(conflict)), time_limit=oracle_time, workers=2)
            if core.status == "FEASIBLE":
                problems.append(f"CONFLICT: conditions {conflict} do not conflict")
            if core.status == "UNKNOWN":
                info["conflict_unjudged"] = True  # model kontrolny nie rozstrzygnął w swoim limicie
            for drop in conflict if core.status == "INFEASIBLE" else []:
                less = oracle.solve(restricted(raw, set(conflict) - {drop}), time_limit=oracle_time, workers=2)
                if less.status == "INFEASIBLE":
                    problems.append(f"CONFLICT: reducible, still contradictory without {drop}")
                    break
                if less.status == "UNKNOWN":
                    info["conflict_unjudged"] = True
            if len(conflict) >= len(ids) and len(ids) > 1 and "K19" in scored:
                info["conflict_all"] = True
    else:
        problems.append(f"WRONG_STATUS: {status}: {str(result.get('reason'))[:200]}")
    return problems, info


def process(family: str, seed: int, index: int, opts) -> dict:
    """Generuje, uruchamia i sprawdza jeden przypadek (oraz jego bliźniaka)."""
    case = make_case(family, seed, index, opts.plant_workers)
    if case is None:
        return {"name": f"{family}_{seed}_{index}", "family": family, "skipped": True, "problems": []}
    if opts.keep:
        Path(opts.keep).mkdir(parents=True, exist_ok=True)
        (Path(opts.keep) / f"{case['name']}.json").write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    return check_case(case, opts, random.Random(f"{seed}:{family}:{index}:twin"))


def process_saved(path: str, opts) -> dict:
    """Sprawdza przypadek zapisany wcześniej przez `--keep`."""
    case = json.loads(Path(path).read_text(encoding="utf-8"))
    return check_case(case, opts, random.Random(case["name"]))


def check_case(case: dict, opts, rng: random.Random) -> dict:
    run = run_program(case["input"], opts)
    problems, info = examine(case, run, opts)
    row = {"name": case["name"], "family": case["family"], "planted": case["planted"], "note": case["note"],
           "teams": len(case["input"]["teams"]), "legs": case["input"].get("legs", 1), **info}
    saved = {"input.json": case["input"], "result.json": run["result"]}
    if rng.random() < opts.twins and len(case["input"]["teams"]) <= 10 and not problems:
        other = dict(case, input=twin(case["input"], rng), name=case["name"] + "_twin")
        run2 = run_program(other["input"], opts)
        problems2, info2 = examine(other, run2, opts)
        problems += [f"TWIN: {p}" for p in problems2]
        if info2["status"] != info["status"]:
            problems.append(f"WRONG_STATUS: twin answered {info2['status']}, original {info['status']}")
        elif info.get("best_breaks") is not None and info2.get("breaks") != info.get("breaks"):
            problems.append(f"TWIN: {info2.get('breaks')} breaks, original {info.get('breaks')}")
        if problems:
            saved.update({"twin.input.json": other["input"], "twin.result.json": run2["result"]})
    row["problems"] = problems
    if problems:
        folder = FAILURES / case["name"]
        folder.mkdir(parents=True, exist_ok=True)
        for name, content in saved.items():
            (folder / name).write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")
        (folder / "report.json").write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
        (folder / "stderr.txt").write_text(run["stderr"][-4000:], encoding="utf-8")
    return row


# ---------------------------------------------------------------- raport
def report(rows: list[dict]) -> int:
    done = [r for r in rows if not r.get("skipped")]
    bad = [r for r in done if r["problems"]]
    print(f"\n{'rodzina':8} {'testy':>5} {'rozw.':>6} {'brak':>5} {'inne':>5} {'zastrz.':>8} "
          f"{'maks. czas / limit':>19} {'mediana':>8}")
    for family in sorted({r["family"] for r in done}):
        part = [r for r in done if r["family"] == family]
        share = sorted(r["elapsed"] / r["limit"] for r in part)
        count = collections.Counter(r["status"] for r in part)
        print(f"{family:8} {len(part):5} {count['FEASIBLE']:6} {count['INFEASIBLE_PROVEN']:5} "
              f"{len(part) - count['FEASIBLE'] - count['INFEASIBLE_PROVEN']:5} "
              f"{sum(1 for r in part if r['problems']):8} {share[-1]:18.0%} {share[len(share) // 2]:8.0%}")
    kinds = collections.Counter(p.split(":")[0] for r in bad for p in r["problems"])
    print(f"\nprzypadki: {len(done)}, pominięte przy generowaniu: {len(rows) - len(done)}, "
          f"z zastrzeżeniami: {len(bad)} {dict(kinds) if kinds else ''}")
    open_checks = {key: sum(1 for r in done if r.get(key)) for key in ("unverified", "conflict_unjudged")}
    print(f"odpowiedzi 'brak rozwiązania', których model kontrolny nie rozstrzygnął w swoim limicie: "
          f"{open_checks['unverified']}; konflikty bez rozstrzygniętej nieredukowalności: {open_checks['conflict_unjudged']}")
    for r in bad[:40]:
        print(f"  {r['name']:22} {r['teams']:>2} dr. / {r['legs']} r.  [{r['note']}]")
        for p in r["problems"][:3]:
            print(f"      {p[:230]}")
    if bad:
        print(f"\nzapisane w {FAILURES}")
    return 1 if any(p.startswith(CRITICAL) for r in bad for p in r["problems"]) else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--family", nargs="+", default=["small"], choices=FAMILIES)
    ap.add_argument("--count", type=int, default=50, help="liczba przypadków na rodzinę")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--first", type=int, default=0, help="numer pierwszego przypadku")
    ap.add_argument("--jobs", type=int, default=4, help="ile przypadków naraz")
    ap.add_argument("--workers", type=int, default=2, help="wątki solvera (poza Dockerem)")
    ap.add_argument("--docker", action="store_true", help="uruchamiaj w kontenerze z ograniczeniami jury")
    ap.add_argument("--cpus", default="2")
    ap.add_argument("--image", default="terminarz", help="obraz Dockera (np. starsza wersja do porównania)")
    ap.add_argument("--twins", type=float, default=0.3, help="udział małych przypadków sprawdzanych bliźniakiem")
    ap.add_argument("--oracle-seconds", type=float, default=20.0)
    ap.add_argument("--oracle-workers", type=int, default=4)
    ap.add_argument("--plant-workers", type=int, default=1)
    ap.add_argument("--changes-seconds", type=float, default=0.0,
                    help="K23: tyle sekund model kontrolny szuka mniejszej liczby zmian (0 = nie szuka)")
    ap.add_argument("--replay", help="katalog zapisanego przypadku: uruchom go ponownie")
    ap.add_argument("--keep", help="katalog, w którym zapisać dane każdego wygenerowanego przypadku")
    ap.add_argument("--corpus", help="katalog z przypadkami zapisanymi przez --keep: sprawdź je zamiast generować")
    ap.add_argument("--json", help="zapisz wszystkie wiersze raportu")
    opts = ap.parse_args()

    if opts.replay:
        folder = Path(opts.replay)
        old = json.loads((folder / "report.json").read_text(encoding="utf-8"))
        case = {"name": old["name"] + "_replay", "family": old["family"], "planted": old["planted"],
                "note": old["note"], "input": json.loads((folder / "input.json").read_text(encoding="utf-8"))}
        opts.twins = 0.0
        row = check_case(case, opts, random.Random(0))
        print(json.dumps(row, ensure_ascii=False, indent=1))
        return 1 if row["problems"] else 0

    rows, t0 = [], time.monotonic()
    saved = sorted(Path(opts.corpus).glob("*.json")) if opts.corpus else []
    jobs = [(f, opts.seed, i) for f in opts.family for i in range(opts.first, opts.first + opts.count)]
    with ProcessPoolExecutor(max_workers=opts.jobs) as pool:
        if opts.corpus:
            futures = {pool.submit(process_saved, str(path), opts): (path.stem.split("_")[0], path.stem) for path in saved}
            jobs = saved
        else:
            futures = {pool.submit(process, f, s, i, opts): (f, f"{f}_{s}_{i}") for f, s, i in jobs}
        for k, fut in enumerate(as_completed(futures), 1):
            try:
                row = fut.result()
            except Exception as e:  # błąd narzędzia, nie programu: też chcemy go zobaczyć
                f, name = futures[fut]
                row = {"name": name, "family": f, "skipped": True,
                       "problems": [], "tool_error": f"{type(e).__name__}: {e}"}
                print(f"  ! {row['name']}: {row['tool_error'][:300]}", flush=True)
            rows.append(row)
            if row["problems"]:
                print(f"  {row['name']}: {row['problems'][0][:200]}", flush=True)
            if k % 25 == 0 or k == len(jobs):
                print(f"[{time.monotonic() - t0:6.0f} s] {k}/{len(jobs)}", flush=True)
    if opts.json:
        Path(opts.json).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    errors = [r for r in rows if r.get("tool_error")]
    if errors:
        print(f"\nbłędy narzędzia: {len(errors)} (np. {errors[0]['tool_error'][:200]})")
    return report(rows)


if __name__ == "__main__":
    sys.exit(main())
