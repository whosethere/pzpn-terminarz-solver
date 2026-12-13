"""Testy sędziów (K27, K28) i godzin meczów (K29).

Terminarze powstają tu bez solvera (metoda kołowa), a wyniki sprawdza albo niezależny kod
z modułu (`check_kickoffs`, `check_referees`), albo pełny przegląd możliwości w samym teście.
Testy losowe mają stałe ziarno SEED.
"""
from __future__ import annotations

import random
from collections import Counter
from itertools import permutations, product

import pytest

from terminarz.instance import Instance
from terminarz.officials import (
    assign_kickoffs,
    assign_referees,
    check_kickoffs,
    check_referees,
    host_limits,
    parse_kickoff_data,
    parse_referee_data,
    referee_conflict,
)

SEED = 20261212
TIMES = ["12:30", "15:00", "17:30", "20:00"]


def round_robin(teams: list[str], legs: int = 1) -> list[tuple[int, str, str]]:
    """Metoda kołowa: pierwsza drużyna stoi, reszta się obraca; rewanże to lustro ze zmianą gospodarza."""
    n, ring, out = len(teams), list(teams), []
    for r in range(n - 1):
        for i in range(n // 2):
            home, away = ring[i], ring[n - 1 - i]
            if (r + i) % 2:
                home, away = away, home
            out.append((r + 1, home, away))
        ring = [ring[0], ring[-1]] + ring[1:-1]
    if legs == 2:
        out += [(r + n - 1, away, home) for r, home, away in out]
    return out


def league(n: int, legs: int = 1, **extra):
    teams = [f"T{i:02d}" for i in range(1, n + 1)]
    inst = Instance(teams=teams, legs=legs, raw={"teams": teams, "legs": legs, **extra})
    return inst, round_robin(teams, legs)


def hosts(matches, rnd: int) -> list[str]:
    return [h for r, h, _ in matches if r == rnd]


@pytest.mark.parametrize("n,legs", [(8, 1), (8, 2), (16, 1), (16, 2)])
def test_round_robin_helper_is_a_schedule(n, legs):
    inst, ms = league(n, legs)
    assert len(ms) == legs * n * (n - 1) // 2
    for rnd in range(1, inst.num_rounds + 1):
        playing = [t for r, h, a in ms if r == rnd for t in (h, a)]
        assert sorted(playing) == inst.teams
    assert Counter((h, a) for _, h, a in ms).most_common(1)[0][1] == 1
    assert len({frozenset(m[1:]) for m in ms}) == n * (n - 1) // 2


# --------------------------------------------------------------------------- K29: godziny


def test_kickoff_limit_is_respected_and_other_matches_are_spread():
    inst, ms = league(8, allowed_times=TIMES)
    host = hosts(ms, 6)[0]
    inst.raw["latest_kickoff"] = {host: {"6": "13:00"}}
    kick = assign_kickoffs(inst, ms)
    assert kick is not None and set(kick) == set(ms)
    assert check_kickoffs(inst, ms, kick) == []
    assert next(t for (r, h, _), t in kick.items() if r == 6 and h == host) == "12:30"
    for rnd in range(1, 8):  # 4 mecze i 4 godziny: każdy mecz o innej godzinie
        assert sorted(t for (r, _, _), t in kick.items() if r == rnd) == TIMES
    assert host_limits(inst) == []  # jedna drużyna z limitem niczego nie wymusza w terminarzu


def test_at_most_two_matches_per_time_with_sixteen_teams():
    inst, ms = league(16, 2, allowed_times=TIMES)
    kick = assign_kickoffs(inst, ms)
    assert check_kickoffs(inst, ms, kick) == []
    assert set(Counter((r, t) for (r, _, _), t in kick.items()).values()) == {2}


def test_limit_equal_to_an_allowed_time_is_inclusive_and_unlimited_matches_go_late():
    inst, ms = league(8, allowed_times=["20:00", "12:30", "15:00", "17:30", "15:00"])
    h = hosts(ms, 2)
    inst.raw["latest_kickoff"] = {h[0]: {"2": "15:00"}, h[1]: {"2": "15:00"}, h[2]: {"2": "15:00"}}
    data = parse_kickoff_data(inst)
    assert data.times == tuple(TIMES)  # posortowane, bez powtórzeń
    kick = assign_kickoffs(inst, ms)
    assert check_kickoffs(inst, ms, kick) == []
    round_two = {h_: t for (r, h_, _), t in kick.items() if r == 2}
    assert sorted(round_two[x] for x in h[:3]) == ["12:30", "15:00", "15:00"]
    assert round_two[h[3]] == "20:00"


def test_impossible_round_returns_none_and_host_limits_say_why():
    inst, ms = league(8, allowed_times=TIMES)
    h = hosts(ms, 3)
    inst.raw["latest_kickoff"] = {t: {"3": "13:00"} for t in h[:3]}
    assert assign_kickoffs(inst, ms) is None  # trzech gospodarzy na dwa miejsca o 12:30
    assert host_limits(inst) == [(3, sorted(h[:3]), 2)]

    # Ta sama trójka z limitem w kolejce, w której gra u siebie tylko dwóch z nich: da się.
    other = next(r for r in range(1, 8) if len(set(hosts(ms, r)) & set(h[:3])) <= 2)
    inst.raw["latest_kickoff"] = {t: {str(other): "13:00"} for t in h[:3]}
    assert host_limits(inst) == [(other, sorted(h[:3]), 2)]
    kick = assign_kickoffs(inst, ms)
    assert kick is not None and check_kickoffs(inst, ms, kick) == []


def test_limit_before_the_first_time_means_the_team_cannot_host():
    inst, ms = league(8, allowed_times=TIMES)
    host, guest = next((h, a) for r, h, a in ms if r == 4)
    inst.raw["latest_kickoff"] = {host: {"4": "11:00"}}
    assert host_limits(inst) == [(4, [host], 0)]
    assert assign_kickoffs(inst, ms) is None
    inst.raw["latest_kickoff"] = {guest: {"4": "11:00"}}  # gość: limit nie działa
    assert host_limits(inst) == [(4, [guest], 0)]
    assert check_kickoffs(inst, ms, assign_kickoffs(inst, ms)) == []


def test_nested_limits_give_one_tuple_per_distinct_group():
    inst, _ = league(16, allowed_times=TIMES)
    t = inst.teams
    inst.raw["latest_kickoff"] = {
        t[0]: {"5": "12:00"},  # żadna godzina
        t[1]: {"5": "12:30"}, t[2]: {"5": "14:59"}, t[3]: {"5": "13:00"},  # tylko 12:30
        t[4]: {"5": "15:00"}, t[5]: {"5": "17:00"},  # do 15:00
        t[6]: {"5": "20:00"}, t[7]: {"5": "23:59"},  # bez znaczenia
        t[8]: {"9": "16:00"},  # sama w kolejce 9: nic nie wymusza
    }
    assert host_limits(inst) == [(5, [t[0]], 0), (5, t[:4], 2), (5, t[:6], 4)]


def test_more_matches_than_slots_is_impossible_but_not_a_host_limit():
    inst, ms = league(16, allowed_times=TIMES[:3])
    assert assign_kickoffs(inst, ms) is None
    assert host_limits(inst) == []
    assert any("kickoff slots" in note for note in inst.notes)


def test_kickoff_data_is_parsed_leniently():
    inst, ms = league(8, allowed_times=["15:00", "25:00", 17, "9:05", "noon"],
                      latest_kickoff={"T01": {"2": "15:00", "99": "15:00", "3": "late"}, "Nobody": {"1": "15:00"},
                                      "T02": "15:00"})
    data = parse_kickoff_data(inst)
    assert data.times == ("9:05", "15:00") and data.minutes == (545, 900)
    assert data.latest == {("T01", 2): 900}
    notes = list(inst.notes)
    assert len(notes) == 3 + 4 and all("ignored" in n for n in notes)
    parse_kickoff_data(inst)
    assign_kickoffs(inst, ms)
    assert inst.notes == notes  # uwagi się nie powtarzają

    for raw in ({}, {"allowed_times": "15:00"}, {"allowed_times": ["x"]}, {"latest_kickoff": {"T01": {"1": "15:00"}}}):
        inst, ms = league(8, **raw)
        assert parse_kickoff_data(inst) is None
        assert assign_kickoffs(inst, ms) is None and host_limits(inst) == []
        assert check_kickoffs(inst, ms, {}) != []


def test_check_kickoffs_reports_each_kind_of_error():
    inst, ms = league(16, allowed_times=TIMES)
    host = hosts(ms, 1)[0]
    inst.raw["latest_kickoff"] = {host: {"1": "16:00"}}
    good = assign_kickoffs(inst, ms)
    assert check_kickoffs(inst, ms, good) == []
    first = next(m for m in ms if m[0] == 1 and m[1] == host)

    late = {**good, first: "17:30"}
    assert any("later than the limit 16:00" in e for e in check_kickoffs(inst, ms, late))
    assert any("matches at 17:30" in e for e in check_kickoffs(inst, ms, late))  # trzeci mecz o 17:30
    assert any("not an allowed time" in e for e in check_kickoffs(inst, ms, {**good, first: "13:00"}))
    missing = {m: t for m, t in good.items() if m != first}
    assert any("no kickoff time" in e for e in check_kickoffs(inst, ms, missing))


def _latest_choices(rng: random.Random) -> str:
    """Granice: przed pierwszą godziną, poza siatką, równe dozwolonej godzinie, po ostatniej."""
    return rng.choice(["11:00", "12:29", "12:30", "13:00", "15:00", "16:45", "17:30", "19:59", "20:00", "22:00"])


def _random_kickoff_case(rng: random.Random, n: int):
    legs = rng.choice([1, 2])
    low = -(-n // 4)  # tyle godzin trzeba, żeby kolejka w ogóle się zmieściła
    times = sorted(rng.sample(TIMES, rng.randint(max(1, low - 1), 4)))
    inst, ms = league(n, legs, allowed_times=times)
    latest: dict[str, dict[str, str]] = {}
    for rnd in rng.sample(range(1, inst.num_rounds + 1), rng.randint(0, 2)):
        for team in rng.sample(inst.teams, rng.randint(1, n - 2)):
            latest.setdefault(team, {})[str(rnd)] = _latest_choices(rng)
    inst.raw["latest_kickoff"] = latest
    return inst, ms, times, latest


def _limits_hold(limits, ms) -> bool:
    return all(sum(h in teams for h in hosts(ms, rnd)) <= cap for rnd, teams, cap in limits)


def test_kickoffs_property_against_full_enumeration():
    """8 drużyn: wynik istnieje dokładnie wtedy, gdy znajduje go przegląd wszystkich przydziałów."""
    rng = random.Random(SEED)
    seen = Counter()
    for _ in range(300):
        inst, ms, times, latest = _random_kickoff_case(rng, 8)

        def round_ok(rnd: int) -> bool:
            games = [m for m in ms if m[0] == rnd]
            for choice in product(times, repeat=len(games)):
                if max(Counter(choice).values()) <= 2 and all(
                        t <= latest.get(h, {}).get(str(rnd), "99:99") for (_, h, _), t in zip(games, choice)):
                    return True
            return False

        expected = all(round_ok(rnd) for rnd in range(1, inst.num_rounds + 1))
        kick = assign_kickoffs(inst, ms)
        assert (kick is not None) == expected, (times, latest)
        if len(ms) // inst.num_rounds <= 2 * len(times):  # pojemność wystarcza: decydują krotki dla modelu
            assert _limits_hold(host_limits(inst), ms) == expected, (times, latest)
        if kick is not None:
            assert set(kick) == set(ms)
            assert check_kickoffs(inst, ms, kick) == []
        seen[expected] += 1
    assert min(seen[True], seen[False]) >= 60, seen  # obie odpowiedzi naprawdę występują


def test_kickoffs_property_sixteen_teams_against_backtracking():
    rng = random.Random(SEED + 1)
    seen = Counter()
    for _ in range(120):
        inst, ms, times, latest = _random_kickoff_case(rng, 16)

        def fits(games, used) -> bool:  # przeszukiwanie z nawrotami, mecz po meczu
            if not games:
                return True
            (rnd, h, _), rest = games[0], games[1:]
            limit = latest.get(h, {}).get(str(rnd), "99:99")
            return any(t <= limit and used[t] < 2 and fits(rest, used + Counter([t])) for t in times)

        expected = all(fits([m for m in ms if m[0] == rnd], Counter()) for rnd in range(1, inst.num_rounds + 1))
        kick = assign_kickoffs(inst, ms)
        assert (kick is not None) == expected, (times, latest)
        if len(times) == 4:
            assert _limits_hold(host_limits(inst), ms) == expected, (times, latest)
        if kick is not None:
            assert check_kickoffs(inst, ms, kick) == []
        seen[expected] += 1
    assert min(seen[True], seen[False]) >= 20, seen


# --------------------------------------------------------------------------- K27, K28: sędziowie


def refs(count: int, **special) -> list[dict]:
    """Sędziowie S1..Sn; `special` dopisuje pola wybranym, np. S2={"city": "Lodz"}."""
    return [{"id": f"S{i}", **special.get(f"S{i}", {})} for i in range(1, count + 1)]


def test_enough_referees_satisfy_k27_and_k28():
    cities = ["Warszawa", "Krakow", "Poznan", "Gdansk"]
    inst, ms = league(16, 2)
    inst.raw["team_cities"] = {t: cities[i % 4] for i, t in enumerate(inst.teams[:10])}
    inst.raw["referees"] = [
        {"id": f"S{i}", "city": (cities + ["Lublin", "Opole"])[i % 6], "unavailable_rounds": [i, i + 15]}
        for i in range(1, 13)]
    res = assign_referees(inst, ms)
    assert res is not None and referee_conflict(inst, ms) is None
    assert set(res.referees) == set(ms)
    assert check_referees(inst, ms, res.referees) == {"K27": [], "K28": []}
    assert res.k28_ok and res.balanced and res.repeats == 0 and res.optimal
    assert sum(res.counts.values()) == 240 and set(res.counts.values()) == {20}

    # To samo wprost, bez modułu: miasto gospodarza i gościa, niedostępność, jeden mecz w kolejce.
    ref = {r["id"]: r for r in inst.raw["referees"]}
    for (rnd, home, away), rid in res.referees.items():
        assert ref[rid]["city"] not in (inst.raw["team_cities"].get(home), inst.raw["team_cities"].get(away))
        assert rnd not in ref[rid]["unavailable_rounds"]
    assert max(Counter((m[0], rid) for m, rid in res.referees.items()).values()) == 1


def test_referee_never_gets_a_team_from_their_city_home_or_away():
    # 5 sędziów na 4 mecze; S1 i S2 są z miasta drużyny T01 (pisownia miasta bywa różna).
    inst, ms = league(8, 2, team_cities={"T01": "Zabrze", "T02": " zabrze "},
                      referees=refs(5, S1={"city": "ZABRZE"}, S2={"city": "Zabrze"}))
    res = assign_referees(inst, ms)
    assert check_referees(inst, ms, res.referees)["K27"] == []
    local = [m for m in ms if "T01" in m[1:] or "T02" in m[1:]]
    assert any(m[1] == "T01" for m in local) and any(m[2] == "T01" for m in local)
    assert all(res.referees[m] not in ("S1", "S2") for m in local)
    assert {"S1", "S2"} <= set(res.referees.values())  # mimo to prowadzą inne mecze


def test_unavailable_rounds_are_respected():
    inst, ms = league(8, 2, referees=refs(5, S1={"unavailable_rounds": [1, 2, 3, 4]},
                                          S2={"unavailable_rounds": [5, "6", 99, None]}))
    data = parse_referee_data(inst)
    assert data.referees[1].unavailable == {5, 6} and len(inst.notes) == 2
    res = assign_referees(inst, ms)
    assert check_referees(inst, ms, res.referees)["K27"] == []
    assert all(rid != "S1" for (rnd, _, _), rid in res.referees.items() if rnd <= 4)
    assert all(rid != "S2" for (rnd, _, _), rid in res.referees.items() if rnd in (5, 6))
    # W kolejkach 1-6 zostaje dokładnie czterech sędziów na cztery mecze.
    assert all(sum(1 for m in res.referees if m[0] == rnd) == 4 for rnd in range(1, 15))


def test_too_few_referees_returns_none_with_a_reason():
    inst, ms = league(8, referees=refs(3))
    assert assign_referees(inst, ms) is None
    assert "round 1" in referee_conflict(inst, ms) and "only 3" in referee_conflict(inst, ms)

    inst, ms = league(8, referees=refs(4, S3={"unavailable_rounds": [5]}))
    assert assign_referees(inst, ms) is None
    assert "round 5" in referee_conflict(inst, ms)

    # Sędziów jest dość, ale wszyscy są z miasta jednej z drużyn.
    inst, ms = league(8, team_cities={"T03": "Mielec"}, referees=[{"id": f"S{i}", "city": "Mielec"} for i in range(9)])
    assert assign_referees(inst, ms) is None
    assert "no eligible referee" in referee_conflict(inst, ms) and "T03" in referee_conflict(inst, ms)


def test_missing_or_broken_referee_data():
    for raw in ({}, {"referees": "S1"}, {"referees": [{"city": "Lodz"}, 7, {"id": ""}]}):
        inst, ms = league(8, **raw)
        assert parse_referee_data(inst) is None and assign_referees(inst, ms) is None
        assert referee_conflict(inst, ms) == "no usable 'referees' in the input"
        assert all(check_referees(inst, ms, {}).values())

    inst, ms = league(8, referees=refs(5) + [{"id": "S1", "city": "Lodz"}, {"id": "S9", "city": 5}],
                      team_cities={"T01": "Lodz", "Nobody": "Lodz", "T02": 3})
    data = parse_referee_data(inst)
    assert [r.id for r in data.referees] == ["S1", "S2", "S3", "S4", "S5", "S9"]
    assert all(r.city is None for r in data.referees) and data.team_cities == {"T01": "lodz"}
    notes = list(inst.notes)
    assert len(notes) == 4
    assert check_referees(inst, ms, assign_referees(inst, ms).referees)["K27"] == []
    assert inst.notes == notes


def test_k28_repeats_that_cannot_be_avoided_are_reported():
    # 4 drużyny i 2 sędziów: każdy mecz następnej kolejki ma drużynę, którą sędzia właśnie prowadził.
    inst, ms = league(4, referees=refs(2))
    res = assign_referees(inst, ms)
    report = check_referees(inst, ms, res.referees)
    assert report["K27"] == []
    assert res.balanced and res.counts == {"S1": 3, "S2": 3}
    assert res.repeats == 4 and res.optimal and not res.k28_ok  # po 2 powtórki na każde przejście kolejek
    assert len(report["K28"]) == 4 and all("in rounds" in e for e in report["K28"])


def test_k28_balance_that_cannot_be_met_is_reported():
    # S5 może sędziować tylko w kolejce 7, pozostała czwórka musi wziąć 27 albo 28 meczów.
    inst, ms = league(8, referees=refs(5, S5={"unavailable_rounds": [1, 2, 3, 4, 5, 6]}))
    res = assign_referees(inst, ms)
    report = check_referees(inst, ms, res.referees)
    assert report["K27"] == []
    assert res.optimal and res.spread == 6 and res.counts["S5"] == 1 and not res.balanced
    assert len(report["K28"]) == 1 + res.repeats and "difference at most 1" in report["K28"][0]


@pytest.mark.parametrize("legs,special", [
    (1, {}),
    (2, {}),
    (2, {"S3": {"unavailable_rounds": [1, 2, 3]}}),  # wyrównanie niemożliwe: najpierw ono, potem powtórki
    (2, {"S1": {"city": "Lodz"}, "S2": {"unavailable_rounds": [4]}}),
    # Tu kolejność ma znaczenie: najlepsze (nadwyżka, powtórki) to (2, 7), a przy odwrotnej kolejności (3, 6).
    (2, {"S1": {"city": "Lodz"}, "S2": {"city": "Lodz", "unavailable_rounds": [1, 3, 4]}}),
])
def test_k28_optimum_matches_full_enumeration(legs, special):
    """4 drużyny, 3 sędziów: wynik ma najmniejszą nadwyżkę różnicy, a przy niej najmniej powtórek."""
    inst, ms = league(4, legs, team_cities={"T01": "Lodz"}, referees=refs(3, **special))
    res = assign_referees(inst, ms)
    assert res is not None and res.optimal
    assert check_referees(inst, ms, res.referees)["K27"] == []

    def allowed(ref: dict, m) -> bool:
        return m[0] not in ref.get("unavailable_rounds", []) and not (ref.get("city") and "T01" in m[1:])

    per_round = []
    for rnd in range(1, inst.num_rounds + 1):
        games = [m for m in ms if m[0] == rnd]
        per_round.append([dict(zip(games, (ref["id"] for ref in crew)))
                          for crew in permutations(inst.raw["referees"], 2)
                          if all(allowed(ref, m) for ref, m in zip(crew, games))])
    best = None
    for combo in product(*per_round):
        load = Counter({"S1": 0, "S2": 0, "S3": 0})
        repeats = 0
        for prev, cur in zip((None,) + combo, combo):
            load.update(cur.values())
            if prev:
                repeats += sum(1 for m1, s1 in prev.items() for m2, s2 in cur.items()
                               for team in m1[1:] if s1 == s2 and team in m2[1:])
        score = (max(0, max(load.values()) - min(load.values()) - 1), repeats)
        best = score if best is None else min(best, score)
    assert (max(0, res.spread - 1), res.repeats) == best
    if special.get("S2", {}).get("city"):
        assert best == (2, 7)


def test_check_referees_reports_each_kind_of_error():
    inst, ms = league(8, team_cities={"T01": "Lodz"}, referees=refs(6, S6={"city": "Lodz", "unavailable_rounds": [2]}))
    good = assign_referees(inst, ms).referees
    assert check_referees(inst, ms, good) == {"K27": [], "K28": []}
    a, b = [m for m in ms if m[0] == 1][:2]
    local = next(m for m in ms if m[0] == 3 and "T01" in m[1:])
    second = next(m for m in ms if m[0] == 2)

    def k27(changed: dict) -> str:
        return " | ".join(check_referees(inst, ms, {**good, **changed})["K27"])

    assert "has 2 matches" in k27({b: good[a]})
    assert "from the city of T01" in k27({local: "S6"})
    assert "unavailable in round 2" in k27({second: "S6"})
    assert "unknown referee 'S77'" in k27({a: "S77"})
    assert "no referee" in " | ".join(check_referees(inst, ms, {m: s for m, s in good.items() if m != a})["K27"])

    # K28: wszystko dla jednego sędziego w kolejce 1 i 2 po tej samej drużynie.
    team = a[1]
    nxt = next(m for m in ms if m[0] == 2 and team in m[1:])
    report = check_referees(inst, ms, {**good, nxt: good[a]})
    assert any(f"has {team} in rounds 1 and 2" in e for e in report["K28"])
    lopsided = {m: ("S1" if m[0] > 4 and m[1] == hosts(ms, m[0])[0] else s) for m, s in good.items()}
    assert any("difference at most 1" in e for e in check_referees(inst, ms, lopsided)["K28"])


def test_time_limit_never_turns_a_feasible_assignment_into_none():
    inst, ms = league(16, 2, referees=refs(12, S1={"unavailable_rounds": [1, 2]}))
    res = assign_referees(inst, ms, time_limit=0.001, workers=1)
    assert res is not None and check_referees(inst, ms, res.referees)["K27"] == []
    assert (check_referees(inst, ms, res.referees)["K28"] == []) == res.k28_ok


def test_referees_random_instances_pass_the_independent_checker():
    rng = random.Random(SEED)
    cities = ["A", "B", "C", "D"]
    seen = Counter()
    for _ in range(40):
        n, legs = rng.choice([(8, 1), (8, 2), (8, 2), (16, 1)])
        inst, ms = league(n, legs)
        rounds = inst.num_rounds
        inst.raw["team_cities"] = {t: rng.choice(cities) for t in rng.sample(inst.teams, rng.randint(0, n // 2))}
        inst.raw["referees"] = [
            {"id": f"S{i}", "city": rng.choice(cities + ["E", "F", None, None]),
             "unavailable_rounds": rng.sample(range(1, rounds + 1), rng.choice([0, 0, 1, 2]))}
            for i in range(rng.randint(n // 2, n // 2 + 4))]
        res = assign_referees(inst, ms, time_limit=2.0)

        if n == 8:  # niezależnie: przegląd wszystkich obsad każdej kolejki
            def allowed(ref: dict, m) -> bool:
                town = inst.raw["team_cities"]
                return m[0] not in ref["unavailable_rounds"] and (
                    ref["city"] is None or ref["city"] not in (town.get(m[1]), town.get(m[2])))

            def round_ok(rnd: int) -> bool:
                games = [m for m in ms if m[0] == rnd]
                return any(all(allowed(ref, m) for ref, m in zip(crew, games))
                           for crew in permutations(inst.raw["referees"], len(games)))

            assert (res is not None) == all(round_ok(rnd) for rnd in range(1, rounds + 1))
        assert (res is None) == (referee_conflict(inst, ms) is not None)
        seen[res is not None] += 1
        if res is None:
            continue
        report = check_referees(inst, ms, res.referees)
        assert report["K27"] == [] and set(res.referees) == set(ms)
        assert (report["K28"] == []) == res.k28_ok
        assert res.spread == max(res.counts.values()) - min(res.counts.values())
        assert res.counts == {r["id"]: list(res.referees.values()).count(r["id"]) for r in inst.raw["referees"]}
        assert len(report["K28"]) == res.repeats + (0 if res.balanced else 1)
    assert min(seen.values()) >= 8 and len(seen) == 2, seen
