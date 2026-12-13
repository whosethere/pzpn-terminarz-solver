"""Ile jest terminarzy ligi "każdy z każdym" (jedna runda), bez żadnych dodatkowych reguł?

    uv run python tools/count_schedules.py            # liczy do 10 drużyn
    uv run python tools/count_schedules.py --max-n 8

Terminarz = podział meczów na kolejki x kolejność kolejek x gospodarz każdego meczu:

    terminarze(N) = podziały(N) * (N-1)! * 2^(N*(N-1)/2)

`podziały(N)` to liczba sposobów rozłożenia wszystkich meczów na N-1 kolejek tak, żeby
każda drużyna grała raz w kolejce (w teorii grafów: 1-faktoryzacje grafu pełnego K_N).
Program liczy ją dokładnie przez przeszukiwanie z nawrotami, z trzema skrótami:

1. Kolejki numerujemy rywalem drużyny 0 (kolejka k to ta, w której 0 gra z k), więc
   każdy podział liczymy dokładnie raz, niezależnie od kolejności kolejek.
2. Pierwszą kolejkę ustalamy: każdy jej wybór daje tyle samo podziałów (symetria nazw
   drużyn), więc wynik mnożymy przez liczbę możliwych pierwszych kolejek, (N-3)!!.
3. Gdy zostają dwie kolejki, niewykorzystane mecze tworzą cykle; da się je rozdzielić
   na dwie kolejki tylko wtedy, gdy wszystkie cykle mają parzystą długość, i to na
   2^(liczba cykli - 1) sposobów. Tych dwóch poziomów nie trzeba przeszukiwać.

Dla 12 i 14 drużyn przeszukiwanie trwałoby lata, więc podajemy wartości z literatury
(OEIS A000438). Dla 16 drużyn dokładna liczba podziałów nie jest znana.

Dwie rundy z lustrem nie zmieniają wyniku: wiosna jest wyznaczona przez jesień.
"""
from __future__ import annotations

import argparse
import math
import time
from multiprocessing import Pool

# Wartości opublikowane (OEIS A000438); do porównania i dla N, których nie przeliczymy.
PUBLISHED = {
    2: 1,
    4: 1,
    6: 6,
    8: 6240,
    10: 1225566720,
    12: 252282619805368320,
    14: 98758655816833727741338583040,
}


def _last_two(n: int, free: list[int]) -> int:
    """Liczba sposobów rozdzielenia pozostałych meczów na dwie ostatnie kolejki."""
    seen, cycles = 0, 0
    for start in range(n):
        if seen >> start & 1:
            continue
        length, prev, cur = 0, -1, start
        while True:
            seen |= 1 << cur
            length += 1
            nbrs = free[cur]
            a = (nbrs & -nbrs).bit_length() - 1
            b = nbrs.bit_length() - 1
            nxt = a if a != prev else b
            prev, cur = cur, nxt
            if cur == start:
                break
        if length % 2:
            return 0
        cycles += 1
    return 1 << (cycles - 1)


def _rounds(n: int, k: int, free: list[int]) -> int:
    """Liczba sposobów ułożenia kolejek k..N-1 przy wolnych meczach `free`."""
    if k == n - 2:
        return _last_two(n, free)
    everyone = (1 << n) - 1
    return _match(n, k, free, everyone & ~(1 | 1 << k), [(0, k)])


def _match(n: int, k: int, free: list[int], unmatched: int, pairs: list[tuple[int, int]]) -> int:
    """Dobiera pozostałe mecze kolejki k; po skompletowaniu przechodzi do kolejki k+1."""
    if not unmatched:
        return _rounds(n, k + 1, _without(free, pairs))
    low = unmatched & -unmatched
    v = low.bit_length() - 1
    rest = unmatched ^ low
    cand = free[v] & rest
    total = 0
    while cand:
        bit = cand & -cand
        cand ^= bit
        total += _match(n, k, free, rest ^ bit, pairs + [(v, bit.bit_length() - 1)])
    return total


def _without(free: list[int], pairs: list[tuple[int, int]]) -> list[int]:
    new = free[:]
    for a, b in pairs:
        new[a] &= ~(1 << b)
        new[b] &= ~(1 << a)
    return new


def _second_rounds(n: int, free: list[int]) -> list[list[tuple[int, int]]]:
    """Wszystkie możliwe drugie kolejki (zadania dla procesów roboczych)."""
    out: list[list[tuple[int, int]]] = []

    def rec(unmatched: int, pairs: list[tuple[int, int]]) -> None:
        if not unmatched:
            out.append(pairs)
            return
        low = unmatched & -unmatched
        v = low.bit_length() - 1
        rest = unmatched ^ low
        cand = free[v] & rest
        while cand:
            bit = cand & -cand
            cand ^= bit
            rec(rest ^ bit, pairs + [(v, bit.bit_length() - 1)])

    rec(((1 << n) - 1) & ~(1 | 1 << 2), [(0, 2)])
    return out


def _job(args) -> int:
    n, free = args
    return _rounds(n, 3, free)


def count_partitions(n: int, processes: int | None = None) -> int:
    """Liczba podziałów meczów na kolejki (1-faktoryzacji K_n) dla parzystego n."""
    if n % 2 or n < 2:
        raise ValueError("liczba drużyn musi być parzysta")
    if n == 2:
        return 1
    free = [((1 << n) - 1) & ~(1 << v) for v in range(n)]
    first = [(v, v + 1) for v in range(0, n, 2)]  # ustalona pierwsza kolejka: 0-1, 2-3, ...
    free = _without(free, first)
    first_choices = math.prod(range(n - 3, 0, -2))  # (n-3)!!
    if n <= 6:
        return first_choices * _rounds(n, 2, free)
    jobs = [(n, _without(free, pairs)) for pairs in _second_rounds(n, free)]
    with Pool(processes) as pool:
        return first_choices * sum(pool.imap_unordered(_job, jobs))


def schedules(n: int, partitions: int) -> int:
    return partitions * math.factorial(n - 1) * 2 ** (n * (n - 1) // 2)


def fmt(x: int) -> str:
    return f"{x:,}".replace(",", " ")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-n", type=int, default=10, help="największa liga liczona przeszukiwaniem (domyślnie 10)")
    args = ap.parse_args()
    for n in range(2, 15, 2):
        if n <= args.max_n:
            t0 = time.monotonic()
            parts = count_partitions(n)
            source = f"policzone w {time.monotonic() - t0:.1f} s"
            if n in PUBLISHED:
                source += ", zgodne z literaturą" if parts == PUBLISHED[n] else f", NIEZGODNE z literaturą ({PUBLISHED[n]})"
        else:
            parts, source = PUBLISHED[n], "wartość z literatury (OEIS A000438), nie liczona tutaj"
        total = schedules(n, parts)
        print(f"Liczba drużyn: {n} (kolejki: {n - 1}, mecze: {n * (n - 1) // 2}) - {source}")
        print(f"  podziały meczów na kolejki:   {fmt(parts)}")
        print(f"  x kolejność kolejek ({n - 1}!):    {fmt(math.factorial(n - 1))}")
        print(f"  x gospodarze (2^{n * (n - 1) // 2}):         {fmt(2 ** (n * (n - 1) // 2))}")
        print(f"  = terminarzy:                 {fmt(total)}  (ok. {total:.2e})")
    print("16 drużyn: dokładna liczba podziałów nie jest znana.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
