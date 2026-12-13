"""Aplikacja operatora (K31): serwer lokalny bez dodatkowych bibliotek.

    uv run python app/server.py            # http://127.0.0.1:8787

Serwer podaje jedną stronę (index.html) i uruchamia solver dokładnie tak jak jury:
`python -m terminarz.cli --input ... --output ...`. Plik wyniku solver nadpisuje po każdej
poprawie, więc strona odpytuje serwer i pokazuje postęp na żywo. Aplikacja nie jest częścią
obrazu Dockera do oceny (Dockerfile kopiuje tylko `src`).
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

APP = Path(__file__).resolve().parent
ROOT = APP.parent
MAX_BODY = 8 * 1024 * 1024
KILL_GRACE_SECONDS = 4.0  # solver kończy sam w swoim budżecie; to tylko bezpiecznik

SCENARIOS = [
    ("liga16", "Liga 16 drużyn", "16 drużyn, jedna runda, wybory telewizji i pary bezpieczeństwa."),
    ("sprzecznosc", "Sprzeczne warunki", "8 drużyn: wybory telewizji, których nie da się pogodzić."),
    ("sezon", "Zmiana w trakcie sezonu", "16 drużyn po sześciu kolejkach: dochodzi nowy wybór telewizji."),
    ("liga8", "Liga 8 drużyn", "Mały przykład do szybkich prób."),
]

DOC_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


SCHEMA = """
CREATE TABLE IF NOT EXISTS schedules (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, season TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    schedule_id TEXT NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    no INTEGER NOT NULL, created TEXT NOT NULL, label TEXT NOT NULL, summary TEXT NOT NULL,
    state_key TEXT NOT NULL, snapshot TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS versions_by_schedule ON versions (schedule_id, no);
"""


def database(folder: Path) -> sqlite3.Connection:
    """Lokalna baza SQLite z terminarzami i ich wersjami (plik terminarze.db w katalogu danych).

    Tabela `schedules` trzyma stan roboczy terminarza (liga, warunki, ostatni wynik), a `versions`
    każdy ułożony terminarz razem z warunkami, dla których powstał: do wersji można wrócić.
    Pliki JSON z wcześniejszej wersji aplikacji są przy pierwszym otwarciu przenoszone do bazy.
    """
    folder.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(folder / "terminarze.db"), timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    for path in folder.glob("*.json"):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and doc.get("id") == path.stem and isinstance(doc.get("data"), dict):
                if con.execute("SELECT 1 FROM schedules WHERE id = ?", (doc["id"],)).fetchone() is None:
                    save_doc(con, doc)
            (folder / "przeniesione").mkdir(exist_ok=True)
            path.replace(folder / "przeniesione" / path.name)
        except (OSError, ValueError):
            continue
    return con


def list_docs(con: sqlite3.Connection) -> list[dict]:
    """Zapisane terminarze operatora, najnowsze najpierw, każdy z liczbą wersji."""
    rows = con.execute("SELECT s.doc, (SELECT COUNT(*) FROM versions v WHERE v.schedule_id = s.id) AS n "
                       "FROM schedules s ORDER BY s.updated DESC").fetchall()
    return [dict(json.loads(r["doc"]), versions=r["n"]) for r in rows]


def save_doc(con: sqlite3.Connection, doc: dict) -> None:
    with con:
        con.execute("INSERT INTO schedules (id, name, season, updated, doc) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET name = excluded.name, season = excluded.season, "
                    "updated = excluded.updated, doc = excluded.doc",
                    (doc["id"], doc["name"], str(doc.get("season", "")), str(doc.get("updated", "")),
                     json.dumps(doc, ensure_ascii=False)))


def list_versions(con: sqlite3.Connection, schedule_id: str) -> list[dict]:
    rows = con.execute("SELECT id, no, created, label, summary, state_key FROM versions WHERE schedule_id = ? ORDER BY no",
                       (schedule_id,)).fetchall()
    return [{"id": r["id"], "no": r["no"], "created": r["created"], "label": r["label"], "summary": r["summary"],
             "key": r["state_key"]} for r in rows]


def add_version(con: sqlite3.Connection, schedule_id: str, version: dict) -> dict:
    with con:
        no = con.execute("SELECT COALESCE(MAX(no), 0) + 1 FROM versions WHERE schedule_id = ?", (schedule_id,)).fetchone()[0]
        cur = con.execute("INSERT INTO versions (schedule_id, no, created, label, summary, state_key, snapshot) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?)",
                          (schedule_id, no, str(version.get("created", "")), str(version.get("label", "")),
                           str(version.get("summary", "")), str(version.get("key", "")),
                           json.dumps(version["snapshot"], ensure_ascii=False)))
    return {"id": cur.lastrowid, "no": no}


sys.path.insert(0, str(ROOT / "pakiet"))
try:  # walidator jury: niezależne potwierdzenie wyniku; aplikacja działa też bez niego
    from validator.core import validate as jury_validate
except Exception:  # pragma: no cover - brak pakietu jury
    jury_validate = None


def data_for_validator(data: dict) -> dict | None:
    """Dane, na których walidator jury może potwierdzić wynik (None: tego przypadku nie obejmuje).

    Walidator zna zmianę w sezonie tylko dla jednej rundy i co najmniej jednej rozegranej kolejki.
    Zmianę bez rozegranych kolejek (tak aplikacja liczy przełożenie meczu przed sezonem) sprawdzamy
    więc jak zwykły terminarz: wszystkie warunki razem, bez liczenia zmian.
    """
    if data.get("mode") != "in_season":
        return data
    if data.get("legs", 1) != 1:
        return None
    if data.get("played_rounds"):
        return data
    plain = {k: v for k, v in data.items() if k not in ("mode", "played_rounds", "previous_schedule", "new_tv_picks", "change")}
    plain["tv_picks"] = list(data.get("tv_picks") or []) + list(data.get("new_tv_picks") or [])
    plain["scored"] = [c for c in data.get("scored") or [] if c != "K23"]
    return plain


class Job:
    """Jedno uruchomienie solvera w osobnym procesie."""

    def __init__(self, data: dict, seconds: float, rules: list[str], workers: int | None, start: list | None = None):
        self.data = data
        self.dir = Path(tempfile.mkdtemp(prefix="terminarz_app_"))
        self.out = self.dir / "result.json"
        self.log = self.dir / "solver.log"
        inp = self.dir / "input.json"
        inp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        cmd = [sys.executable, "-m", "terminarz.cli", "--input", str(inp), "--output", str(self.out),
               "--time-limit", f"{seconds:g}"]
        if rules:
            cmd += ["--rules", ",".join(rules)]
        if workers:
            cmd += ["--workers", str(workers)]
        if start:  # poprzedni terminarz jako punkt startowy: po małej zmianie warunków wynik zostaje blisko niego
            (self.dir / "start.json").write_text(json.dumps({"matches": start}, ensure_ascii=False), encoding="utf-8")
            cmd += ["--start", str(self.dir / "start.json")]
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
        # Te same ustawienia strategii co w obrazie Dockera (Dockerfile), żeby aplikacja pokazywała
        # dokładnie program oceniany przez jury.
        env.setdefault("TERMINARZ_K23_OPPONENTS", "0")
        env.setdefault("TERMINARZ_K23_BYE", "0")
        self.started = time.monotonic()
        self.deadline = self.started + seconds + KILL_GRACE_SECONDS
        self.finished: float | None = None
        self._logfile = open(self.log, "wb")
        self.proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=self._logfile)

    def running(self) -> bool:
        if self.proc.poll() is None:
            if time.monotonic() < self.deadline:
                return True
            self.proc.kill()
            self.proc.wait()
        if self.finished is None:
            self.finished = time.monotonic()
            self._logfile.close()
        return False

    def snapshot(self) -> dict:
        running = self.running()
        result = None
        try:
            result = json.loads(self.out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        try:
            lines = self.log.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        snap = {"running": running, "elapsed": round((self.finished or time.monotonic()) - self.started, 2),
                "result": result, "log": [ln.replace("[terminarz] ", "") for ln in lines[-12:]]}
        if not running:
            # Solver mówi w logu, czy zdążył skrócić konflikt i czy szukał naprawy: raport ma to powtórzyć.
            if any("not fully reduced" in ln for ln in lines):
                snap["reduced"] = False
            elif any("(irreducible)" in ln for ln in lines):
                snap["reduced"] = True
            snap["repair_tried"] = any("] repair:" in ln for ln in lines)
            if result is None:
                snap["result"] = {"status": "UNKNOWN", "reason": "solver nie zapisał wyniku"}
            elif result.get("status") == "FEASIBLE" and jury_validate is not None:
                try:
                    check_data = data_for_validator(self.data)
                    if check_data is None:
                        raise LookupError("walidator jury nie obejmuje zmiany w sezonie przy dwóch rundach")
                    rep = jury_validate(check_data, result)
                    snap["check"] = {"verdict": rep.get("verdict"), "errors": (rep.get("errors") or [])[:8],
                                     "breaks": rep.get("breaks"), "changed": rep.get("changed_matches")}
                except Exception as e:  # walidator nie zna reguł dodatkowych: brak werdyktu to nie błąd
                    snap["check"] = {"verdict": None, "errors": [f"{type(e).__name__}: {e}"]}
        return snap

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        self.running()
        shutil.rmtree(self.dir, ignore_errors=True)


class State:
    lock = threading.Lock()
    job: Job | None = None
    job_id = 0
    workers: int | None = None
    data_dir: Path = APP / "data"  # baza terminarzy operatora (poza repozytorium: .gitignore)


def load_scenarios() -> list[dict]:
    out = []
    for key, title, about in SCENARIOS:
        try:
            data = json.loads((APP / "scenarios" / f"{key}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({"id": key, "title": title, "about": about, "data": data})
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "TerminarzApp/1"

    def log_message(self, fmt: str, *args) -> None:  # cisza w konsoli: zostają tylko błędy
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path in ("/", "/index.html"):
            self._send(200, (APP / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif url.path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
        elif url.path == "/api/scenarios":
            self._json(load_scenarios())
        elif url.path == "/api/schedules":
            with State.lock, closing(database(State.data_dir)) as con:
                self._json(list_docs(con))
        elif url.path == "/api/versions":
            wanted = parse_qs(url.query).get("schedule", [""])[0]
            with State.lock, closing(database(State.data_dir)) as con:
                self._json(list_versions(con, wanted))
        elif url.path == "/api/version":
            wanted = parse_qs(url.query).get("id", [""])[0]
            with State.lock, closing(database(State.data_dir)) as con:
                row = con.execute("SELECT snapshot FROM versions WHERE id = ?", (wanted,)).fetchone()
            if row is None:
                self._json({"error": "nie ma takiej wersji"}, 404)
            else:
                self._json({"snapshot": json.loads(row["snapshot"])})
        elif url.path == "/api/job":
            with State.lock:
                job, jid = State.job, State.job_id
            wanted = parse_qs(url.query).get("id", [""])[0]
            if job is None or str(jid) != wanted:
                self._json({"error": "nie ma takiego zadania"}, 404)
            else:
                self._json(job.snapshot())
        else:
            self._json({"error": "nie ma takiej strony"}, 404)

    def do_POST(self) -> None:
        url = urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("pusty albo za duży plik danych")
            body = json.loads(self.rfile.read(length))
        except ValueError as e:
            self._json({"error": f"niepoprawne dane: {e}"}, 400)
            return
        if url.path == "/api/solve":
            data = body.get("data")
            if not isinstance(data, dict):
                self._json({"error": "brak danych ligi"}, 400)
                return
            try:
                seconds = min(120.0, max(1.0, float(body.get("seconds", 5))))
            except (TypeError, ValueError):
                seconds = 5.0
            rules = [r for r in body.get("rules", []) if isinstance(r, str) and r.isalnum()]
            with State.lock:
                if State.job is not None:
                    State.job.stop()
                start = body.get("start")
                State.job = Job(data, seconds, rules, State.workers, start if isinstance(start, list) else None)
                State.job_id += 1
                self._json({"id": State.job_id})
        elif url.path == "/api/schedules/save":
            doc = body.get("doc")
            if not (isinstance(doc, dict) and isinstance(doc.get("id"), str) and DOC_ID.match(doc["id"])
                    and isinstance(doc.get("data"), dict) and isinstance(doc.get("name"), str)):
                self._json({"error": "niepoprawny terminarz"}, 400)
                return
            with State.lock, closing(database(State.data_dir)) as con:
                save_doc(con, doc)
            self._json({"ok": True})
        elif url.path == "/api/versions/add":
            sid, version = body.get("schedule"), body.get("version")
            if not (isinstance(sid, str) and DOC_ID.match(sid) and isinstance(version, dict)
                    and isinstance(version.get("snapshot"), dict)):
                self._json({"error": "niepoprawna wersja"}, 400)
                return
            with State.lock, closing(database(State.data_dir)) as con:
                if con.execute("SELECT 1 FROM schedules WHERE id = ?", (sid,)).fetchone() is None:
                    self._json({"error": "nie ma takiego terminarza"}, 404)
                    return
                self._json(add_version(con, sid, version))
        elif url.path == "/api/schedules/delete":
            doc_id = body.get("id")
            if not (isinstance(doc_id, str) and DOC_ID.match(doc_id)):
                self._json({"error": "niepoprawny identyfikator"}, 400)
                return
            with State.lock, closing(database(State.data_dir)) as con, con:
                con.execute("DELETE FROM schedules WHERE id = ?", (doc_id,))  # wersje znikają razem z terminarzem
            self._json({"ok": True})
        elif url.path == "/api/cancel":
            with State.lock:
                if State.job is not None and State.job.proc.poll() is None:
                    State.job.proc.kill()
            self._json({"ok": True})
        else:
            self._json({"error": "nie ma takiej strony"}, 404)


def main() -> int:
    ap = argparse.ArgumentParser(description="Aplikacja operatora terminarza (lokalny serwer)")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--workers", type=int, default=None, help="wątki solvera (domyślnie jak w programie: 2)")
    ap.add_argument("--data", default=None, help="katalog na zapisane terminarze (domyślnie app/data)")
    args = ap.parse_args()
    State.workers = args.workers
    if args.data:
        State.data_dir = Path(args.data).resolve()
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Aplikacja operatora: http://{args.host}:{args.port}  (Ctrl+C kończy)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        with State.lock:
            if State.job is not None:
                State.job.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
