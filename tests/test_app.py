"""Aplikacja operatora (app/server.py): serwer uruchamia solver i oddaje wynik z werdyktem walidatora."""
from __future__ import annotations

import importlib.util
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def app():
    spec = importlib.util.spec_from_file_location("app_server", ROOT / "app" / "server.py")
    module = importlib.util.module_from_spec(spec)
    import sys
    sys.modules["app_server"] = module
    spec.loader.exec_module(module)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    if module.State.job is not None:
        module.State.job.stop()


def call(base: str, path: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def run(base: str, data: dict, rules: list[str] | None = None) -> dict:
    job = call(base, "/api/solve", {"data": data, "seconds": 3, "rules": rules or []})
    for _ in range(100):
        snap = call(base, f"/api/job?id={job['id']}")
        if not snap["running"]:
            return snap
        time.sleep(0.1)
    raise AssertionError("solver nie skończył w czasie")


def scenario(base: str, name: str) -> dict:
    return next(s["data"] for s in call(base, "/api/scenarios") if s["id"] == name)


def test_page_and_scenarios(app):
    with urllib.request.urlopen(app + "/", timeout=10) as r:
        assert "Terminarz ligi" in r.read().decode("utf-8")
    assert {s["id"] for s in call(app, "/api/scenarios")} >= {"liga16", "sprzecznosc", "sezon", "liga8"}


def test_schedule_is_confirmed_by_jury_validator(app):
    snap = run(app, scenario(app, "liga8"))
    assert snap["result"]["status"] == "FEASIBLE"
    assert snap["check"]["verdict"] == "PASS"


def test_conflict_and_repair(app):
    snap = run(app, scenario(app, "sprzecznosc"), ["K21"])
    assert snap["result"]["status"] == "INFEASIBLE_PROVEN"
    assert sorted(snap["result"]["conflict"]) == ["TV1", "TV3", "TV4", "TV5"]
    assert len(snap["result"]["repair"]["remove"]) == 1


def test_saved_schedules_roundtrip(app, tmp_path, monkeypatch):
    import sys
    monkeypatch.setattr(sys.modules["app_server"].State, "data_dir", tmp_path)
    doc = {"id": "liga-testowa-0001", "name": "Liga testowa", "season": "2026/27", "updated": "2026-12-13T02:00:00Z",
           "data": scenario(app, "liga8"), "notes": {"TV1": "mecz otwarcia"}, "newIds": [], "result": None}
    assert call(app, "/api/schedules") == []
    call(app, "/api/schedules/save", {"doc": doc})
    assert call(app, "/api/schedules") == [dict(doc, versions=0)]
    assert (tmp_path / "terminarze.db").exists()  # zapis trafia do lokalnej bazy SQLite
    # wersje: każdy ułożony terminarz z warunkami, numerowane po kolei, z możliwością odczytu
    snapshot = {"data": doc["data"], "notes": {}, "newIds": [], "result": {"matches": []}}
    first = call(app, "/api/versions/add", {"schedule": doc["id"], "version": {
        "created": "2026-12-13T02:01:00Z", "label": "Pierwsze ułożenie", "summary": "6 przerw", "key": "k1", "snapshot": snapshot}})
    second = call(app, "/api/versions/add", {"schedule": doc["id"], "version": {
        "created": "2026-12-13T02:02:00Z", "label": "Dodano: Telewizja", "summary": "8 przerw", "key": "k2", "snapshot": snapshot}})
    assert (first["no"], second["no"]) == (1, 2)
    listed = call(app, f"/api/versions?schedule={doc['id']}")
    assert [(v["no"], v["label"], v["key"]) for v in listed] == [(1, "Pierwsze ułożenie", "k1"), (2, "Dodano: Telewizja", "k2")]
    assert call(app, f"/api/version?id={second['id']}")["snapshot"] == snapshot
    assert call(app, "/api/schedules")[0]["versions"] == 2
    with pytest.raises(urllib.error.HTTPError):  # wersja musi należeć do istniejącego terminarza
        call(app, "/api/versions/add", {"schedule": "nie-ma-takiego-0001", "version": {"snapshot": snapshot}})
    with pytest.raises(urllib.error.HTTPError):  # identyfikator nie może wskazać pliku poza katalogiem
        call(app, "/api/schedules/save", {"doc": dict(doc, id="../../etc/passwd")})
    call(app, "/api/schedules/delete", {"id": doc["id"]})
    assert call(app, "/api/schedules") == []
    assert call(app, f"/api/versions?schedule={doc['id']}") == []  # wersje znikają razem z terminarzem


def test_old_json_files_move_into_database(app, tmp_path, monkeypatch):
    import sys
    monkeypatch.setattr(sys.modules["app_server"].State, "data_dir", tmp_path)
    old = {"id": "stary-plik-0001", "name": "Stary", "season": "", "updated": "2026-12-13T01:00:00Z", "data": scenario(app, "liga8")}
    (tmp_path / "stary-plik-0001.json").write_text(json.dumps(old), encoding="utf-8")
    assert [d["id"] for d in call(app, "/api/schedules")] == ["stary-plik-0001"]
    assert not (tmp_path / "stary-plik-0001.json").exists() and (tmp_path / "przeniesione" / "stary-plik-0001.json").exists()
