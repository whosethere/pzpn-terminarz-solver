"""Ustawienia V6. TERMINARZ_V6=0 przywraca strategie V5."""
from __future__ import annotations

import os

from .instance import Instance

ENABLED = os.getenv("TERMINARZ_V6", "1") != "0"
K3_SINGLE_V3 = ENABLED and os.getenv("TERMINARZ_K3_SINGLE_V3", "1") != "0"
K23_PAIRS = os.getenv("TERMINARZ_K23_PAIRS", "auto") if ENABLED else "0"
K23_SLOTS = ENABLED and os.getenv("TERMINARZ_K23_SLOTS", "1") != "0"
K23_TWO_ROUNDS = ENABLED and os.getenv("TERMINARZ_K23_TWO_ROUNDS", "1") != "0"


def use_repair_pairs(inst: Instance) -> bool:
    """Domyślnie eksperyment dotyczy dużych lig z pauzami. 1 rozszerza go na pozostałe."""
    return K23_PAIRS == "1" or (K23_PAIRS == "auto" and inst.has_byes and inst.n >= 21)
