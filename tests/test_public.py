"""Testy jawne jury dla 8 drużyn: solver + walidator jury z pakietu."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "pakiet"
sys.path.insert(0, str(PACKAGE))

from validator.core import validate  # noqa: E402

from terminarz.solver import solve  # noqa: E402

INDEX = [t for t in json.loads((PACKAGE / "tests" / "index.json").read_text(encoding="utf-8"))
         if t["teams"] == 8]


def _load(rel: str):
    return json.loads((PACKAGE / "tests" / rel).read_text(encoding="utf-8"))


@pytest.mark.parametrize("test", INDEX, ids=[t["test"] for t in INDEX])
def test_public(test):
    inp, exp = _load(test["input"]), _load(test["expected"])
    published = []
    result = solve(inp, published.append, time_limit=7, workers=4)
    assert result is published[-1]
    rep = validate(inp, result, exp)
    assert rep["verdict"] == "PASS", rep["errors"] or rep["summary"]
    assert result["status"] == exp["status"]
    for code, cond in rep["conditions"].items():
        if code in ("K6", "K7", "K8", "K19", "K20"):
            assert cond["score"] == 1.0, (code, cond["details"])
    if exp["status"] == "INFEASIBLE_PROVEN" and exp.get("minimal_conflicts_complete"):
        assert sorted(result["conflict"]) in [sorted(c) for c in exp["minimal_conflicts"]]


def test_odd_teams_without_byes_is_invalid_input():
    result = solve({"teams": ["A", "B", "C"], "legs": 1}, lambda r: None)
    assert result["status"] == "INVALID_INPUT" and result["reason"]
