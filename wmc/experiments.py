"""Analytics & Improvement Agent (production side): one creative variable per week.

Variables only touch presentation (camera, cover, audio balance, pacing of
graphics). They can never touch course physics, seeds, slot draws or results.
"""
from __future__ import annotations
import datetime as dt, json, os

ALLOWED = {"close_zoom"}          # implemented presentation variables; add more here as they are built
DEFAULT = {"variable": None}


def plan_for(date: str, path="experiments.json"):
    if not os.path.exists(path):
        return DEFAULT
    plan = json.load(open(path))
    y, w, _ = dt.date.fromisoformat(date).isocalendar()
    exp = plan.get(f"{y}-W{w:02d}", DEFAULT)
    if exp.get("variable") and exp["variable"] not in ALLOWED:
        raise ValueError(f"experiment variable {exp['variable']} is not a presentation variable")
    return exp


def arm_for(date: str, ep_index: int, exp):
    if not exp.get("variable"):
        return None, None
    day = dt.date.fromisoformat(date).toordinal()
    arm = "A" if (day + ep_index) % 2 == 0 else "B"      # balanced across slots over the week
    return arm, exp["arms"][arm]
