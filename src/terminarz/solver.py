"""Przebieg rozwiązywania jednego testu.

1. Model samych warunków twardych: terminarz albo dowód sprzeczności.
2. Jest terminarz: poprawianie go według celu testu (moduł search) - jak najmniej zmian
   względem poprzedniego terminarza (zmiana w sezonie) albo warunki miękkie, jak
   najmniej przerw i życzenia klubów (gdy test ocenia jakość).
3. Sprzeczność: nieredukowalny zbiór warunków (pole `conflict`) metodą usuwania,
   a na życzenie także propozycja naprawy (K21).

Reguły dodatkowe katalogu działają tylko wtedy, gdy test o nie prosi (kod w `scored`
albo w `rules`): warianty terminarza (K30), godziny meczów (K29), obsada sędziów
(K27, K28), zmiany operatora w trakcie sezonu (K26) i rozszerzenie spoza katalogu:
wyjazdy w środku tygodnia (X1, moduł travel).

Każdy lepszy wynik trafia od razu do `publish`, więc po przerwaniu programu zostaje
najlepsza dotychczasowa odpowiedź. `INFEASIBLE_PROVEN` zgłaszamy wyłącznie wtedy,
gdy solver udowodnił sprzeczność modelu warunków twardych.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from ortools.sat.python import cp_model

from . import officials, travel, v5
from .check import check_schedule, conflict_ids
from .instance import (STAGE_TWO_CODES, Condition, Instance, InvalidInput, Match, Unsupported,
                       parse_instance)
from .model import REPAIR, ScheduleModel
from .search import FOUND, Publish, feasible_result, improve, log, new_solver, variants

# Jaką część czasu zostawiamy na dodatkowe warianty terminarza, gdy test o nie prosi (K30).
VARIANTS_SHARE = 0.35
# Warunki, które wolno usunąć w propozycji naprawy (K21).
REPAIRABLE_KINDS = ("tv_picks", "security_pairs")
# Od ilu drużyn konflikt zwężamy najpierw rdzeniem sprzeczności. Dla 8 drużyn (testy K19/K20 jury)
# usuwanie po jednym warunku trwa ułamek sekundy i zostaje bez zmian.
CORE_ABOVE_TEAMS = 8
# Czas zostawiany na obsadę sędziów po ułożeniu terminarza (K27, K28).
REFEREE_SECONDS = 3.0

DEFAULT_WORKERS = 2  # tyle rdzeni daje jury; więcej przez --workers albo TERMINARZ_WORKERS


def default_time_limit(inst: Instance) -> float:
    """Budżet czasu w sekundach, liczony od startu programu, z zapasem na zapis wyniku.

    Limity jury: 20 s dla warunków etapu 2 (K3, K4, K23), 10 s dla 8 drużyn, 60 s dla reszty.
    """
    if any(c in inst.scored for c in STAGE_TWO_CODES):
        return 16.5
    return 8.0 if inst.n <= 8 else 54.0


def _valid_start(inst: Instance, matches: list[Match]) -> bool:
    """Sprawdź też warunki modelu spoza standardowego katalogu sprawdzacza."""
    if check_schedule(inst, matches, mirror=not inst.free_season):
        return False
    if inst.in_season:
        played = {m for m in inst.previous if m[0] <= inst.played_rounds}
        if played != {m for m in matches if m[0] <= inst.played_rounds}:
            return False
    home = {(r, h) for r, h, _ in matches}
    for r, names, limit in inst.host_limits:
        if sum((r, t) in home for t in names) > limit:
            return False
    if inst.travel and inst.travel.max_km is not None:
        for r, h, a in matches:
            if r in inst.travel.midweek and inst.travel.trip(h, a) > inst.travel.max_km:
                return False
    return True


def solve(raw: Any, publish: Publish, *, time_limit: float | None = None,
          workers: int = DEFAULT_WORKERS, started: float | None = None,
          rules: tuple[str, ...] = (), start: list[Match] | None = None) -> dict:
    """Rozwiązuje test `raw` (dane z pliku JSON). Zwraca ostatni opublikowany wynik.

    `started`: chwila startu programu (time.monotonic()); budżet czasu liczymy od niej.
    `rules`: kody reguł katalogu, które mają obowiązywać dodatkowo, jakby były w `scored`.
    `start`: znany terminarz jako punkt startowy (np. wynik wcześniejszego uruchomienia);
    jeśli spełnia warunki, poprawianie zaczyna się od niego, w przeciwnym razie jest tylko podpowiedzią.
    """
    t0 = time.monotonic() if started is None else started
    last: dict = {}

    def out(result: dict) -> dict:
        nonlocal last
        last = result
        publish(result)
        return result

    try:
        inst = parse_instance(raw, tuple(rules))
    except InvalidInput as e:
        return out({"status": "INVALID_INPUT", "reason": str(e)})
    except Unsupported as e:
        return out({"status": "UNKNOWN", "reason": str(e)})

    budget = default_time_limit(inst) if time_limit is None else time_limit
    deadline = t0 + budget

    def left() -> float:
        return deadline - time.monotonic()

    # Dane reguł dodatkowych czytamy ostrożnie: błąd wyłącza tylko swoją regułę.
    want_times = want_referees = False
    try:
        want_times = "K29" in inst.scored and officials.parse_kickoff_data(inst) is not None
        if want_times:
            inst.host_limits = officials.host_limits(inst)
    except Exception as e:
        want_times, inst.host_limits = False, []
        inst.notes.append(f"kickoff data ignored: {type(e).__name__}: {e}")
    try:
        want_referees = (any(c in inst.scored for c in ("K27", "K28"))
                         and officials.parse_referee_data(inst) is not None)
    except Exception as e:
        inst.notes.append(f"referee data ignored: {type(e).__name__}: {e}")
    try:
        if travel.CODE in inst.scored:  # rozszerzenie spoza katalogu: wyjazdy w środku tygodnia
            inst.travel = travel.parse(inst)
    except Exception as e:
        inst.travel = None
        inst.notes.append(f"travel data ignored: {type(e).__name__}: {e}")
    for note in inst.notes:
        log(f"input note: {note}")
    if inst.change is not None:  # K26
        if inst.change["type"] == "swap_rounds":
            return out(_swap_rounds(inst))
        # Przełożenie meczu to nowy wymóg "ta para gra w tej kolejce"; resztę terminarza
        # poprawiamy tak, żeby zmian było jak najmniej. W razie sprzeczności ma kod K26.
        inst.conditions.append(Condition(id="K26", kind="tv_picks", data={
            "round": inst.change["round"], "teams": inst.change["teams"], "home": None}))

    # 1. warunki twarde
    if start and _valid_start(inst, start):
        status, matches = cp_model.FEASIBLE, start
        log("hard constraints: starting schedule verified")
    else:
        sm = ScheduleModel(inst)
        if inst.in_season:
            sm.add_hint(inst.previous)  # najbliżej poprzedniego terminarza
        elif start:
            try:
                sm.add_hint(start)
            except (KeyError, TypeError, ValueError) as e:  # terminarz z innych danych: pomijamy
                log(f"start schedule ignored ({type(e).__name__}: {e})")
        s = new_solver(left(), workers)
        status = s.solve(sm.m)
        log(f"hard constraints: {s.status_name(status)} after {time.monotonic() - t0:.2f} s "
            f"({inst.n} teams, {inst.legs} leg(s), {len(inst.conditions)} conditions)")
        if status in FOUND:
            matches = sm.decode(s.boolean_value)

    if status in FOUND:
        out(feasible_result(inst, matches))
        want_variants = "K30" in inst.scored
        reserve = (VARIANTS_SHARE * left() if want_variants else 0.0) + (REFEREE_SECONDS if want_referees else 0.0)
        try:
            improve(inst, matches, out, lambda: left() - reserve, workers)
        except Exception as e:  # zostaje najlepszy terminarz zapisany do tej pory
            log(f"improvement failed ({type(e).__name__}: {e}); keeping the last schedule")
        if want_variants:
            try:
                best = [(m["round"], m["home"], m["away"]) for m in last["matches"]]
                found = variants(inst, best, left, workers)
                out({**last, "variants": [feasible_result(inst, v)["matches"] for v in found]})
            except Exception as e:
                log(f"variants failed ({type(e).__name__}: {e}); keeping the schedule without them")
        if want_times or want_referees:
            try:
                out(_with_officials(inst, last, want_times, want_referees, max(0.5, left()), workers))
            except Exception as e:
                log(f"kickoff/referee assignment failed ({type(e).__name__}: {e})")
        return last

    if status == cp_model.INFEASIBLE:
        out({"status": "INFEASIBLE_PROVEN"})
        try:
            conflict, irreducible = _minimal_conflict(inst, left, workers)
            # Reguły dodatkowe bez identyfikatora biorą udział w każdej sprzeczności, w której są włączone.
            conflict += (["K29"] if inst.host_limits else []) + (
                [travel.CODE] if inst.travel is not None and inst.travel.max_km is not None else [])
            log(f"conflict {conflict} ({'irreducible' if irreducible else 'not fully reduced'})")
            out({"status": "INFEASIBLE_PROVEN", "conflict": conflict})
        except Exception as e:  # zostaje sam status
            log(f"conflict extraction failed ({type(e).__name__}: {e})")
        if "K21" in inst.scored:
            try:
                repair = _repair(inst, left, workers)
                if repair is not None:
                    out({**last, "repair": repair})
            except Exception as e:  # zostaje status i konflikt
                log(f"repair failed ({type(e).__name__}: {e})")
        return last

    return out({"status": "UNKNOWN", "reason": f"solver status {s.status_name(status)} within {budget:g} s"})


def _minimal_conflict(inst: Instance, left: Callable[[], float], workers: int) -> tuple[list[str], bool]:
    """Nieredukowalny zbiór warunków, które razem z regułami ligi się wykluczają.

    W większych ligach zaczynamy od rdzenia sprzeczności (`_conflict_core`). Potem usuwamy
    warunki po kolei: warunek wypada ze zbioru tylko wtedy, gdy reszta jest nadal udowodnioną
    sprzecznością. Wynik nierozstrzygnięty (limit czasu) zostawia
    warunek w zbiorze - wtedy zbiór jest poprawnym konfliktem, ale może nie być
    nieredukowalny (drugi element wyniku to False).
    """
    keep = list(inst.condition_ids)
    if inst.n > CORE_ABOVE_TEAMS and left() > 1.0:
        try:
            keep = _conflict_core(inst, keep, left, workers)
        except Exception as e:  # zostaje pełna lista warunków, jak bez tego kroku
            log(f"conflict core failed ({type(e).__name__}: {e}); reducing all conditions")
    irreducible = True
    for cid in list(keep):
        if left() <= 0.05:
            irreducible = False
            break
        trial = [c for c in keep if c != cid]
        s = new_solver(left(), workers)
        status = s.solve(ScheduleModel(inst, trial).m)
        if status == cp_model.INFEASIBLE:
            keep = trial
        elif status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            irreducible = False
    return keep, irreducible


def _conflict_core(inst: Instance, ids: list[str], left: Callable[[], float], workers: int) -> list[str]:
    """Mniejszy zbiór warunków, który nadal jest sprzeczny (jeszcze niekoniecznie nieredukowalny).

    Usuwanie po jednym warunku wymaga tylu rozwiązań modelu, ile jest warunków; w dużej lidze
    z kilkudziesięcioma warunkami to więcej niż limit czasu. Dlatego najpierw jedno rozwiązanie
    z warunkami jako założeniami: solver sam wskazuje, których użył w dowodzie sprzeczności
    (zwykle kilkanaście z kilkudziesięciu). Wskazany zbiór sprawdzamy jeszcze zwykłym modelem;
    przy jakiejkolwiek wątpliwości wraca pełna lista.
    """
    sm = ScheduleModel(inst, ids, removable=ids)
    sm.m.add_assumptions([sm.keep[cid] for cid in ids])
    # CP-SAT 9.15 z kilkoma pracownikami zwraca wszystkie założenia.
    # Tylko ta próba potrzebuje małego rdzenia. Weryfikacja zachowuje liczbę pracowników.
    s = new_solver(left() / 3, 1 if v5.CORE_ONE_WORKER else workers)
    if s.solve(sm.m) != cp_model.INFEASIBLE:
        return ids
    named = {var.index: cid for cid, var in sm.keep.items()}
    used = {named[i] for i in s.sufficient_assumptions_for_infeasibility()}
    core = [cid for cid in ids if cid in used]
    if len(core) == len(ids):
        return ids
    s = new_solver(left() / 3, workers)
    if s.solve(ScheduleModel(inst, core).m) != cp_model.INFEASIBLE:
        return ids
    log(f"conflict core: {len(core)} of {len(ids)} conditions")
    return core


def _repair(inst: Instance, left: Callable[[], float], workers: int) -> dict | None:
    """K21: najmniej wyborów telewizji i par bezpieczeństwa do usunięcia, żeby terminarz istniał.

    Zwraca {"remove": [...], "matches": [...]} albo None, gdy nie zdążyliśmy albo gdy
    sprzeczność zostaje nawet po usunięciu wszystkich takich warunków. Bez dowodu optymalności
    (limit czasu) wynik jest poprawną naprawą, ale liczba usuniętych warunków może nie być najmniejsza.
    """
    removable = [c.id for c in inst.conditions if c.kind in REPAIRABLE_KINDS]
    if not removable or left() <= 0.3:
        return None
    sm = ScheduleModel(inst, objective=REPAIR, removable=removable)
    s = new_solver(left(), workers)
    status = s.solve(sm.m)
    log(f"repair: {s.status_name(status)} ({s.wall_time:.1f} s)")
    if status not in FOUND:
        return None
    remove = sm.removed(s.boolean_value)
    log(f"repair: remove {remove}" + ("" if status == cp_model.OPTIMAL else " (not proven minimal)"))
    return {"remove": remove, "matches": feasible_result(inst, sm.decode(s.boolean_value))["matches"],
            "minimal": status == cp_model.OPTIMAL}


def _swap_rounds(inst: Instance) -> dict:
    """K26: zamiana dwóch kolejek poprzedniego terminarza z wykryciem konfliktów.

    Zamianę wykonujemy dosłownie i sprawdzamy wynik niezależnym sprawdzaczem (moduł check).
    Poprawny terminarz wraca jako FEASIBLE; w przeciwnym razie odpowiedź to INFEASIBLE_PROVEN
    z polem `conflict` (identyfikatory i kody naruszonych reguł) i opisem w `reason`:
    tej zmiany nie da się wprowadzić bez złamania reguł.
    """
    a, b = inst.change["rounds"]
    swap = {a: b, b: a}
    matches: list[Match] = sorted((swap.get(r, r), h, g) for r, h, g in inst.previous)
    violations = check_schedule(inst, matches, mirror=False)
    if not violations:
        log(f"rounds {a} and {b} swapped without conflicts")
        return feasible_result(inst, matches)
    log(f"swapping rounds {a} and {b} breaks {len(violations)} rule(s)")
    return {"status": "INFEASIBLE_PROVEN", "conflict": conflict_ids(violations),
            "reason": f"swapping rounds {a} and {b}: " + "; ".join(str(v) for v in violations[:10])}


def _with_officials(inst: Instance, result: dict, want_times: bool, want_referees: bool,
                    seconds: float, workers: int) -> dict:
    """Dopisuje do meczów godziny (K29) i sędziów (K27, K28); terminarza już nie zmienia."""
    matches: list[Match] = [(m["round"], m["home"], m["away"]) for m in result["matches"]]
    rows = [dict(m) for m in result["matches"]]
    penalties = dict(result.get("penalties") or {})
    if want_times:
        times = officials.assign_kickoffs(inst, matches)
        if times is None:
            log("kickoff times: no valid assignment for this schedule")
            penalties["kickoffs"] = "no valid assignment"
        else:
            for row, key in zip(rows, matches):
                row["kickoff"] = times[key]
    if want_referees:
        assignment = officials.assign_referees(inst, matches, time_limit=seconds, workers=workers)
        if assignment is None:
            reason = officials.referee_conflict(inst, matches)
            log(f"referees: no valid assignment ({reason})")
            penalties["referees"] = reason or "no valid assignment"
        else:
            for row, key in zip(rows, matches):
                row["referee"] = assignment.referees[key]
            penalties["referee_spread"] = assignment.spread
            penalties["referee_repeats"] = assignment.repeats
            log(f"referees: assigned, spread {assignment.spread}, repeats {assignment.repeats}")
    return {**result, "matches": rows, "penalties": penalties}
