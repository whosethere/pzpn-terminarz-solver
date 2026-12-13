"""Odporność: śmieciowe dane, zgodność sprawdzania danych z walidatorem jury, awarie strategii,
cały program uruchomiony z wiersza poleceń.

    uv run pytest tests/test_robustness.py -q
"""
from __future__ import annotations

import copy
import json
import math
import random
import subprocess
import sys
from pathlib import Path

import pytest

from terminarz import search
from terminarz.instance import InvalidInput, Unsupported, parse_instance
from terminarz.model import QUALITY, count_breaks
from terminarz.solver import solve
from validator.instance import parse_instance as jury_parse

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "pakiet" / "tests"
SEED = 20261212
INDEX = json.loads((TESTS / "index.json").read_text(encoding="utf-8"))


def load(name: str) -> dict:
    return json.loads((TESTS / name).read_text(encoding="utf-8"))


def by_test(test: str) -> dict:
    return load(f"{test.rsplit('_', 1)[0]}/{test}.input.json")


# ---------------------------------------------------------------- śmieci w polach reguł dodatkowych
JUNK = [None, 7, "soon", [], {}, [1, 2], [[1]], [{}], {"a": []}, [{"team": ["A"], "round": {}}], [["x", "y"]]]
OPTIONAL_FIELDS = ["home_wishes", "promoted", "previous_standings", "referees", "team_cities",
                   "allowed_times", "latest_kickoff", "travel", "withdrawn", "change", "variants"]
ALL_RULES = ("K9", "K10", "K11", "K12", "K21", "K27", "K28", "K29", "K30", "L6", "X1")


@pytest.mark.parametrize("test", ["base_01", "base_03", "base_05", "K1_01"])
def test_junk_in_optional_fields_never_changes_the_status(test):
    """Błąd, który ten test wykrywa: `"promoted": [{}]` wywoływało TypeError i odpowiedź UNKNOWN."""
    rng = random.Random(f"{SEED}-{test}")
    clean = by_test(test)
    expected = solve(clean, lambda r: None, time_limit=5, workers=1)["status"]
    for _ in range(12):
        data = copy.deepcopy(clean)
        for name in rng.sample(OPTIONAL_FIELDS, rng.randint(1, 4)):
            data[name] = rng.choice(JUNK)
        rules = tuple(rng.sample(ALL_RULES, rng.randint(0, 4)))
        result = solve(data, lambda r: None, time_limit=5, workers=1, rules=rules)
        assert result["status"] == expected, (rules, {k: data[k] for k in OPTIONAL_FIELDS if k in data})


# ---------------------------------------------------------------- dane: my kontra walidator jury
def mutate(data: dict, rng: random.Random) -> dict:
    """Jedna losowa zmiana w danych testu: czasem psuje pole warunku twardego, czasem nie."""
    d = copy.deepcopy(data)
    lists = [k for k in ("tv_picks", "security_pairs", "home_forbidden", "home_required", "forbidden_match",
                         "separated_matches", "security_groups") if d.get(k)]
    kind = rng.choice(["team", "round", "id", "dup", "type", "field", "legs", "streak", "teams", "none"])
    if kind in ("team", "round", "id", "dup", "type") and not lists:
        kind = "none"
    if kind in ("team", "round", "id", "dup", "type"):
        items = d[rng.choice(lists)]
        item = rng.choice(items)
        if kind == "team":
            key = next((k for k in ("teams", "team") if k in item), None)
            if key == "teams":
                item["teams"] = rng.choice([[item["teams"][0], "Nobody FC"], item["teams"][:1],
                                            [item["teams"][0]] * 2, "x", item["teams"]])
            elif key == "team":
                item["team"] = rng.choice(["Nobody FC", 5, "", item["team"]])
        elif kind == "round":
            key = next((k for k in ("round", "rounds") if k in item), None)
            if key == "round":
                item["round"] = rng.choice([0, 999, "3", True, 1.5, item["round"]])
            elif key == "rounds":
                item["rounds"] = rng.choice([[], [0], [1, 999], "1", item["rounds"]])
        elif kind == "id":
            item["id"] = rng.choice(["", None, 5, "H6", "K13", "MIRROR", "L1", "K2", "zwykly"])
        elif kind == "dup":
            items.append(copy.deepcopy(item))
        else:
            items[rng.randrange(len(items))] = rng.choice([5, "x", None, []])
    elif kind == "field":
        d[rng.choice(["tv_picks", "security_groups", "top_matches"])] = rng.choice([5, "x", {}, [], [["A"]]])
    elif kind == "legs":
        d["legs"] = rng.choice([0, 3, "2", True, 1, 2])
    elif kind == "streak":
        d[rng.choice(["max_streak", "max_breaks_per_team"])] = rng.choice([0, -1, "2", 2.5, True, 1, 4])
    elif kind == "teams":
        d["teams"] = rng.choice([d["teams"][:-1], d["teams"] + [d["teams"][0]], d["teams"][:1], "x",
                                 d["teams"][:-1] + [""]])
    return d


def test_input_checks_match_the_jury_validator():
    """INVALID_INPUT dokładnie wtedy, gdy walidator jury uznaje dane za niepoprawne.

    Błąd, który ten test wykrywa: pomyłka w naszej kopii reguł sprawdzania danych dałaby
    INVALID_INPUT dla poprawnego testu (0 punktów za test) albo przepuściła dane z błędem.
    Tryb zmiany w sezonie pomijamy: tam walidator sprawdza też poprzedni terminarz.
    """
    rng = random.Random(SEED)
    sources = [load(t["input"]) for t in INDEX]
    sources = [d for d in sources if d.get("mode") != "in_season"]
    checked = invalid = 0
    for _ in range(1500):
        data = mutate(rng.choice(sources), rng)
        jury_ok = not jury_parse(data).problems
        try:
            parse_instance(data)
            ours_ok = True
        except InvalidInput:
            ours_ok = False
        except Unsupported:
            continue
        assert ours_ok == jury_ok, (jury_parse(data).problems[:2], {k: v for k, v in data.items() if k != "teams"})
        checked += 1
        invalid += not jury_ok
    assert checked > 1000 and 200 < invalid < checked - 200, (checked, invalid)


def test_every_public_and_api_input_is_accepted():
    files = [TESTS / t["input"] for t in INDEX] + sorted((ROOT / "runs").glob("*/input.json"))
    for path in files:
        parse_instance(json.loads(path.read_text(encoding="utf-8")))
    assert len(files) >= len(INDEX)


# ---------------------------------------------------------------- drabina przerw kontra udowodnione minimum
@pytest.mark.parametrize("test", ["base_01", "base_02", "base_03", "K5_01", "K5_02", "K13_01", "K17_01"])
def test_break_ladder_finds_the_proven_minimum(test):
    """Dodatkowe ograniczenia drabiny nie mogą wyciąć żadnego optymalnego terminarza.

    Błąd, który ten test wykrywa: zbyt mocne ograniczenie w `_require_exact_breaks` podniosłoby
    "udowodnione" minimum i solver kończyłby z gorszym terminarzem, uznając go za najlepszy.
    """
    data = by_test(test)
    data["scored"] = ["K5"]
    inst = parse_instance(data)
    if inst.legs != 1:
        pytest.skip("drabina dotyczy jednej rundy")
    first = solve(dict(data, scored=[]), lambda r: None, time_limit=5, workers=1)
    if first["status"] != "FEASIBLE":
        pytest.skip("test bez rozwiązania")
    start = [(m["round"], m["home"], m["away"]) for m in first["matches"]]
    proven = search.Best(inst, lambda r: None, start, math.inf)
    search.open_search(inst, QUALITY, proven, lambda: 20.0, 2)
    ladder = search.Best(inst, lambda r: None, start, count_breaks(inst, start))
    bound, optimal = search.break_ladder(inst, ladder, lambda: 20.0, 2, probe=False)
    assert optimal and bound == ladder.value == count_breaks(inst, ladder.matches) == count_breaks(inst, proven.matches)


# ---------------------------------------------------------------- awaria strategii
def test_failing_strategy_does_not_cancel_the_others(monkeypatch):
    """Błąd, który ten test wykrywa: wyjątek w drabinie zostawiał terminarz z kroku 1 (ok. 100 przerw)."""
    data = by_test("L5_01")

    def broken(*args, **kwargs):
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(search, "break_ladder", broken)
    monkeypatch.setattr(search, "LONG_BUDGET_SECONDS", 1.0)
    result = solve(data, lambda r: None, time_limit=6, workers=2)
    assert result["status"] == "FEASIBLE" and result["penalties"]["breaks"] <= 40


# ---------------------------------------------------------------- konflikt w dużej lidze
def test_conflict_in_a_big_league_is_irreducible(monkeypatch):
    """Liga 24 drużyn, 2 rundy, 97 warunków, bez rozwiązania (przypadek z generatora: dense_11_18).

    Błąd, który ten test wykrył: usuwanie warunków po jednym nie mieściło się w 16,5 s i program
    zgłaszał konflikt z 45 warunków, który dało się skrócić. Teraz solver najpierw wskazuje rdzeń
    sprzeczności, a dopiero rdzeń skracamy po jednym warunku. Limit czasu jest tu długi, żeby
    test nie zależał od szybkości komputera; próg 16,5 s pilnuje `test_performance.py`.
    """
    from ortools.sat.python import cp_model

    from terminarz import solver as solver_module
    from terminarz.model import ScheduleModel

    data = json.loads((ROOT / "tests" / "data" / "konflikt_24_druzyny.input.json").read_text(encoding="utf-8"))
    result = solve(data, lambda r: None, time_limit=54, workers=2)
    assert result["status"] == "INFEASIBLE_PROVEN"
    conflict = result["conflict"]
    assert 0 < len(conflict) <= 20
    inst = parse_instance(data)

    def status(ids):
        return search.new_solver(30, 2).solve(ScheduleModel(inst, ids).m)

    assert status(conflict) == cp_model.INFEASIBLE
    for cid in conflict:
        assert status([c for c in conflict if c != cid]) in (cp_model.OPTIMAL, cp_model.FEASIBLE), cid

    # Gdy rdzeń zawiedzie, zostaje dotychczasowa droga: poprawny konflikt, choć może dłuższy.
    def broken(*args, **kwargs):
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(solver_module, "_conflict_core", broken)
    fallback = solve(data, lambda r: None, time_limit=6, workers=2)
    assert fallback["status"] == "INFEASIBLE_PROVEN" and set(fallback["conflict"]) <= set(inst.condition_ids)
    assert status(fallback["conflict"]) == cp_model.INFEASIBLE


def test_eight_team_conflicts_do_not_use_the_core(monkeypatch):
    """Dla 8 drużyn (testy K19/K20 jury) konflikt powstaje dokładnie tak jak dotąd.

    Błąd, który ten test wykryłby: rdzeń sprzeczności daje czasem inny minimalny konflikt niż
    usuwanie po jednym (K20_02: 4 warunki zamiast 3); oba są poprawne, ale na ścieżce, na której
    mamy komplet punktów, nie zmieniamy odpowiedzi.
    """
    from terminarz import solver as solver_module

    def forbidden(*args, **kwargs):
        raise AssertionError("core must not be used for 8 teams")

    monkeypatch.setattr(solver_module, "_conflict_core", forbidden)
    logged = []
    monkeypatch.setattr(solver_module, "log", logged.append)
    result = solve(by_test("K20_02"), lambda r: None, time_limit=8, workers=2)
    assert result["status"] == "INFEASIBLE_PROVEN" and len(result["conflict"]) == 3
    assert not any("core failed" in line for line in logged)


# ---------------------------------------------------------------- cały program z wiersza poleceń
def cli(tmp_path: Path, data, *options: str) -> tuple[dict, subprocess.CompletedProcess]:
    inp, out = tmp_path / "data.json", tmp_path / "out" / "result.json"
    if isinstance(data, bytes):
        inp.write_bytes(data)
    else:
        inp.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    proc = subprocess.run([sys.executable, "-m", "terminarz.cli", "--input", str(inp), "--output", str(out),
                           *options], cwd=ROOT / "src", capture_output=True, text=True, timeout=120)
    return json.loads(out.read_text(encoding="utf-8")), proc


def test_cli_writes_one_clean_result_file(tmp_path):
    result, proc = cli(tmp_path, by_test("base_01"))
    assert proc.returncode == 0 and result["status"] == "FEASIBLE" and len(result["matches"]) == 28
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["result.json"], "plik tymczasowy nie może zostać"
    # Błąd, który to wykrywa: plik tymczasowy ma prawa 0600 i wynik zapisany przez UID 10000
    # w kontenerze był nieczytelny dla jury na zewnątrz.
    assert (tmp_path / "out" / "result.json").stat().st_mode & 0o044 == 0o044
    assert "first answer written after" in proc.stderr and "final status: FEASIBLE" in proc.stderr


def test_cli_reports_infeasibility_with_conflict(tmp_path):
    result, _ = cli(tmp_path, by_test("base_05"))
    assert result["status"] == "INFEASIBLE_PROVEN" and result["conflict"]


def test_cli_rejects_odd_league_without_byes(tmp_path):
    data = by_test("base_01")
    data["teams"] = data["teams"][:7]
    data.pop("tv_picks", None), data.pop("security_pairs", None)
    result, _ = cli(tmp_path, data)
    assert result["status"] == "INVALID_INPUT" and "H1" in result["reason"]


def test_cli_names_the_broken_field(tmp_path):
    data = by_test("base_01")
    data["tv_picks"][0]["round"] = 99
    result, _ = cli(tmp_path, data)
    assert result["status"] == "INVALID_INPUT" and data["tv_picks"][0]["id"] in result["reason"]


def test_cli_answers_unknown_for_unreadable_input(tmp_path):
    result, proc = cli(tmp_path, "{ this is not json")
    assert result["status"] == "UNKNOWN" and proc.returncode != 0


def test_cli_extra_rules_option(tmp_path):
    result, _ = cli(tmp_path, by_test("base_05"), "--rules", "K21")
    assert result["repair"]["remove"]


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
def test_cli_reads_input_saved_with_a_byte_order_mark(tmp_path, encoding):
    """Błąd, który ten test wykrył: plik zapisany z BOM (np. z Notatnika albo PowerShella) kończył się
    odpowiedzią UNKNOWN, choć dane były poprawne."""
    data = by_test("base_01")
    data["teams"][0] = renamed = "Śląsk Wrocław"
    text = json.dumps(data, ensure_ascii=False).replace(json.dumps(by_test("base_01")["teams"][0]), f'"{renamed}"')
    result, _ = cli(tmp_path, text.encode(encoding))
    assert result["status"] == "FEASIBLE"
    assert any(renamed in (m["home"], m["away"]) for m in result["matches"])
