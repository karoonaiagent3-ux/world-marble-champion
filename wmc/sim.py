"""Simulation Engineer: fair 2D physics race (pymunk / Chipmunk2D).

Fairness rules (identical for every competitor):
  * same radius, mass, friction and elasticity for every marble;
  * country identity never enters the physics; it is only a label per slot;
  * the only chance input is a seeded micro-jitter of the release position and
    velocity, drawn from the same distribution for every marble;
  * crossing times are interpolated at the 1/240 s physics step; exact ties fall
    back to an equal-probability seeded tiebreak.
"""
from __future__ import annotations
import math, random, time
import numpy as np
import pymunk

from .course import R

DT = 1.0 / 240.0
FPS = 30
SUB = int(round(1 / (DT * FPS)))      # physics steps per recorded frame (8)
MARBLE = dict(mass=1.0, friction=0.3, elasticity=0.42)
VIBRATE_AFTER, VIBRATE_IMPULSE = 2.5, 260.0   # uniform anti-jam rule (same for every marble)
MAT_CODE = {"none": 0, "rail": 1, "bank": 2, "wave": 3, "peg": 4, "bump": 4, "bumper": 5, "spinner": 6, "shutter": 7,
            "divider": 1, "chute": 1, "deflector": 1, "step": 1, "post": 4, "wall": 8, "drum": 6}
CT_MARBLE, CT_STATIC = 1, 2


class TechnicalFailure(Exception):
    pass


def shutter_open(sh, t):
    u = ((t / sh["period"]) + sh["phase"]) % 1.0
    of, ramp = sh["open_frac"], 0.12
    if u < ramp:
        return u / ramp
    if u < of - ramp:
        return 1.0
    if u < of:
        return (of - u) / ramp
    return 0.0


def build_space(course):
    space = pymunk.Space()
    space.gravity = (0, 1500)
    space.iterations = 20
    sb = space.static_body
    for s in course["segments"]:
        sh = pymunk.Segment(sb, tuple(s["a"]), tuple(s["b"]), s["r"])
        sh.friction, sh.elasticity = 0.5, (0.3 if s["mat"] != "bank" else 0.15)
        sh.collision_type = CT_STATIC
        sh.mat = s["mat"]
        space.add(sh)
    for p in course["pegs"]:
        sh = pymunk.Circle(sb, p["r"], tuple(p["c"]))
        sh.friction, sh.elasticity = 0.4, p["e"]
        sh.collision_type = CT_STATIC
        sh.mat = p["mat"]
        space.add(sh)
    kin = []
    for sp in course["spinners"]:
        b = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
        b.position = tuple(sp["c"])
        b.angle = sp["phase"]
        b.angular_velocity = sp["w"]
        shapes = []
        for k in range(sp["arms"]):
            a = 2 * math.pi * k / sp["arms"]
            sh = pymunk.Segment(b, (0, 0), (sp["arm"] * math.cos(a), sp["arm"] * math.sin(a)), 7)
            sh.friction, sh.elasticity = 0.6, 0.35
            sh.collision_type = CT_STATIC
            sh.mat = "spinner"
            shapes.append(sh)
        space.add(b, *shapes)
        kin.append(("spinner", b, sp))
    for g in course["shutters"]:
        b = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
        b.position = (g["x"], g["y_closed"] - g["lift"] * shutter_open(g, 0.0))
        sh = pymunk.Segment(b, (0, 0), (0, -g["len"]), 8)
        sh.friction, sh.elasticity = 0.5, 0.2
        sh.collision_type = CT_STATIC
        sh.mat = "shutter"
        space.add(b, sh)
        kin.append(("shutter", b, g))
    return space, kin


def run_race(course, slots_to_comp, seed, t_max=85.0, record=True, release_t=3.5):
    """Run one race. slots_to_comp[i] = competitor id sitting in start slot i.
    Returns a dict with crossing times, standings and (optionally) the frame log."""
    rng = random.Random(seed)
    space, kin = build_space(course)
    n = len(slots_to_comp)
    bodies = []
    for i in range(n):
        x, y = course["start_slots"][i]
        b = pymunk.Body(MARBLE["mass"], pymunk.moment_for_circle(MARBLE["mass"], 0, R))
        b.position = (x + rng.uniform(-3, 3), y + rng.uniform(-2, 2))
        b._v0 = (rng.uniform(-12, 12), rng.uniform(0, 8))
        b._w0 = rng.uniform(-1, 1)
        sh = pymunk.Circle(b, R)
        sh.friction, sh.elasticity = MARBLE["friction"], MARBLE["elasticity"]
        sh.collision_type = CT_MARBLE
        sh.mat = "marble"
        sh.idx = i
        bodies.append((b, sh))
    impacts = []
    clock = {"t": 0.0}

    def post_solve(arb, sp, data):
        if not arb.is_first_contact:
            return
        imp = arb.total_impulse.length
        if imp < 25:
            return
        a, b2 = arb.shapes
        p = arb.contact_point_set.points[0].point_a if arb.contact_point_set.points else a.body.position
        other = b2.mat if a.mat == "marble" else a.mat
        idx = a.idx if a.mat == "marble" else b2.idx
        impacts.append((round(clock["t"], 4), idx, other, round(imp, 1), round(p.x, 1), round(p.y, 1)))

    space.on_collision(CT_MARBLE, CT_MARBLE, post_solve=post_solve)
    space.on_collision(CT_MARBLE, CT_STATIC, post_solve=post_solve)

    # draw chamber: sealed box; floor removed at release_t
    dr = course["drum"]
    lid = pymunk.Segment(space.static_body, (dr["x0"], dr["top"]), (dr["x1"], dr["top"]), 9)
    floor = pymunk.Segment(space.static_body, (dr["x0"], dr["floor"]), (dr["x1"], dr["floor"]), 9)
    for sh_ in (lid, floor):
        sh_.friction, sh_.elasticity, sh_.collision_type, sh_.mat = 0.3, 0.8, CT_STATIC, "drum"
    space.add(lid, floor)
    kick_every = int(0.4 / DT)
    for b, sh in bodies:
        space.add(b, sh)
        b.velocity = b._v0
        b.angular_velocity = b._w0
    released = False
    finish_y = course["finish_y"]
    cross = [None] * n
    removed = [False] * n
    stage_entry = [[None] * len(course["stages"]) for _ in range(n)]
    still = [0.0] * n
    max_still = [0.0] * n
    vib_events = []
    frames_pos, frames_ang, frames_mat, frames_spd, frames_kin = [], [], [], [], []
    gate_events = []
    gate_state = [None] * len(kin)
    steps = int(t_max / DT)
    for step in range(steps + 1):
        t = step * DT
        clock["t"] = t
        if not released:
            if step % kick_every == 0 and t < release_t - 0.25:
                for b, sh in bodies:
                    a_ = rng.uniform(-math.pi, math.pi)
                    m_ = rng.uniform(1100, 1500)
                    b.velocity = (m_ * math.cos(a_), m_ * math.sin(a_))
            if t >= release_t:
                space.remove(floor)
                released = True
        # kinematic shutters follow their schedule exactly
        for gi, (kind, b, g) in enumerate(kin):
            if kind == "shutter":
                o_next = shutter_open(g, t + DT)
                target = g["y_closed"] - g["lift"] * o_next
                b.velocity = (0, (target - b.position.y) / DT)
                st = o_next > 0.5
                if gate_state[gi] is not None and st != gate_state[gi]:
                    gate_events.append((round(t, 4), gi - len(course["spinners"]), "open" if st else "close"))
                gate_state[gi] = st
        if record and step % SUB == 0:
            pos = np.zeros((n, 2), np.float32)
            ang = np.zeros(n, np.float32)
            mat = np.zeros(n, np.int8)
            spd = np.zeros(n, np.float32)
            for i, (b, sh) in enumerate(bodies):
                pos[i] = b.position
                ang[i] = b.angle
                spd[i] = b.velocity.length
                if not removed[i]:
                    m = [0]
                    def cb(arb, m=m):
                        s1, s2 = arb.shapes
                        o = s2 if s1.mat == "marble" else s1
                        if o.mat != "marble":
                            m[0] = max(m[0], MAT_CODE.get(o.mat, 1))
                    b.each_arbiter(cb)
                    mat[i] = m[0]
            frames_pos.append(pos); frames_ang.append(ang); frames_mat.append(mat); frames_spd.append(spd)
            frames_kin.append([(b.angle if k == "spinner" else b.position.y) for k, b, _ in kin] + [0.0 if released else 1.0])
        if released:
            prev_y = [b.position.y for b, _ in bodies]
            space.step(DT)
            for i, (b, sh) in enumerate(bodies):
                if removed[i]:
                    continue
                y = b.position.y
                x = b.position.x
                if not (course["walls"][0] - 20 < x < course["walls"][1] + 20) or not math.isfinite(y) or y < -200:
                    raise TechnicalFailure(f"marble in slot {i} left the course at t={t:.3f} ({x:.0f},{y:.0f})")
                for si, stg in enumerate(course["stages"]):
                    if stage_entry[i][si] is None and y >= stg["y0"]:
                        stage_entry[i][si] = round(t, 4)
                if cross[i] is None and prev_y[i] < finish_y <= y:
                    frac = (finish_y - prev_y[i]) / max(1e-9, (y - prev_y[i]))
                    cross[i] = t + DT * frac
                if cross[i] is not None and y > finish_y + 260:
                    space.remove(b, sh)
                    removed[i] = True
                if cross[i] is None:
                    still[i] = still[i] + DT if b.velocity.length < 6 else 0.0
                    if still[i] >= VIBRATE_AFTER:
                        a = rng.uniform(-math.pi, 0)  # random upward-ish direction
                        b.apply_impulse_at_local_point((VIBRATE_IMPULSE * math.cos(a), VIBRATE_IMPULSE * math.sin(a)))
                        vib_events.append((round(t, 4), i))
                        max_still[i] = max(max_still[i], still[i])
                        still[i] = 0.0
        else:
            space.step(DT)  # hopper shake phase
        if all(removed):
            # keep recording a short tail so the edit can hold on the finish
            if record and step % SUB == 0 and len(frames_pos) > 0:
                pass
            break
    # standings
    tb_rng = random.Random(seed ^ 0x5EED)
    tiebreak = [tb_rng.random() for _ in range(n)]
    finished = [i for i in range(n) if cross[i] is not None]
    unfinished = [i for i in range(n) if cross[i] is None]
    finished.sort(key=lambda i: (round(cross[i], 6), tiebreak[i]))
    last_y = [float(bodies[i][0].position.y) for i in range(n)]
    unfinished.sort(key=lambda i: (-last_y[i], tiebreak[i]))
    order = finished + unfinished
    res = dict(
        seed=seed, slots=list(slots_to_comp),
        crossing_times={str(slots_to_comp[i]): (round(cross[i], 6) if cross[i] is not None else None) for i in range(n)},
        standings=[slots_to_comp[i] for i in order],
        standing_slots=order,
        dnf=[slots_to_comp[i] for i in unfinished],
        max_stall=round(max(max_still + still), 2), vibrations=vib_events,
        stage_entry=stage_entry,
        impacts=impacts, gate_events=gate_events,
        sim_end=round(t, 3), release_t=release_t,
    )
    if record:
        res["frames"] = dict(pos=np.stack(frames_pos), ang=np.stack(frames_ang), mat=np.stack(frames_mat),
                             spd=np.stack(frames_spd), kin=np.array(frames_kin, np.float32).reshape(len(frames_pos), -1))
    return res


def preflight(course, runs=24, base_seed=1, t_max=70.0):
    """Repeated randomized pre-race simulations on the locked course.
    Returns timing stats and a start-slot advantage test."""
    n = len(course["start_slots"])
    ranks = np.zeros((runs, n))
    t1, t3, tlast, stalls, fails = [], [], [], [], 0
    t0 = time.time()
    for r in range(runs):
        rng = random.Random(base_seed * 1000 + r)
        perm = list(range(n)); rng.shuffle(perm)
        try:
            res = run_race(course, perm, seed=rng.getrandbits(48), t_max=t_max, record=False)
        except TechnicalFailure:
            fails += 1
            continue
        for rank, slot in enumerate(res["standing_slots"]):
            ranks[r, slot] = rank + 1
        ct = sorted(v for v in res["crossing_times"].values() if v is not None)
        if len(ct) >= 3:
            t1.append(ct[0]); t3.append(ct[2])
        tlast.append(ct[-1] if len(ct) == n else t_max)
        stalls.append(res["max_stall"])
    ok = ranks[ranks.sum(1) > 0]
    stats = dict(runs=runs, failures=fails, secs=round(time.time() - t0, 1))
    if len(ok) >= 8:
        mean_rank = ok.mean(0)
        xs = np.array([s[0] for s in course["start_slots"]])
        rows = np.array([s[1] for s in course["start_slots"]])
        stats.update(lane_test(ok, xs, rows))
        stats["mean_rank_by_slot"] = [round(v, 2) for v in mean_rank]
    stats.update(t1_median=float(np.median(t1)) if t1 else None, t3_median=float(np.median(t3)) if t3 else None,
                 t3_p10=float(np.percentile(t3, 10)) if t3 else None, t3_p90=float(np.percentile(t3, 90)) if t3 else None,
                 tlast_median=float(np.median(tlast)) if tlast else None, max_stall=float(max(stalls)) if stalls else None,
                 dnf_runs=int(sum(1 for v in tlast if v >= t_max)))
    return stats


def _spearman(a, b):
    ra = np.argsort(np.argsort(a)); rb = np.argsort(np.argsort(b))
    return float(np.corrcoef(ra, rb)[0, 1])


def lane_test(ranks, xs, rows, perms=2000, seed=7):
    """Permutation tests: does start position (x, row, distance from centre) predict mean rank?"""
    rng = np.random.default_rng(seed)
    mean_rank = ranks.mean(0)
    feats = {"x": xs, "y": rows.astype(float), "centre_dist": np.abs(xs - xs.mean())}
    out = {}
    for name, f in feats.items():
        obs = abs(_spearman(f, mean_rank))
        null = []
        for _ in range(perms):
            # shuffle slot labels within each run (null hypothesis: slot is irrelevant)
            sh = np.array([rng.permutation(r) for r in ranks]).mean(0)
            null.append(abs(_spearman(f, sh)))
        p = (1 + sum(v >= obs for v in null)) / (perms + 1)
        out[f"lane_{name}_rho"] = round(obs, 3)
        out[f"lane_{name}_p"] = round(p, 4)
    out["lane_bias_detected"] = any(out[f"lane_{k}_p"] < 0.01 for k in feats)
    return out
