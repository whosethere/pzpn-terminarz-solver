"""Poprawianie znalezionego terminarza w czasie, który został do limitu.

Strategie wybierane w `improve` według tego, co ocenia test:

* `k3_cascade` - pary spotkań i rosnący limit przerw na drużynę w pierwszej rundzie,
* `try_patterns` - mały model dom/wyjazd, potem przydział terminów meczów,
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
import threading
import time
from collections.abc import Callable

from ortools.sat.python import cp_model

from . import v5, v6
from .check import check_schedule, soft_report
from .inseason import change_minima, changed_rounds, touched_rounds, two_round_bound
from .instance import Instance, Match
from .model import (CHANGES, QUALITY, ScheduleModel, count_breaks, count_changes, quality_value,
                    season_value, unmet_wishes)
from .pairs import PairScheduleModel
from .patterns import FixtureModel, PatternModel, Sides
from .repair_pairs import RepairPairModel, supported as supports_pair_repair
from .travel import midweek_km
from .venues import BreakPlan, analyse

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
L5_PROFILE_SECONDS = _share("TERMINARZ_L5_PROFILE_SECONDS", 4.0)
L5_PATTERNS_SECONDS = _share("TERMINARZ_L5_PATTERNS_SECONDS", 4.0)
K3_PATTERNS_SECONDS = _share("TERMINARZ_K3_PATTERNS_SECONDS", 2.0)
LADDER_MIN_TEAMS = 12    # mniejsze ligi zwykła optymalizacja rozwiązuje do końca w ułamku sekundy
# Zmiana w sezonie (`round_repair`): limity czasu kolejnych kroków naprawy.
REPAIR_START_SECONDS = 3.0  # mały model w samych kolejkach, których dotyczą nowe warunki
REPAIR_STEP_SECONDS = 2.0   # jeden krok pełnego modelu z limitem liczby zmienianych kolejek
REPAIR_CLOSE_SECONDS = 1.5  # mały model w kolejkach najlepszej naprawy, po każdej poprawie
K23_FLIPS = _share("TERMINARZ_K23_FLIPS", 1) > 0
K23_BOUNDS = _share("TERMINARZ_K23_BOUNDS", 1) > 0
K23_RESERVE_SECONDS = _share("TERMINARZ_K23_RESERVE_SECONDS", 1.5)
K23_CYCLES = _share("TERMINARZ_K23_CYCLES", 1) > 0
# W K3 zachowujemy czas na model bez limitu niezależnie od ustawienia użytkownika.
K3_CAP_SHARE = min(0.90, max(0.0, _share("TERMINARZ_K3_CAP_SHARE", 0.80)))
K3_NO_LP = _share("TERMINARZ_K3_NO_LP", 1) > 0
K3_EXCEPTIONS = _share("TERMINARZ_K3_EXCEPTIONS", 1) > 0
ADAPTIVE_TIME = _share("TERMINARZ_ADAPTIVE_TIME", 1) > 0
# Dwa dodatkowe warianty K3 niezależne od etapu wyboru wzorców.
K3_PAIRS = _share("TERMINARZ_K3_PAIRS", 0) > 0
K3_PROBE_SECONDS = _share("TERMINARZ_K3_PROBE_SECONDS", 0)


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


def schedule_value(inst: Instance, matches: list[Match]) -> int:
    """Wartość gotowego terminarza w tej samej skali co cel modelu."""
    if inst.in_season:
        before = max(inst.played_rounds, (inst.legs - 1) * inst.rounds_per_leg)
        end = max((r for r, _, _ in matches), default=0)
        return season_value(inst, count_changes(inst, matches), max(0, end - before))
    report = soft_report(inst, matches) if inst.soft_codes else {}
    relaxed = {code: int(bool(report[code])) for code in inst.soft_codes}
    unmet = len(unmet_wishes(inst, matches)) if inst.wishes_scored else 0
    km = midweek_km(inst.travel, matches) if inst.travel else 0
    return quality_value(inst, relaxed, count_breaks(inst, matches), unmet, km)


class Best:
    """Najlepszy dotąd terminarz; lepszy od razu trafia do pliku wyniku."""

    def __init__(self, inst: Instance, publish: Publish, matches: list[Match], value: float | None = None):
        self.inst, self.publish = inst, publish
        self.started = time.monotonic()
        self.matches = matches
        self.value = schedule_value(inst, matches) if value is None else value

    def offer(self, matches: list[Match], value: float, source: str) -> bool:
        if value >= self.value:
            return False
        result = feasible_result(self.inst, matches)
        self.publish(result)
        self.matches, self.value = matches, value
        p = result["penalties"]
        log(f"better schedule ({source}): {p['breaks']} breaks"
            + (f", {p['changes']} changed matches" if "changes" in p else "")
            + (f", {len(p['unmet_wishes'])} unmet wishes" if "unmet_wishes" in p else "")
            + (f", {p['midweek_km']} km midweek" if "midweek_km" in p else "")
            + f", optimisation time {time.monotonic() - self.started:.3f} s")
        return True


class _Offer(cp_model.CpSolverSolutionCallback):
    """Przekazuje kolejne rozwiązania solvera do `Best`."""

    def __init__(self, sm: ScheduleModel, best: Best, source: str, *, floor: int | None = None):
        super().__init__()
        self.sm, self.best, self.source = sm, best, source
        self.floor = floor
        self.progress = (0, 0.0, best.value)

    def on_solution_callback(self) -> None:
        # Zmienne relaxed i used mogą mieć luz w rozwiązaniu pośrednim.
        # Dla prostego celu (K3, L5, K23) odrzucamy gorsze wyniki jeszcze przed dekodowaniem.
        recount = bool(self.sm.relaxed or self.sm.used)
        if not recount and self.objective_value >= self.best.value:
            return
        matches = self.sm.decode(self.boolean_value)
        value = schedule_value(self.sm.inst, matches) if recount else round(self.objective_value)
        if isinstance(self.sm, PairScheduleModel):
            if count_breaks(self.sm.inst, matches) != value or check_schedule(self.sm.inst, matches):
                raise ValueError(f"{self.source}: inconsistent schedule or break count")
        elif isinstance(self.sm, RepairPairModel):
            if count_changes(self.sm.inst, matches) != value or check_schedule(self.sm.inst, matches):
                raise ValueError(f"{self.source}: inconsistent schedule or change count")
        if self.best.offer(matches, value, self.source):
            self.progress = (self.progress[0] + 1, time.monotonic(), value)
            if self.floor is not None and value <= self.floor:
                self.stop_search()


def _productive(progress: tuple[int, float, float], now: float, elapsed: float, floor: int) -> bool:
    """Jedna świeża poprawa lub kilka w krótkim czasie uzasadniają dalsze szukanie."""
    count, last, value = progress
    if not count or value <= floor:
        return False
    recent = 0.25 if count < 2 else 0.45
    if value - floor <= 2:
        recent += 0.15
    return now - last <= max(0.15, recent * elapsed)


def _timed_trial(s, callback: _Offer, nominal: float, maximum: float, floor: int) -> int:
    """Po upływie nominalnego czasu zwróć niewykorzystaną rezerwę następnej próbie.

    Timer jedynie zatrzymuje bieżący solver. Wszystkie zapisy są nadal w _Offer,
    a niezależny limit CP-SAT nigdy nie wychodzi poza budżet tej fazy.
    """
    if maximum - nominal < 0.10 or nominal < 0.25:
        return s.solve(callback.sm.m, callback)
    start = time.monotonic()
    extended = False

    def decide() -> None:
        nonlocal extended
        now = time.monotonic()
        extended = _productive(callback.progress, now, now - start, floor)
        if not extended:
            s.stop_search()

    timer = threading.Timer(nominal, decide)
    timer.start()
    try:
        status = s.solve(callback.sm.m, callback)
    finally:
        timer.cancel()
        timer.join()
    log(f"adaptive {callback.source}: {nominal:.2f}/{maximum:.2f} s, "
        f"improvements {callback.progress[0]}, extended {extended}")
    return status


def _guarded(name: str, strategy: Callable, *args, fallback=None, **kwargs):
    """Błąd jednej strategii nie może odebrać czasu następnym: logujemy go i idziemy dalej."""
    try:
        return strategy(*args, **kwargs)
    except Exception as e:
        log(f"{name} failed ({type(e).__name__}: {e}); continuing with the best schedule so far")
        return fallback


def improve(inst: Instance, start: list[Match], publish: Publish, left: Clock, workers: int) -> None:
    """Poprawia terminarz `start` według celu testu, dopóki jest czas."""
    objective = objective_for(inst)
    if objective is None:
        return
    best = Best(inst, publish, start)
    if objective == CHANGES and inst.withdrawn and "K25" in inst.scored:
        open_search(inst, CHANGES, best, left, workers)
    elif objective == CHANGES:
        minima = None
        reserve = 0.0
        if K23_BOUNDS and "K23" in inst.scored and not inst.free_season:
            minima = _guarded("K23 bounds", _repair_minima, inst)
            if minima is not None:
                reserve = max(0.0, min(K23_RESERVE_SECONDS, left() / 5))
                if ADAPTIVE_TIME and best.value - sum(minima.values()) > 2:
                    # Daleko od granicy szansa na szybki dowód jest mniejsza.
                    reserve *= 0.5
                log(f"K23 forced changes: {sum(minima.values())}, by round {minima}")
        floor = sum((minima or {}).values())
        if best.value <= floor:
            return
        optimal = _guarded("round repair", round_repair, inst, best, lambda: left() - reserve,
                           workers, minima)
        if not optimal and best.value > floor:
            open_search(inst, CHANGES, best, left, workers, minima=minima)
    else:
        _improve_quality(inst, best, left, workers)


def _repair_minima(inst: Instance) -> dict[int, int]:
    return change_minima(inst, check_byes=v5.K23_BYE, infer_venues=v5.VENUE_PROPAGATION)


def _improve_quality(inst: Instance, best: Best, left: Clock, workers: int) -> None:
    if (K3_CAP_SHARE > 0 and inst.scored == ["K3"] and not inst.has_byes
            and not inst.in_season and inst.travel is None and inst.n >= 12 and left() > 2):
        floor = (inst.n - 2) * (3 if inst.legs == 2 else 1)
        plan = None
        if inst.n <= 26 and any((v5.BREAK_FLOOR, v5.VENUE_PROPAGATION, v5.K3_BUDGET,
                                  v5.K3_ENDPOINTS, v5.K3_SLOTS, v5.K3_CAPACITY)):
            plan = _guarded("K3 analysis", analyse, inst)
            if plan is not None and plan.floor > best.value:
                log("K3 analysis contradicts the saved schedule, ignoring it")
                plan = None
            if plan is not None:
                floor = plan.floor
                log(f"K3 floor {floor}, fixed venues {sum(map(len, plan.fixed.values()))}")
        if best.value <= floor:
            return
        proven = _guarded("K3 cascade", k3_cascade, inst, best, left, workers, floor, plan)
        if not proven and best.value > floor:
            open_search(inst, QUALITY, best, left, workers)
        return
    bound, hint = None, None
    if (K3_PATTERNS_SECONDS > 0 and inst.scored == ["K3"] and not inst.has_byes
            and 12 <= inst.n <= 26 and left() > 2):
        deadline = time.monotonic() + min(K3_PATTERNS_SECONDS, left() / 5)
        bound, hint = _guarded("K3 patterns", try_patterns, inst, best, workers, deadline,
                               fallback=(None, None))
        if bound is not None and best.value <= bound:
            return
    if _ladder_applies(inst):
        long_budget = left() > LONG_BUDGET_SECONDS
        if v5.BREAK_FLOOR and inst.scored == ["L5"] and inst.n == 16 and not inst.in_season:
            plan = _guarded("L5 analysis", analyse, inst)
            if plan is not None and plan.floor <= best.value:
                bound = plan.floor
                log(f"L5 floor {bound}")
                if best.value == bound:
                    return
        if long_budget and not _early_profile(inst, bound):
            burst_end = time.monotonic() + BURST_SHARE * left()
            _guarded("first optimisation", open_search, inst, QUALITY, best,
                     lambda: burst_end - time.monotonic(), workers)
        bound, optimal = _guarded("break ladder", break_ladder, inst, best, left, workers,
                                  not long_budget, bound, fallback=(bound, False))
        if not optimal:
            open_search(inst, QUALITY, best, left, workers, lower_bound=bound, sides=hint)
    else:
        if (K3_PROBE_SECONDS > 0 and inst.scored == ["K3"] and inst.legs == 2
                and not inst.has_byes and left() > 2):
            deadline = time.monotonic() + min(K3_PROBE_SECONDS, left() / 4)
            _guarded("K3 autumn probe", _try_short_autumn, inst, best, workers, deadline)
        open_search(inst, QUALITY, best, left, workers, lower_bound=bound, sides=hint)


def k3_cascade(inst: Instance, best: Best, left: Clock, workers: int, floor: int,
               plan: BreakPlan | None = None) -> bool:
    """Próby optymalizacji po zapisaniu poprawnego terminarza, zawsze z rezerwą.

    Po szybkim dowodzie braku poprawy czas przechodzi do następnego limitu.
    UNKNOWN też pozwala poluzować limit, ale nie daje żadnej nowej granicy.
    """
    deadline = time.monotonic() + left() * K3_CAP_SHARE
    simple = v6.K3_SINGLE_V3 and inst.legs == 1
    if simple:
        # Zachowujemy granicę V5 do zatrzymania próby. Bez dodatkowych
        # ograniczeń zmieniających kolejność przeszukiwania modelu V3.
        plan = None
        log("K3 strategy: single leg V3")
    exceptions_enabled = K3_EXCEPTIONS and not simple
    adaptive = ADAPTIVE_TIME and not simple
    # Udziały dotyczą czasu, który pozostał w kaskadzie, łącznie z budową modelu.
    steps = [(2, None, 0.75)]
    if exceptions_enabled:
        steps = [(2, None, 0.52), (3, 1, 0.32), (3, 2, 0.38)]
    steps += [(3, None, 0.70), (4, None, 1.0)]
    forced = sum(c.kind == "tv_picks" for c in inst.conditions)
    for cap, exceptions, share in steps:
        now = time.monotonic()
        if best.value <= floor or deadline - now < 0.25:
            break
        target = int(best.value) - 2
        limits = plan.limits(inst, target) if plan is not None and v5.K3_BUDGET else None
        # Tylko gdy *każda* poprawa mieści się w tabelach, można zastąpić
        # resztę kaskady pojedynczą próbą z pełnym budżetem tej fazy.
        covers_all = limits is not None and max(limits.values()) <= 2
        if covers_all:
            cap, exceptions, share = 2, None, 1.0
        elif cap == 2 and v5.K3_SPLIT_TIME and inst.legs == 1:
            share = 0.75
        elif adaptive and cap == 2 and forced >= inst.n // 2:
            share += 0.06
        if plan is not None:
            if max(plan.minimum.values()) > cap:
                continue
            if exceptions is not None and sum(b >= 3 for b in plan.minimum.values()) > exceptions:
                continue
        until = now + share * (deadline - now)
        if until - now < 0.25:
            if not exceptions_enabled:
                break
            continue
        build_start = time.monotonic()
        sm = PairScheduleModel(inst, cap=cap, exceptions=exceptions, plan=plan, limits=limits,
                               use_tables=not simple)
        # Bez pauz każda przerwa dom-dom ma odpowiednik wyjazd-wyjazd.
        sm.m.add(sm.break_cost <= target)
        if plan is not None and floor > (inst.n - 2) * (3 if inst.legs == 2 else 1):
            sm.m.add(sm.break_cost >= floor)
        now = time.monotonic()
        nominal = until - now
        if nominal < 0.05:
            continue
        maximum = nominal + (0.75 * (deadline - until) if adaptive else 0.0)
        s = new_solver(maximum, workers)
        s.parameters.random_seed = cap
        if K3_NO_LP:
            s.parameters.linearization_level = 0
            if workers == 2:
                s.parameters.subsolvers.extend(["no_lp", "quick_restart_no_lp"])
        label = f"K3 cap {cap}"
        if exceptions is not None:
            label += f" exceptions {exceptions}"
        if plan is not None:
            log(f"{label}: target {target}, exhaustive {covers_all}, build {now - build_start:.3f} s, "
                f"forced dates {sm.forced_slots}")
        if sm.table_sizes:
            log(f"{label}: tables {len(sm.table_sizes)}, rows {sum(sm.table_sizes)}")
        callback = _Offer(sm, best, label, floor=floor if v5.BREAK_FLOOR else None)
        trial_start = time.monotonic()
        status = _timed_trial(s, callback, nominal, maximum, floor)
        elapsed = time.monotonic() - trial_start
        log(f"{label}: {s.status_name(status)}, best {best.value:g} ({elapsed:.2f} s)")
        if best.value <= floor or (covers_all and status in (cp_model.INFEASIBLE, cp_model.OPTIMAL)):
            log(f"K3 minimum {best.value:g} proven")
            return True
        if covers_all:
            break  # UNKNOWN lub FEASIBLE zostawia rezerwę na pełny model
        if status == cp_model.MODEL_INVALID or (status == cp_model.FEASIBLE and not exceptions_enabled):
            break
    return best.value <= floor


def try_patterns(inst: Instance, best: Best, workers: int, deadline: float) -> tuple[int | None, Sides | None]:
    """Zwróć udowodnioną granicę K3 i ewentualną podpowiedź do dalszej optymalizacji.

    L5 ma ograniczoną listę wzorców i nie przekazuje granic. UNKNOWN nie uprawnia
    do wykluczenia układu w żadnym z modeli.
    """
    master = PatternModel(inst)
    fixtures = None
    bound = None
    label = inst.scored[0] + " patterns"
    cuts = 0
    while deadline - time.monotonic() > 0.12:
        s = new_solver((deadline - time.monotonic()) * 0.45, workers)
        status = s.solve(master.m)
        log(f"{label}: master {s.status_name(status)}, cuts {cuts} ({s.wall_time:.2f} s)")
        if status not in FOUND:
            break
        if not master.restricted:
            # Wyłącznie dowód z relaksacji. Sam koszt znalezionego wzorca
            # nie jest dolną granicą, dopóki brak dowodu optymalności.
            bound = max(bound or 0, math.floor(s.best_objective_bound))
            if bound >= best.value or s.objective_value >= best.value:
                break
        sides = master.sides(s)
        if deadline - time.monotonic() < 0.05:
            return bound, sides
        if fixtures is None:
            fixtures = FixtureModel(inst)
        fixtures.assume(sides)
        remaining = deadline - time.monotonic()
        if remaining < 0.05:
            return bound, sides
        # Jeden wątek i model bez celu umożliwiają zwrócenie krótkiego rdzenia.
        check = new_solver(remaining, 1)
        status = check.solve(fixtures.m)
        log(f"{label}: fixtures {check.status_name(status)} ({check.wall_time:.2f} s)"
            + (f", bound {bound}" if bound is not None else ""))
        if status in FOUND:
            matches = fixtures.decode(check.boolean_value)
            if check_schedule(inst, matches):
                raise ValueError("invalid fixture assignment")
            best.offer(matches, count_breaks(inst, matches), label)
            break
        if status == cp_model.UNKNOWN:
            return bound, sides
        if status != cp_model.INFEASIBLE:
            break
        master.exclude(fixtures.conflict(check))
        cuts += 1
    return bound, None


# ---------------------------------------------------------------- zwykła optymalizacja
def _try_short_autumn(inst: Instance, best: Best, workers: int, deadline: float) -> None:
    """Próba K3 z limitem dwóch przerw na drużynę jesienią. Pełny model zawsze dostaje resztę czasu."""
    sm = ScheduleModel(inst, objective=QUALITY)
    for t in range(inst.n):
        sm.m.add(sum(sm.breaks[t, r] for r in range(2, sm.L + 1)) <= 2)
    if time.monotonic() >= deadline:
        return
    s = new_solver(deadline - time.monotonic(), workers)
    s.parameters.stop_after_first_solution = True
    status = s.solve(sm.m, _Offer(sm, best, "K3 autumn probe"))
    log(f"K3 autumn probe: {s.status_name(status)} ({s.wall_time:.1f} s)")


def open_search(inst: Instance, objective: str, best: Best, left: Clock, workers: int,
                lower_bound: int | None = None, sides: Sides | None = None,
                minima: dict[int, int] | None = None) -> None:
    if left() <= 0.2:
        return
    if K3_PAIRS and objective == QUALITY and inst.scored == ["K3"] and not inst.has_byes:
        sm = PairScheduleModel(inst)
        log("K3 optimisation: unordered pairs")
    else:
        sm = ScheduleModel(inst, objective=objective)
    if sides is None:
        sm.add_hint(best.matches)
    else:
        for key, bit in sides.items():
            sm.m.add_hint(sm.h[key], bit)
    if lower_bound is not None:
        sm.require_breaks_at_least(lower_bound)
    if minima is not None:
        # Pełny model bez limitu zmienianych kolejek. Dowód braku poprawy
        # potwierdza minimum niezależnie od przebiegu wcześniejszych prób lokalnych.
        sm.require_change_minima(minima)
        sm.require_fewer_changes(int(best.value))
        log(f"K23 unrestricted repair: looking for fewer than {best.value} changes, "
            f"{len(sm.x)} match variables, {len(sm.pair_changed)} pair bounds")
    if left() < 0.05:
        return
    s = new_solver(left(), workers)
    status = s.solve(sm.m, _Offer(sm, best, "optimisation"))
    if status == cp_model.INFEASIBLE:
        if minima is not None:
            log(f"K23 unrestricted repair: minimum {best.value} proven")
            return
        # Model celu ma te same warunki twarde co krok 1 i punkt startowy z kroku 1, więc
        # sprzeczność tutaj oznacza błąd w dodatkowych ograniczeniach, a nie brak terminarza.
        log("optimisation model is infeasible although a schedule exists: this is a bug; "
            "keeping the best schedule so far")
        return
    label = "K23 unrestricted repair" if minima is not None else "optimisation"
    if status in FOUND:
        log(f"{label}: {s.status_name(status)}, objective {s.objective_value:g}, "
            f"bound {s.best_objective_bound:g}")
    else:
        log(f"{label}: {s.status_name(status)} (no better schedule in the time left)")


# ---------------------------------------------------------------- drabina przerw
def _ladder_applies(inst: Instance) -> bool:
    return (LADDER_STEP_SHARE > 0 and inst.breaks_scored and inst.legs == 1 and not inst.has_byes
            and not inst.free_season and inst.n >= LADDER_MIN_TEAMS and not inst.soft_codes
            and not inst.wishes_scored and inst.travel is None)


def _try_l5_profile(inst: Instance, best: Best, workers: int, deadline: float) -> bool:
    sm = ScheduleModel(inst, objective=QUALITY, exact_breaks=16)
    sm.require_l5_profile()
    if time.monotonic() >= deadline:
        return False
    s = new_solver(deadline - time.monotonic(), workers)
    status = s.solve(sm.m)
    log(f"L5 profile 2/12/2: {s.status_name(status)} ({s.wall_time:.1f} s)")
    if status in FOUND:
        return best.offer(sm.decode(s.boolean_value), 16, "L5 profile")
    return False


def _early_profile(inst: Instance, lower_bound: int | None) -> bool:
    return (v5.L5_EARLY and inst.scored == ["L5"] and inst.n == lower_bound == 16
            and L5_PROFILE_SECONDS > 0)


def break_ladder(inst: Instance, best: Best, left: Clock, workers: int, probe: bool,
                 lower_bound: int | None = None) -> tuple[int, bool]:
    """Szuka terminarza z N-2, N, N+2, ... przerwami (liczba przerw jest zawsze parzysta).

    Zwraca (udowodnione dolne ograniczenie liczby przerw, czy najlepszy terminarz jest
    udowodnionym minimum). Drabina kończy się na pierwszym znalezionym terminarzu (to minimum,
    bo niższe szczeble są udowodnione jako niemożliwe) albo na pierwszym szczeblu, którego
    nie udało się rozstrzygnąć w jego czasie - wtedy resztę czasu dostaje zwykła optymalizacja.
    `probe`: szczeble są tylko krótkimi próbami (krótki limit czasu testu).
    """
    target = max(inst.n - 2, lower_bound or 0)
    target += target % 2
    while target < best.value:
        if left() < 0.5:
            return target, False
        cap = min(left(), LADDER_PROBE_SECONDS if probe else LADDER_STEP_SHARE * left())
        deadline = time.monotonic() + cap
        l5 = not probe and target == inst.n == 16 and "L5" in inst.scored and cap >= 1
        early = l5 and _early_profile(inst, lower_bound)
        if early:
            until = min(deadline, time.monotonic() + min(L5_PROFILE_SECONDS, cap / 4))
            if _guarded("L5 profile", _try_l5_profile, inst, best, workers, until):
                return target, True
        hint = None
        if l5 and inst.scored == ["L5"] and L5_PATTERNS_SECONDS > 0:
            until = min(deadline, time.monotonic() + min(L5_PATTERNS_SECONDS, cap / 5))
            _, hint = _guarded("L5 patterns", try_patterns, inst, best, workers, until,
                               fallback=(None, None))
            if best.value == target:
                return target, True
        if l5 and not early and L5_PROFILE_SECONDS > 0:
            # Czas próby wchodzi do budżetu tego szczebla. Tylko sukces rozstrzyga.
            until = min(deadline, time.monotonic() + min(L5_PROFILE_SECONDS, cap / 4))
            if _guarded("L5 profile", _try_l5_profile, inst, best, workers, until):
                return target, True
        sm = ScheduleModel(inst, objective=QUALITY, exact_breaks=target)
        if hint:
            for key, bit in hint.items():
                sm.m.add_hint(sm.h[key], bit)
        seconds = min(deadline - time.monotonic(), left())
        if seconds <= 0:
            return target, False
        s = new_solver(seconds, workers)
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
def _skip_two_rounds(inst: Instance, rounds: set[int], best: Best) -> bool:
    if not K23_CYCLES or len(rounds) != 2:
        return False
    bound = two_round_bound(inst, rounds)
    if bound is None or bound < best.value:
        return False
    reason = "TV/ban conflict" if math.isinf(bound) else f"at least {bound} moves"
    log(f"K23 cycles: skip {sorted(rounds)}, {reason}, best {best.value:g}")
    return True


def _repair_model(inst: Instance, pairs: bool, rounds: set[int] | None = None,
                  allow_flips: bool = False) -> ScheduleModel:
    if not pairs:
        return ScheduleModel(inst, objective=CHANGES, free_rounds=rounds, allow_flips=allow_flips)
    start = time.monotonic()
    sm = RepairPairModel(inst, free_rounds=rounds, allow_flips=allow_flips)
    log(f"K23 pairs: {len(sm.opened)} rounds, {sm.cycles or len(sm.pairs)} pair variables, "
        f"{len(sm.m.proto.variables)} variables total, {sm.eliminated} excluded dates, "
        f"{sm.cycles} cycles, build {time.monotonic() - start:.3f} s")
    return sm


def _small_repair(inst: Instance, best: Best, rounds: set[int], seconds: float, workers: int,
                  source: str, *, allow_flips: bool, minima: dict[int, int], pairs: bool) -> int:
    """Przenosimy mecze w `rounds`. W K23 pozwalamy też odwracać pozostałe przyszłe mecze."""
    if _skip_two_rounds(inst, rounds, best):
        return cp_model.INFEASIBLE  # tylko model ścisłej poprawy w tych kolejkach
    deadline = time.monotonic() + seconds
    sm = _repair_model(inst, pairs, rounds, allow_flips)
    sm.require_change_minima(minima)
    sm.require_fewer_changes(int(best.value))
    sm.add_hint(best.matches)
    remaining = deadline - time.monotonic()
    if pairs and remaining < 0.05:
        return cp_model.UNKNOWN
    s = new_solver(remaining, workers)
    start = time.monotonic()
    status = s.solve(sm.m, _Offer(sm, best, source))
    if pairs and status == cp_model.MODEL_INVALID:
        raise ValueError("invalid local pair repair")
    log(f"{source} in rounds {sorted(rounds)}: {s.status_name(status)} ({time.monotonic() - start:.1f} s)")
    return status


def round_repair(inst: Instance, best: Best, left: Clock, workers: int,
                 minima: dict[int, int] | None = None) -> bool:
    """W razie błędu nowego modelu wracamy do V5 z aktualnym czasem i wynikiem."""
    if v6.use_repair_pairs(inst) and supports_pair_repair(inst):
        proven = _guarded("K23 pairs", _round_repair, inst, best, left, workers, minima, pairs=True)
        if proven is not None:
            return proven
    return _round_repair(inst, best, left, workers, minima, pairs=False)


def _round_repair(inst: Instance, best: Best, left: Clock, workers: int,
                  minima: dict[int, int] | None, *, pairs: bool) -> bool:
    """Naprawa terminarza w sezonie przez wybór kolejek, które wolno zmienić.

    1. Mały model w samych kolejkach, w których poprzedni terminarz łamie nowe warunki
       (po wycofaniu drużyny także bez nich: "skreślić jej mecze i nic więcej" bywa gotową
       naprawą).
    2. Pełny model, w którym zmienić wolno najwyżej `cap` kolejek, a które - wybiera solver.
       Bez poprawy limit rośnie o jedną kolejkę.
    3. Po każdej poprawie mały model w kolejkach tej poprawy: pełny model dobrze wybiera
       kolejki, ale w limicie czasu rzadko układa je najlepiej, a mały robi to w ułamku sekundy.

    W K23 limit obejmuje kolejki ze zmianą par. Gospodarzy można odwracać w całej
    nierozegranej części sezonu. True oznacza, że nie ma już lepszej naprawy.
    """
    minima = minima or {}
    floor = sum(minima.values())
    if best.value <= floor:
        return True
    flips = K23_FLIPS and "K23" in inst.scored and not inst.free_season
    unplayed = inst.num_rounds - inst.played_rounds
    touched = touched_rounds(inst)
    # Pierwsza próba dopuszcza też przenoszenie meczów np. w dniu zamknięcia stadionu.
    # Pełny model może zamiast tej kolejki wybrać inną przy tym samym limicie.
    required = touched_rounds(inst, pairs_only=True) if flips else set()
    cap = len(required) if flips else len(touched)
    if (touched or inst.withdrawn) and len(touched) < unplayed and left() > 0.5:
        status = _small_repair(inst, best, touched, min(REPAIR_START_SECONDS, left()), workers,
                               "local repair", allow_flips=flips, minima=minima, pairs=pairs)
        if status in (cp_model.OPTIMAL, cp_model.INFEASIBLE):
            cap += 1  # w samych wskazanych kolejkach nic lepszego już nie ma
    while best.value > floor and cap <= unplayed and left() > 0.4:
        # Tylko przy dwóch obowiązkowych kolejkach limit 2 ustala je jednoznacznie.
        # Przy większym limicie wolno rozbić cykl przez inną kolejkę.
        if cap == 2 and _skip_two_rounds(inst, required, best):
            cap += 1
            continue
        before = best.value
        sm = _repair_model(inst, pairs)
        sm.require_change_minima(minima)
        sm.limit_changed_rounds(cap, pairs_only=flips)
        sm.require_fewer_changes(int(best.value))
        sm.add_hint(best.matches)
        remaining = left()
        if remaining < 0.05:
            break
        nominal = min(REPAIR_STEP_SECONDS, remaining)
        maximum = min(remaining, 1.5 * nominal) if ADAPTIVE_TIME and "K23" in inst.scored else nominal
        s = new_solver(maximum, workers)
        label = f"repair in at most {cap} rounds" + (" with pair changes" if flips else "")
        start = time.monotonic()
        status = _timed_trial(s, _Offer(sm, best, label), nominal, maximum, floor)
        if pairs and status == cp_model.MODEL_INVALID:
            raise ValueError("invalid capped pair repair")
        detail = "pair model" if pairs else f"{len(sm.x)} match variables"
        log(f"{label}: {s.status_name(status)} ({time.monotonic() - start:.1f} s), "
            f"{detail}, {len(sm.pair_changed)} pair bounds")
        # Bez pauz przestawienie par w kolejce wymaga co najmniej dwóch zmian.
        per_round = 2 if sm.pair_changed and not inst.has_byes else 1
        if (flips and status in (cp_model.OPTIMAL, cp_model.INFEASIBLE)
                and cap >= min(unplayed, (best.value - 1) // per_round)):
            # Po modelu par potwierdzenie zostawiamy pełnej naprawie V5.
            return not pairs or best.value <= floor
        if status == cp_model.OPTIMAL or best.value == before:
            cap += 1  # przy tym limicie nic lepszego nie ma albo nie umiemy tego znaleźć
        elif best.value > floor and left() > 0.4:
            rounds = changed_rounds(inst, best.matches, pairs_only=flips)
            _small_repair(inst, best, rounds, min(REPAIR_CLOSE_SECONDS, left()), workers,
                          "closing repair", allow_flips=flips, minima=minima, pairs=pairs)
    return best.value <= floor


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
