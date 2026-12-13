"""Przełączniki prób V5. TERMINARZ_V5=0 przywraca ścieżki V4."""
from __future__ import annotations

import os


def _enabled(name: str) -> bool:
    return os.getenv("TERMINARZ_V5", "1") != "0" and os.getenv("TERMINARZ_" + name, "1") != "0"


K3_BUDGET = _enabled("K3_BUDGET")
VENUE_PROPAGATION = _enabled("VENUE_PROPAGATION")
K3_ENDPOINTS = _enabled("K3_ENDPOINTS")
BREAK_FLOOR = _enabled("BREAK_FLOOR")
K23_OPPONENTS = _enabled("K23_OPPONENTS")
K23_BYE = _enabled("K23_BYE")
K3_SLOTS = _enabled("K3_SLOTS")
K3_CAPACITY = _enabled("K3_CAPACITY")
L5_EARLY = _enabled("L5_EARLY")
CORE_ONE_WORKER = _enabled("CORE_ONE_WORKER")
K3_SPLIT_TIME = _enabled("K3_SPLIT_TIME")
