"""Searchable originality registry of every course ever locked.

Stores stage sequence, per-stage mechanics parameters and a quantised geometry
hash. Rejects: repeated stage sequences, repeated geometry (incl. recolours,
since theme is excluded from the hash), and near-duplicate stage parameter sets.
"""
from __future__ import annotations
import hashlib, json, os


def geometry_hash(c):
    q = lambda v: int(round(v / 20.0))
    segs = sorted((q(s["a"][0]), q(s["a"][1]), q(s["b"][0]), q(s["b"][1])) for s in c["segments"])
    pegs = sorted((q(p["c"][0]), q(p["c"][1]), q(p["r"])) for p in c["pegs"])
    spin = sorted((q(s["c"][0]), q(s["c"][1]), s["arms"]) for s in c["spinners"])
    gates = sorted((q(g["x"]), q(g["y_closed"])) for g in c["shutters"])
    return hashlib.sha256(json.dumps([segs, pegs, spin, gates]).encode()).hexdigest()[:20]


def _param_vec(p):
    return {k: v for k, v in p.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}


def _near(p1, p2, tol=0.06):
    if p1["type"] != p2["type"]:
        return False
    a, b = _param_vec(p1), _param_vec(p2)
    keys = set(a) & set(b)
    if not keys:
        return False
    return all(abs(a[k] - b[k]) <= tol * max(1e-9, abs(a[k]), abs(b[k])) for k in keys)


class Registry:
    def __init__(self, path):
        self.path = path
        self.rows = []
        if os.path.exists(path):
            with open(path) as f:
                self.rows = [json.loads(l) for l in f if l.strip()]

    def sequence_used(self, seq):
        return any(r["stage_types"] == list(seq) for r in self.rows)

    def check_original(self, c):
        gh = geometry_hash(c)
        for r in self.rows:
            if r["geometry_hash"] == gh:
                return False, f"geometry identical to {r['episode_id']}"
            if r["stage_types"] == c["stage_types"]:
                return False, f"stage sequence used by {r['episode_id']}"
            same = sum(1 for p in c["params"] for q in r["params"] if _near(p, q))
            if same >= 3:
                return False, f"{same} near-identical stages shared with {r['episode_id']}"
        return True, "ok"

    def add(self, c, episode_id, version):
        row = dict(episode_id=episode_id, course_version=version, stage_types=c["stage_types"], theme=c["theme"],
                   params=c["params"], geometry_hash=geometry_hash(c), design_seed=c["design_seed"], scale=c["scale"])
        self.rows.append(row)
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "a") as f:
            f.write(json.dumps(row) + "\n")

    def search(self, stage_type=None, theme=None, episode=None):
        out = self.rows
        if stage_type:
            out = [r for r in out if stage_type in r["stage_types"]]
        if theme:
            out = [r for r in out if r["theme"] == theme]
        if episode:
            out = [r for r in out if episode in r["episode_id"]]
        return out
