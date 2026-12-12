"""Uruchomienie: solve --input data.json --output result.json

Wynik zapisujemy atomowo (plik tymczasowy w katalogu wyniku, potem zmiana nazwy),
bo po upływie limitu czasu liczy się plik, który już istnieje.
"""
from __future__ import annotations

import time

# Limit jury obejmuje start programu, więc zegar rusza przed ciężkimi importami (OR-Tools).
_STARTED = time.monotonic()

import argparse  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import resource  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

# Im wyżej, tym lepsza odpowiedź: gorszy wynik nigdy nie nadpisuje lepszego.
_RANK = {"UNKNOWN": 0, "INVALID_INPUT": 1, "INFEASIBLE_PROVEN": 1, "FEASIBLE": 1}


def log(msg: str) -> None:
    print(f"[terminarz] {msg}", file=sys.stderr, flush=True)


def write_atomic(path: Path, result: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            os.fchmod(fd, 0o644)  # mkstemp daje 0600, a wynik czyta jury spoza kontenera
            json.dump(result, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _read_start(path: str | None) -> list | None:
    """Terminarz startowy z pliku wyniku; kłopot z plikiem nie przerywa obliczeń."""
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            return [(m["round"], m["home"], m["away"]) for m in json.loads(f.read())["matches"]]
    except (OSError, ValueError, KeyError, TypeError) as e:
        log(f"cannot read start schedule: {e}")
        return None


def default_workers() -> int:
    """Liczba wątków solvera: zmienna TERMINARZ_WORKERS albo 2 (tyle rdzeni daje jury)."""
    try:
        return max(1, int(os.environ.get("TERMINARZ_WORKERS", "2")))
    except ValueError:
        return 2


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="solve", description="Solver terminarza ligi (PZPN 2026)")
    ap.add_argument("--input", required=True, help="plik JSON z danymi testu")
    ap.add_argument("--output", required=True, help="plik JSON na wynik")
    ap.add_argument("--time-limit", type=float, default=None,
                    help="budżet czasu w sekundach, liczony od startu programu "
                         "(domyślnie zależny od rodzaju testu)")
    ap.add_argument("--workers", type=int, default=None,
                    help="liczba wątków solvera (domyślnie TERMINARZ_WORKERS albo 2)")
    ap.add_argument("--rules", default="",
                    help="kody reguł katalogu, które mają obowiązywać dodatkowo, jakby były w polu "
                         "'scored' danych, np. K11,K21,K30")
    ap.add_argument("--start", default=None,
                    help="plik z wcześniejszym wynikiem (pole 'matches'): punkt startowy do dalszego poprawiania")
    args = ap.parse_args(argv)
    rules = tuple(c.strip() for c in args.rules.split(",") if c.strip())
    output = Path(args.output)
    workers = args.workers or default_workers()
    written_rank = -1

    def publish(result: dict) -> None:
        nonlocal written_rank
        rank = _RANK.get(result.get("status"), 0)
        if rank < written_rank:
            return
        write_atomic(output, result)
        if written_rank < 1 <= rank:
            log(f"first answer written after {time.monotonic() - _STARTED:.2f} s")
        written_rank = rank

    try:
        with open(args.input, "rb") as f:
            raw = json.loads(f.read())  # bajty: json sam rozpoznaje UTF-8 (także z BOM), UTF-16 i UTF-32
    except (OSError, ValueError) as e:
        log(f"cannot read input: {e}")
        publish({"status": "UNKNOWN", "reason": f"cannot read input: {e}"})
        return 2

    try:
        from .solver import solve  # ciężki import: dopiero po uruchomieniu zegara

        result = solve(raw, publish, time_limit=args.time_limit, workers=workers, started=_STARTED,
                       rules=rules, start=_read_start(args.start))
    except Exception as e:  # nigdy nie zgadujemy: bez dowodu odpowiedź to UNKNOWN
        log(f"internal error: {type(e).__name__}: {e}")
        publish({"status": "UNKNOWN", "reason": f"internal error: {type(e).__name__}"})
        return 1
    peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    log(f"final status: {result.get('status')} after {time.monotonic() - _STARTED:.2f} s, "
        f"peak memory {peak_mb:.0f} MB, {workers} workers")
    return 0


if __name__ == "__main__":
    sys.exit(main())
