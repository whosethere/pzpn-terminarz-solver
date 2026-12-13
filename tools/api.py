"""Klient API jury (tylko biblioteka standardowa).

    uv run python tools/api.py status                 # postęp zespołu
    uv run python tools/api.py kinds                  # pula testów w API
    uv run python tools/api.py run base               # jeden test bazowy (losowy z puli)
    uv run python tools/api.py run base --test base_p03
    uv run python tools/api.py flag                   # wszystkie niezaliczone testy bazowe
    uv run python tools/api.py best L5 --test L5_p02  # pełna moc, ponawianie do oceny 1.0
    uv run python tools/api.py sweep K5 K19 L1        # wszystkie testy podanych warunków
    uv run python tools/api.py sweep                  # wszystkie testy z puli API
    uv run python tools/api.py --remote user@host sweep base   # solver liczy na innej maszynie (ssh)

Z opcją --remote klucz i rozmowa z API zostają na tym komputerze, a sam solver uruchamia się
przez ssh w kontenerze `terminarz` (2 rdzenie, 1 GB) na wskazanej maszynie.

Klucz zespołu: zmienna PZPN_API_KEY albo plik key.txt w katalogu projektu (poza
repozytorium). Każdy pobrany test, wynik i werdykt zostają w runs/<czas>_<test>/,
więc testy z API można potem powtarzać lokalnie.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URL = "https://hackathon-api.laczynaspilka.pl"
MIN_INTERVAL = 1.2  # limit API: średnio jedno zapytanie na sekundę
_last_call = 0.0


def api_key() -> str:
    key = os.environ.get("PZPN_API_KEY", "").strip()
    if not key and (ROOT / "key.txt").exists():
        key = (ROOT / "key.txt").read_text(encoding="utf-8").strip()
    if not key:
        raise SystemExit("brak klucza: ustaw PZPN_API_KEY albo zapisz klucz w key.txt")
    return key


def call(base: str, path: str, method: str = "GET", body: bytes | None = None, auth: bool = True) -> dict:
    global _last_call
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["X-API-Key"] = api_key()
    for _ in range(6):
        wait = _last_call + MIN_INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call = time.monotonic()
        req = urllib.request.Request(base + path, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")
            if e.code == 429:
                pause = float(e.headers.get("Retry-After") or 2)
                print(f"  limit zapytań, czekam {pause:g} s")
                time.sleep(pause)
                continue
            raise SystemExit(f"HTTP {e.code} dla {method} {path.split('?')[0]}: {detail[:300]}") from None
    raise SystemExit("API wciąż odpowiada 429; spróbuj później")


def run_one(args, kind: str, test: str | None) -> dict:
    q = {"kind": kind, **({"test": test} if test else {})}
    task = call(args.url, f"/task?{urllib.parse.urlencode(q)}")
    fetched = time.monotonic()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    run_dir = ROOT / "runs" / f"{stamp}_{task['test']}"
    run_dir.mkdir(parents=True, exist_ok=True)
    inp, out = run_dir / "input.json", run_dir / "result.json"
    inp.write_text(json.dumps(task["data"], ensure_ascii=False, indent=1), encoding="utf-8")

    ttl = float(task.get("ttl_seconds", 60))
    short = ttl <= 20  # testy etapu 2: 20 s razem z przesłaniem danych
    time_limit = args.time_limit
    if time_limit is None:  # limit API obejmuje też przesłanie danych, więc zostawiamy zapas
        time_limit = ttl - (4.5 if short else 10.0)
    options = (["--time-limit", str(time_limit)] if time_limit is not None else []) + \
              (["--workers", str(args.workers)] if args.workers is not None else [])
    wait = max(1.0, ttl - (2.0 if short else 6.0))
    if args.remote:
        # Dane idą na standardowe wejście, wynik wraca standardowym wyjściem; na zdalnej maszynie
        # zostaje tylko katalog tymczasowy na czas jednego testu.
        script = ("d=$(mktemp -d) && chmod 777 $d && cat > $d/input.json && chmod 644 $d/input.json && "
                  "docker run --rm --network=none --cpus=2 --memory=1g --pids-limit=128 --user 10000 --read-only "
                  "--tmpfs /tmp:size=64m -v $d:/work " + args.image + " --input /work/input.json --output /work/result.json "
                  + " ".join(options) + " >&2; cat $d/result.json; rm -rf $d")
        try:
            proc = subprocess.run(["ssh", "-o", "BatchMode=yes", args.remote, script], input=inp.read_bytes(),
                                  capture_output=True, timeout=wait)
            (run_dir / "solver.log").write_bytes(proc.stderr)
            if proc.stdout.strip():
                out.write_bytes(proc.stdout)
        except subprocess.TimeoutExpired as e:
            (run_dir / "solver.log").write_bytes(e.stderr or b"")
            print("  zdalny solver nie odpowiedział w czasie")
    else:
        cmd = [sys.executable, "-m", "terminarz.cli", "--input", str(inp), "--output", str(out)] + options
        try:
            proc = subprocess.run(cmd, cwd=ROOT / "src", capture_output=True, text=True, timeout=wait)
            (run_dir / "solver.log").write_text(proc.stderr, encoding="utf-8")
        except subprocess.TimeoutExpired as e:
            (run_dir / "solver.log").write_text(str(e.stderr or ""), encoding="utf-8")
            print("  solver nie skończył w czasie; wysyłam to, co zdążył zapisać")
    solved = time.monotonic() - fetched

    body = out.read_bytes() if out.exists() else b'{"status": "UNKNOWN"}'
    rep = call(args.url, f"/result?token={urllib.parse.quote(task['token'])}", "POST", body)
    (run_dir / "verdict.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")

    status = json.loads(body).get("status")
    conds = {c: v.get("score") for c, v in (rep.get("conditions") or {}).items()}
    breaks = f", przerwy {rep['breaks']}" if rep.get("breaks") is not None else ""
    if rep.get("changed_matches") is not None:
        breaks += f", zmienione mecze {rep['changed_matches']}"
    print(f"{task['test']:<10} {rep['verdict']:<5} {status:<18} {solved:5.1f} s{breaks}  {conds or ''}  {rep['summary']}")
    for e in (rep.get("errors") or [])[:10]:
        print("    " + e)
    for w in (rep.get("warnings") or [])[:5]:
        print("    uwaga: " + w)
    return rep


def show_status(st: dict) -> None:
    base = st.get("base_tests", {})
    print(f"zespół: {st.get('team')}   flaga: {'TAK' if st.get('flag') else 'nie'}   "
          f"testy bazowe: {sum(base.values())} / {len(base)}")
    print(f"punkty (podgląd): {st.get('points_preview')}   bez flagi: {st.get('points_without_flag')}")
    for code, c in (st.get("conditions") or {}).items():
        print(f"  {code:<4} {c.get('passed')} / {c.get('tests')}   {c.get('points')} / {c.get('max_points')} pkt")


def main() -> int:
    ap = argparse.ArgumentParser(prog="api.py")
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--time-limit", type=float, default=None, help="budżet czasu solvera w sekundach")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--remote", help="user@host: solver w kontenerze na tej maszynie, przez ssh")
    ap.add_argument("--image", default="terminarz", help="obraz Dockera używany z --remote")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("kinds")
    p = sub.add_parser("run")
    p.add_argument("kind")
    p.add_argument("--test")
    p.add_argument("--repeat", type=int, default=1)
    sub.add_parser("flag")
    p = sub.add_parser("best", help="ponawiaj test z pełną mocą, aż wszystkie oceniane warunki dostaną 1.0")
    p.add_argument("kind")
    p.add_argument("--test", required=True)
    p.add_argument("--attempts", type=int, default=5)
    p = sub.add_parser("sweep")
    p.add_argument("kinds", nargs="*")
    args = ap.parse_args()

    if args.cmd == "status":
        show_status(call(args.url, "/status"))
    elif args.cmd == "kinds":
        print(json.dumps(call(args.url, "/kinds", auth=False), ensure_ascii=False))
    elif args.cmd == "run":
        for _ in range(args.repeat):
            run_one(args, args.kind, args.test)
    elif args.cmd == "flag":
        st = call(args.url, "/status")
        todo = [t for t, done in st.get("base_tests", {}).items() if not done]
        for t in todo:
            run_one(args, "base", t)
        show_status(call(args.url, "/status"))
    elif args.cmd == "best":
        # Pełna moc: wszystkie rdzenie i tyle czasu, ile zostawia 60-sekundowy token API.
        args.workers = args.workers or os.cpu_count() or 8
        args.full_power = True
        for attempt in range(1, args.attempts + 1):
            rep = run_one(args, args.kind, args.test)
            scores = [c.get("score") for c in (rep.get("conditions") or {}).values()]
            if rep.get("verdict") == "PASS" and all(sc == 1.0 for sc in scores):
                print(f"komplet w próbie {attempt}")
                break
        else:
            print(f"bez kompletu po {args.attempts} próbach (API liczy najlepszą)")
        show_status(call(args.url, "/status"))
    elif args.cmd == "sweep":
        pool = call(args.url, "/kinds", auth=False)
        for kind in (args.kinds or list(pool)):
            for i in range(1, pool.get(kind, 0) + 1):
                run_one(args, kind, f"{kind}_p{i:02d}")
        show_status(call(args.url, "/status"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
