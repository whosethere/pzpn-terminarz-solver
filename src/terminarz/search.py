"""Poprawianie znalezionego terminarza w czasie, który został do limitu.

Trzy strategie, wybierane w `improve` według tego, co ocenia test:

* `open_search` - zwykła optymalizacja CP-SAT z terminarzem startowym jako podpowiedzią;
  działa zawsze (warunki miękkie, przerwy, życzenia, zmiany w sezonie),
* `break_ladder` - najmniej przerw w jednej rundzie: po kolei pytamy o terminarz
  z dokładnie N-2, N, N+2, ... przerwami; ustalona liczba pozwala użyć mocnych ograniczeń
  (`ScheduleModel._require_exact_breaks`), więc szczebel blisko minimum to sekundy, a nie
  minuta. Przy krótkim limicie czasu szczeble są tylko szybkimi próbami,
* `round_repair` - zmiana w sezonie: najmniej zmian ma zwykle terminarz, który rusza tylko
  kilka kolejek. Zaczynamy od kolejek, których dotyczą nowe warunki; potem pełny model
  z limitem liczby zmienianych kolejek sam wybiera, które otworzyć, a mały model
  (pozostałe kolejki zamrożone) doprowadza każdą poprawę do końca.

Każdy lepszy terminarz jest od razu publikowany (zapisywany do pliku wyniku), więc
przerwanie programu po limicie czasu zostawia najlepszy dotąd wynik.
"""
from __future__ import annotations

import math
import os
import sys
import time
from collections.abc import Callable

from ortools.sat.python import cp_model

from .inseason import changed_rounds, touched_rounds
from .instance import Instance, Match
from .model import CHANGES, QUALITY, ScheduleModel, count_breaks, count_changes, unmet_wishes
from .travel import midweek_km

Publish = Callable[[dict], None]
Clock = Callable[[], float]  # ile sekund zostało

FOUND = (cp_model.OPTIMAL, cp_model.FEASIBLE)


def _share(name: str, default: float) -> float:
    """Udział czasu dla strategii; zmienna środowiskowa pozwala stroić bez zmiany kodu."""
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


# Najmniej przerw przy długim limicie (60 s): krótka zwykła optymalizacja szybko daje przyzwoity
# terminarz, potem drabina; szczebel może zająć większość pozostałego czasu, bo trafienie
# w minimum jest warte więcej niż dalsza zwykła optymalizacja.
LONG_BUDGET_SECONDS = 30.0
BURST_SHARE = _share("TERMINARZ_BURST_SHARE", 0.10)
LADDER_STEP_SHARE = _share("TERMINARZ_LADDER_STEP_SHARE", 0.6)
# Krótki limit (20 s): szczebel to tylko szybka próba; pierwszy nierozstrzygnięty kończy drabinę.
LADDER_PROBE_SECONDS = _share("TERMINARZ_LADDER_PROBE_SECONDS", 1.0)
LADDER_MIN_TEAMS = 12    # mniejsze ligi zwykła optymalizacja rozwiązuje do końca w ułamku sekundy
# Zmiana w sezonie (`round_repair`): limity czasu kolejnych kroków naprawy.
REPAIR_START_SECONDS = 3.0  # mały model w samych kolejkach, których dotyczą nowe warunki
REPAIR_STEP_SECONDS = 2.0   # jeden krok pełnego modelu z limitem liczby zmienianych kolejek
REPAIR_CLOSE_SECONDS = 1.5  # mały model w kolejkach najlepszej naprawy, po każdej poprawie


def log(msg: str) -> None:
    print(f"[terminarz] {msg}", file=sys.stderr, flush=True)


def new_solver(seconds: float, workers: int) -> cp_model.CpSolver:
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = max(0.05, seconds)
    s.parameters.num_workers = workers
    return s


def objective_for(inst: Instance) -> str | None:
    """Cel poprawiania terminarza w tym teście (None: wystarczy dowolny poprawny)."""
    if inst.in_season:
        return CHANGES
    return QUALITY if inst.wants_quality else None


def feasible_result(inst: Instance, matches: list[Match]) -> dict:
    penalties: dict = {"breaks": count_breaks(inst, matches)}
    if inst.in_season:
        penalties["changes"] = count_changes(inst, matches)
    if inst.wishes_scored:
        penalties["unmet_wishes"] = unmet_wishes(inst, matches)
    if inst.travel is not None:
        penalties["midweek_km"] = midweek_km(inst.travel, matches)
    return {
        "status": "FEASIBLE",
        "matches": [{"round": r, "home": h, "away": a} for r, h, a in matches],
        "penalties": penalties,
    }


class Best:
    """Najlepszy dotąd terminarz; lepszy od razu trafia do pliku wyniku."""

    def __init__(self, inst: Instance, publish: Publish, matches: list[Match], value: float):
        self.inst, self.publish = inst, publish
        self.matches, self.value = matches, value

    def offer(self, matches: list[Match], value: float, source: str) -> bool:
        if value >= self.value:
            return False
        self.matches, self.value = matches, value
        inst = self.inst
        log(f"better schedule ({source}): {count_breaks(inst, matches)} breaks"
            + (f", {count_changes(inst, matches)} changed matches" if inst.in_season else "")
            + (f", {len(unmet_wishes(inst, matches))} unmet wishes" if inst.wishes_scored else "")
            + (f", {midweek_km(inst.travel, matches)} km midweek" if inst.travel is not None else ""))
        self.publish(feasible_result(inst, matches))
        return True


class _Offer(cp_model.CpSolverSolutionCallback):
    """Przekazuje kolejne rozwiązania solvera do `Best`."""

    def __init__(self, sm: ScheduleModel, best: Best, source: str, value: Callable | None = None):
        super().__init__()
        self.sm, self.best, self.source, self.value = sm, best, source, value

    def on_solution_callback(self) -> None:
        matches = self.sm.decode(self.boolean_value)
        value = self.objective_value if self.value is None else self.value(matches)
        self.best.offer(matches, value, self.source)


def _guarded(name: str, strategy: Callable, *args, fallback=None):
    """Błąd jednej strategii nie może odebrać czasu następnym: logujemy go i idziemy dalej."""
    try:
        return strategy(*args)
    except Exception as e:
        log(f"{name} failed ({type(e).__name__}: {e}); continuing with the best schedule so far")
        return fallback


def improve(inst: Instance, start: list[Match], publish: Publish, left: Clock, workers: int) -> None:
    """Poprawia terminarz `start` według celu testu, dopóki jest czas."""
    objective = objective_for(inst)
    if objective is None:
        return
    if objective == CHANGES and inst.withdrawn and "K25" in inst.scored:
        # Najpierw jak najmniej kolejek, potem zmian: wartością jest cel modelu, nie sama liczba zmian.
        open_search(inst, CHANGES, Best(inst, publish, start, math.inf), left, workers)
    elif objective == CHANGES:
        best = Best(inst, publish, start, count_changes(inst, start))
        _guarded("round repair", round_repair, inst, best, left, workers)
        if best.value > 0:
            open_search(inst, CHANGES, best, left, workers)
    elif _ladder_applies(inst):
        best = Best(inst, publish, start, count_breaks(inst, start))
        long_budget = left() > LONG_BUDGET_SECONDS
        if long_budget:
            burst_end = time.monotonic() + BURST_SHARE * left()
            _guarded("first optimisation", open_search, inst, QUALITY, best,
                     lambda: burst_end - time.monotonic(), workers)
        bound, optimal = _guarded("break ladder", break_ladder, inst, best, left, workers, not long_budget,
                                  fallback=(None, False))
        if not optimal:
            open_search(inst, QUALITY, best, left, workers, lower_bound=bound)
    else:
        open_search(inst, QUALITY, Best(inst, publish, start, math.inf), left, workers)


# ---------------------------------------------------------------- zwykła optymalizacja
def open_search(inst: Instance, objective: str, best: Best, left: Clock, workers: int,
                lower_bound: int | None = None) -> None:
    if left() <= 0.2:
        return
    sm = ScheduleModel(inst, objective=objective)
    sm.add_hint(best.matches)
    if lower_bound is not None:
        sm.require_breaks_at_least(lower_bound)
    s = new_solver(left(), workers)
    status = s.solve(sm.m, _Offer(sm, best, "optimisation"))
    if status == cp_model.INFEASIBLE:
        # Model celu ma te same warunki twarde co krok 1 i punkt startowy z kroku 1, więc
        # sprzeczność tutaj oznacza błąd w dodatkowych ograniczeniach, a nie brak terminarza.
        log("optimisation model is infeasible although a schedule exists: this is a bug; "
            "keeping the best schedule so far")
        return
    if status in FOUND:
        log(f"optimisation: {s.status_name(status)}, objective {s.objective_value:g}, "
            f"bound {s.best_objective_bound:g}")
    else:
        log(f"optimisation: {s.status_name(status)} (no better schedule in the time left)")


# ---------------------------------------------------------------- drabina przerw
def _ladder_applies(inst: Instance) -> bool:
    return (LADDER_STEP_SHARE > 0 and inst.breaks_scored and inst.legs == 1 and not inst.has_byes
            and not inst.free_season and inst.n >= LADDER_MIN_TEAMS and not inst.soft_codes
            and not inst.wishes_scored and inst.travel is None)


def break_ladder(inst: Instance, best: Best, left: Clock, workers: int, probe: bool) -> tuple[int, bool]:
    """Szuka terminarza z N-2, N, N+2, ... przerwami (liczba przerw jest zawsze parzysta).

    Zwraca (udowodnione dolne ograniczenie liczby przerw, czy najlepszy terminarz jest
    udowodnionym minimum). Drabina kończy się na pierwszym znalezionym terminarzu (to minimum,
    bo niższe szczeble są udowodnione jako niemożliwe) albo na pierwszym szczeblu, którego
    nie udało się rozstrzygnąć w jego czasie - wtedy resztę czasu dostaje zwykła optymalizacja.
    `probe`: szczeble są tylko krótkimi próbami (krótki limit czasu testu).
    """
    target = inst.n - 2
    while target < best.value:
        if left() < 0.5:
            return target, False
        sm = ScheduleModel(inst, objective=QUALITY, exact_breaks=target)
        cap = LADDER_PROBE_SECONDS if probe else LADDER_STEP_SHARE * left()
        s = new_solver(min(cap, left()), workers)
        status = s.solve(sm.m)
        log(f"ladder: exactly {target} breaks -> {s.status_name(status)} ({s.wall_time:.1f} s)")
        if status in FOUND:
            best.offer(sm.decode(s.boolean_value), target, "ladder")
            return target, True
        if status != cp_model.INFEASIBLE:
            return target, False
        target += 2
    return target, True  # wszystko poniżej najlepszego terminarza jest niemożliwe


# ---------------------------------------------------------------- naprawa lokalna (K22, K23)
def _small_repair(inst: Instance, best: Best, rounds: set[int], seconds: float, workers: int,
                  source: str) -> int:
    """Mały model: zmienić wolno tylko `rounds`, a zmian ma być mniej niż w najlepszej naprawie."""
    sm = ScheduleModel(inst, objective=CHANGES, free_rounds=rounds)
    sm.require_fewer_changes(int(best.value))
    sm.add_hint(best.matches)
    s = new_solver(seconds, workers)
    status = s.solve(sm.m, _Offer(sm, best, source, lambda ms: count_changes(inst, ms)))
    log(f"{source} in rounds {sorted(rounds)}: {s.status_name(status)} ({s.wall_time:.1f} s)")
    return status


def round_repair(inst: Instance, best: Best, left: Clock, workers: int) -> None:
    """Naprawa terminarza w sezonie przez wybór kolejek, które wolno zmienić.

    1. Mały model w samych kolejkach, w których poprzedni terminarz łamie nowe warunki
       (po wycofaniu drużyny także bez nich: "skreślić jej mecze i nic więcej" bywa gotową
       naprawą).
    2. Pełny model, w którym zmienić wolno najwyżej `cap` kolejek, a które - wybiera solver.
       Bez poprawy limit rośnie o jedną kolejkę.
    3. Po każdej poprawie mały model w kolejkach tej poprawy: pełny model dobrze wybiera
       kolejki, ale w limicie czasu rzadko układa je najlepiej, a mały robi to w ułamku sekundy.

    Sąsiedztwo "kolejki obok wskazanych" okazało się złe: najlepsze naprawy otwierają zwykle
    2-6 kolejek odległych od wskazanych (pomiary: tools/fuzz.py, rodzina k23).
    """
    unplayed = inst.num_rounds - inst.played_rounds
    touched = touched_rounds(inst)
    cap = len(touched)
    if (touched or inst.withdrawn) and cap < unplayed and left() > 0.5:
        status = _small_repair(inst, best, touched, min(REPAIR_START_SECONDS, left()), workers, "local repair")
        if status in (cp_model.OPTIMAL, cp_model.INFEASIBLE):
            cap += 1  # w samych wskazanych kolejkach nic lepszego już nie ma
    while best.value > 0 and cap <= unplayed and left() > 0.4:
        before = best.value
        sm = ScheduleModel(inst, objective=CHANGES)
        sm.limit_changed_rounds(cap)
        sm.require_fewer_changes(int(best.value))
        sm.add_hint(best.matches)
        s = new_solver(min(REPAIR_STEP_SECONDS, left()), workers)
        status = s.solve(sm.m, _Offer(sm, best, f"repair in at most {cap} rounds",
                                      lambda ms: count_changes(inst, ms)))
        log(f"repair in at most {cap} rounds: {s.status_name(status)} ({s.wall_time:.1f} s)")
        if status == cp_model.OPTIMAL or best.value == before:
            cap += 1  # przy tym limicie nic lepszego nie ma albo nie umiemy tego znaleźć
        elif left() > 0.4:
            _small_repair(inst, best, changed_rounds(inst, best.matches),
                          min(REPAIR_CLOSE_SECONDS, left()), workers, "closing repair")


# ---------------------------------------------------------------- warianty terminarza (K30)
def variants(inst: Instance, first: list[Match], left: Clock, workers: int, count: int = 3) -> list[list[Match]]:
    """Kolejne terminarze, z których każde dwa różnią się w co najmniej 10% meczów.

    Pierwszy to terminarz główny; następne szukamy z tym samym celem co on, ale z wymogiem
    różnicy względem wszystkich wcześniejszych. Zwraca tyle wariantów, ile udało się znaleźć.
    """
    found = [first]
    need = math.ceil(0.1 * len(first))
    while len(found) < count and left() > 0.3:
        sm = ScheduleModel(inst, objective=objective_for(inst))
        for other in found:
            sm.require_difference(other, need)
        s = new_solver(left() / (count - len(found)), workers)
        status = s.solve(sm.m)
        log(f"variant {len(found) + 1}: {s.status_name(status)} ({s.wall_time:.1f} s)")
        if status not in FOUND:
            break
        found.append(sm.decode(s.boolean_value))
    return found
