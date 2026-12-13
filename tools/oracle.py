"""Independent reference model ("oracle") for the PZPN league scheduling task.

Written only from the task card and the jury validator in `pakiet/validator`
(never from the production solver), so that the two cannot share a misunderstanding.
Deliberately naive: one boolean per (round, home, away), one loop per rule,
no symmetry breaking, no cuts, no hints. Every schedule returned is re-checked
with the jury's own `hard_violations` before it leaves `solve`.

    uv run python tools/oracle.py --self-test
"""
from __future__ import annotations

import copy
import json
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path

PAKIET = Path(__file__).resolve().parent.parent / "pakiet"
if str(PAKIET) not in sys.path:
    sys.path.insert(0, str(PAKIET))

from ortools.sat.python import cp_model  # noqa: E402
from validator.checks import SOFT_CHECKS, Schedule, hard_violations  # noqa: E402
from validator.instance import HARD_ID_FIELDS, Instance, parse_instance  # noqa: E402
from validator.result import parse_result  # noqa: E402

ID_FIELDS = HARD_ID_FIELDS + ("new_tv_picks",)
Match = tuple[int, str, str]


@dataclass
class Answer:
    """Result of `solve`. `value` is the jury's own count of the minimized quantity."""
    status: str  # "FEASIBLE" | "INFEASIBLE" | "UNKNOWN"
    matches: list[Match] | None = None
    value: int | None = None
    optimal: bool = False


def restrict(raw: dict, only_ids: set[str] | None) -> dict:
    """Copy of `raw` keeping only the id-carrying conditions listed in `only_ids` (None = all)."""
    out = copy.deepcopy(raw)
    if only_ids is not None:
        for name in ID_FIELDS:
            if isinstance(out.get(name), list):
                out[name] = [c for c in out[name] if isinstance(c, dict) and c.get("id") in only_ids]
    return out


def solve(raw: dict, *, only_ids: set[str] | None = None, require_soft: tuple[str, ...] = (),
          minimize: str | None = None, fixed: list[Match] | None = None,
          random_seed: int | None = None, time_limit: float = 30.0, workers: int = 4) -> Answer:
    """Find a schedule for the input dict `raw` (same format as `*.input.json`).

    only_ids      enforce only the id-carrying conditions with these ids (league rules stay)
    require_soft  codes among K6..K10 enforced as hard, with the semantics of validator soft_k*
    minimize      None | "breaks" (Schedule.total_breaks) | "changes" (previous matches not kept)
    fixed         matches (round, home, away) that must be part of the schedule
    random_seed   random-looking schedule: CP-SAT seed + random linear objective (ignored when
                  minimizing); the solver may then use the whole time limit
    """
    full = parse_instance(raw)
    if not full.valid:
        raise ValueError("; ".join(full.problems))
    inst = parse_instance(restrict(raw, only_ids))
    if not inst.valid:
        raise ValueError("; ".join(inst.problems))
    if minimize not in (None, "breaks", "changes"):
        raise ValueError(f"unknown minimize {minimize!r}")
    if minimize == "changes" and not inst.previous:
        raise ValueError("minimize='changes' needs an in-season input with a previous schedule")
    unknown = [c for c in require_soft if c not in SOFT_CHECKS]
    if unknown:
        raise ValueError(f"unknown soft codes {unknown}")

    teams, R, L = inst.teams, inst.num_rounds, inst.rounds_per_leg
    rounds = range(1, R + 1)
    m = cp_model.CpModel()
    x = {(r, h, a): m.new_bool_var(f"x_{r}_{h}_{a}") for r in rounds for h in teams for a in teams if h != a}

    def home(t: str, r: int):
        """Number of matches (0/1) that t hosts in round r."""
        return sum(x[r, t, o] for o in teams if o != t)

    def away(t: str, r: int):
        return sum(x[r, o, t] for o in teams if o != t)

    def meet(a: str, b: str, r: int):
        """1 when a and b play each other in round r, whoever hosts."""
        return x[r, a, b] + x[r, b, a]

    # H2: every team plays once per round; with an odd league exactly one team is idle
    for r in rounds:
        for t in teams:
            if inst.has_byes:
                m.add(home(t, r) + away(t, r) <= 1)
            else:
                m.add(home(t, r) + away(t, r) == 1)
        if inst.has_byes:
            m.add(sum(x[r, h, a] for h in teams for a in teams if h != a) == (inst.n - 1) // 2)

    # H3: 1 leg - every unordered pair once; 2 legs - every ordered pair once
    for i, a in enumerate(teams):
        for b in teams[i + 1:]:
            if inst.legs == 1:
                m.add(sum(meet(a, b, r) for r in rounds) == 1)
            else:
                m.add(sum(x[r, a, b] for r in rounds) == 1)
                m.add(sum(x[r, b, a] for r in rounds) == 1)

    # MIRROR: round r+L is round r with hosts swapped (not in in-season mode)
    if inst.legs == 2 and inst.mode != "in_season":
        for r in range(1, L + 1):
            for h in teams:
                for a in teams:
                    if h != a:
                        m.add(x[r, h, a] == x[r + L, a, h])

    # H4: TV picks (inst.tv_picks already contains new_tv_picks of a K23 input)
    for p in inst.tv_picks:
        a, b = p["teams"]
        if p["home"]:
            m.add(x[p["round"], p["home"], b if p["home"] == a else a] == 1)
        else:
            m.add(meet(a, b, p["round"]) == 1)

    # H5: security pair never both at home
    for sp in inst.security_pairs:
        a, b = sp["teams"]
        for r in rounds:
            m.add(home(a, r) + home(b, r) <= 1)

    # H6: no window of max_streak+1 consecutive rounds all at home or all away (a bye breaks a run)
    w = inst.max_streak + 1
    for t in teams:
        for start in range(1, R - w + 2):
            m.add(sum(home(t, r) for r in range(start, start + w)) <= inst.max_streak)
            m.add(sum(away(t, r) for r in range(start, start + w)) <= inst.max_streak)

    # K13 / K14: home forbidden / required (a bye does not satisfy "required")
    for z in inst.home_forbidden:
        for r in z["rounds"]:
            m.add(home(z["team"], r) == 0)
    for z in inst.home_required:
        for r in z["rounds"]:
            m.add(home(z["team"], r) == 1)

    # K15: forbidden match in given rounds
    for f in inst.forbidden_match:
        for r in f["rounds"]:
            m.add(meet(*f["teams"], r) == 0)

    # K16: every occurrence of the two matches at least min_gap rounds apart
    for sm in inst.separated_matches:
        pa, pb = sm["matches"]
        for r1 in rounds:
            for r2 in rounds:
                if abs(r1 - r2) < sm["min_gap"]:
                    m.add(meet(*pa, r1) + meet(*pb, r2) <= 1)

    # K17: at most max_home hosts of a group per round
    for g in inst.security_groups:
        for r in rounds:
            m.add(sum(home(t, r) for t in g["teams"]) <= g["max_home"])

    # K23: played rounds of the previous schedule are frozen
    for (r, h, a) in inst.previous:
        if r <= inst.played_rounds:
            m.add(x[r, h, a] == 1)

    # caller-fixed matches
    for (r, h, a) in fixed or []:
        if (r, h, a) not in x:
            raise ValueError(f"fixed match {(r, h, a)} is not a possible match of this league")
        m.add(x[r, h, a] == 1)

    # breaks: brk[t, r] == 1 iff t plays at the same venue in rounds r-1 and r (byes never count)
    brk = {}
    if minimize == "breaks" or set(require_soft) & {"K6", "K7", "K9"}:
        for t in teams:
            for r in range(2, R + 1):
                b = brk[t, r] = m.new_bool_var(f"brk_{t}_{r}")
                m.add(b >= home(t, r - 1) + home(t, r) - 1)
                m.add(b >= away(t, r - 1) + away(t, r) - 1)
                m.add(b + home(t, r - 1) + away(t, r) <= 2)
                m.add(b + away(t, r - 1) + home(t, r) <= 2)
                m.add(b <= home(t, r - 1) + away(t, r - 1))
                m.add(b <= home(t, r) + away(t, r))

    # soft conditions promoted to hard (validator soft_k6 .. soft_k10)
    for code in require_soft:
        if code == "K6":  # no break between rounds 1-2 nor between the last two rounds of the season
            for t in teams:
                for r in {2, R} & set(range(2, R + 1)):
                    m.add(brk[t, r] == 0)
        elif code == "K7":  # per-team break limit; without the limit the validator never accepts
            for t in teams:
                if inst.max_breaks_per_team is None:
                    m.add_bool_or([])
                else:
                    m.add(sum(brk[t, r] for r in range(2, R + 1)) <= inst.max_breaks_per_team)
        elif code == "K8":  # home/away difference at most 1 in each half of each leg
            half = L // 2
            for leg in range(inst.legs):
                for part in (range(leg * L + 1, leg * L + half + 1), range(leg * L + half + 1, (leg + 1) * L + 1)):
                    for t in teams:
                        diff = sum(home(t, r) for r in part) - sum(away(t, r) for r in part)
                        m.add(diff <= 1)
                        m.add(diff >= -1)
        elif code == "K9":  # no break across the leg boundary; only defined for 2 legs
            for t in teams:
                if inst.legs != 2:
                    m.add_bool_or([])
                else:
                    m.add(brk[t, L + 1] == 0)
        elif code == "K10":  # at most one top match per round (list entries counted as listed)
            for r in rounds:
                m.add(sum(meet(a, b, r) for a, b in inst.top_matches) <= 1)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit)
    solver.parameters.num_workers = int(workers)
    if minimize == "breaks":
        m.minimize(sum(brk.values()))
    elif minimize == "changes":
        m.minimize(sum(1 - x[k] for k in inst.previous))
    elif random_seed is not None:
        rng = random.Random(random_seed)
        solver.parameters.random_seed = random_seed % (2 ** 31)
        m.maximize(sum(rng.randint(0, 100) * v for v in x.values()))

    st = solver.solve(m)
    if st == cp_model.MODEL_INVALID:
        raise RuntimeError("CP-SAT rejected the oracle model: " + m.validate())
    if st == cp_model.INFEASIBLE:
        return Answer("INFEASIBLE", optimal=True)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return Answer("UNKNOWN")

    matches = sorted(k for k, v in x.items() if solver.value(v))
    value = _jury_check(inst, matches, require_soft, minimize)
    if minimize and value != round(solver.objective_value):
        raise AssertionError(f"oracle counts {minimize} = {round(solver.objective_value)}, jury counts {value}")
    return Answer("FEASIBLE", matches, value, optimal=(st == cp_model.OPTIMAL) if minimize else True)


def _jury_check(inst: Instance, matches: list[Match], require_soft: tuple[str, ...], minimize: str | None) -> int | None:
    """Check a schedule with the jury's code; return the jury's count of the minimized quantity."""
    res = parse_result({"status": "FEASIBLE", "matches": [{"round": r, "home": h, "away": a} for r, h, a in matches]}, inst)
    if res.errors or res.matches is None:
        raise AssertionError(f"jury rejects the oracle result format: {res.errors}")
    s = Schedule(inst, res.matches)
    bad = hard_violations(s)
    for code in require_soft:
        ok, details = SOFT_CHECKS[code](s)
        bad += [] if ok else details
    if bad:
        raise AssertionError("jury rejects the oracle schedule: " + "; ".join(bad[:20]))
    if minimize == "breaks":
        return s.total_breaks()
    if minimize == "changes":
        return len(inst.previous - set(s.matches))
    return None


# ================================================================ self-test
def self_test() -> int:
    """Run the oracle against all public tests (none skipped); return the process exit code."""
    tests = PAKIET / "tests"
    failures, notes = [], []
    for entry in json.loads((tests / "index.json").read_text(encoding="utf-8")):
        name, n = entry["test"], entry["teams"]
        raw = json.loads((tests / entry["input"]).read_text(encoding="utf-8"))
        exp = json.loads((tests / entry["expected"]).read_text(encoding="utf-8"))
        out, t0 = [], time.time()

        def check(label: str, ok: bool, info: str = "") -> None:
            out.append(f"{label}={'ok' if ok else 'FAIL'}{info}")
            if not ok:
                failures.append(f"{name}: {label}{info}")

        # 1. status
        want = "INFEASIBLE" if exp["status"] == "INFEASIBLE_PROVEN" else exp["status"]
        got = solve(raw, time_limit=300.0 if n > 16 else 60.0)
        check("status", got.status == want, f"({got.status}, {time.time() - t0:.1f}s)")
        # 2. the jury's own schedule is accepted
        ref = exp.get("reference_solution") or exp.get("matches")
        if ref:
            got = solve(raw, fixed=[(x["round"], x["home"], x["away"]) for x in ref], time_limit=120.0)
            check("accepts_ref", got.status == "FEASIBLE", "" if got.status == "FEASIBLE" else f"({got.status})")
        # 3. minimal conflicts are infeasible and irreducible
        for c in exp.get("minimal_conflicts") or []:
            got = solve(raw, only_ids=set(c), time_limit=60.0)
            check(f"conflict{c}", got.status == "INFEASIBLE", f"({got.status})")
            for drop in c:
                got = solve(raw, only_ids=set(c) - {drop}, time_limit=60.0)
                check(f"minus_{drop}", got.status == "FEASIBLE", "" if got.status == "FEASIBLE" else f"({got.status})")
        # 4. break targets of 8-team tests (report only)
        target = (exp.get("breaks") or {}).get("target")
        if n == 8 and entry.get("target_proven") and target is not None:
            plain = solve(raw, minimize="breaks", time_limit=60.0)
            text = f"breaks: jury_target={target} plain_min={_show(plain)}"
            verdict = "plain" if plain.value == target and plain.optimal else "NONE"
            soft = tuple(c for c in entry["scored"] if c in ("K6", "K7", "K8"))
            if soft:
                hard = solve(raw, minimize="breaks", require_soft=soft, time_limit=60.0)
                text += f" min_with_{'+'.join(soft)}={_show(hard)} ref_breaks={exp.get('reference_breaks')}"
                if hard.value == target and hard.optimal:
                    verdict = "both" if verdict == "plain" else "with_soft"
            out.append(f"{text} target_matches={verdict}")
            notes.append(f"{name}: {text} target_matches={verdict}")
        # 5. K23: fewest changed matches (report only)
        if "K23" in entry["scored"] and "changes" in exp:
            got = solve(raw, minimize="changes", time_limit=60.0)
            text = f"changes: jury={exp['changes']} oracle_min={_show(got)}"
            out.append(text)
            notes.append(f"{name}: {text}")
        print(f"{name:8s} n={n:2d} legs={entry['legs']} {time.time() - t0:6.1f}s  " + "  ".join(out), flush=True)

    print("\n--- targets and changes (checks 4-5, informational)")
    print("\n".join(notes))
    print(f"\n--- summary: {len(failures)} failure(s) in checks 1-3; no test skipped")
    print("\n".join(failures))
    return 1 if failures else 0


def _show(a: Answer) -> str:
    return f"{a.value}{'(proven)' if a.optimal else '(not proven)'}" if a.status == "FEASIBLE" else a.status


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    print(__doc__)
