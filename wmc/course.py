"""Race Designer: procedural multi-stage course generator.

A course is pure data (JSON-serialisable). Geometry comes from a *design seed*,
which is unrelated to the official race seed drawn after the course is locked.
World units are pixels at zoom 1.0; y grows downwards; the course column runs
between the walls at x=WALL_L and x=WALL_R.
"""
from __future__ import annotations
import hashlib, json, math, random

R = 28.0                 # marble radius (identical for every competitor)
WORLD_W = 1080.0
WALL_L, WALL_R = 40.0, 1040.0
RAIL = 18.0              # rail thickness

MODULES = ["switchback", "banked_spiral", "peg_storm", "spinner_gauntlet",
           "funnel_cascade", "shutter_gates", "split_merge", "wave_run", "bumper_field",
           "chevron_field", "windmill_row", "staircase", "ring_maze", "lane_race", "giant_wheel"]

# stages built from long alternating ramps look alike; the slate limits how many share one episode
RAMP_FAMILY = {"switchback", "banked_spiral", "spinner_gauntlet", "shutter_gates", "wave_run", "staircase"}

TITLES = {
    "switchback": "SWITCHBACK DROP", "banked_spiral": "BANKED SPIRAL",
    "peg_storm": "PEG STORM", "spinner_gauntlet": "SPINNER GAUNTLET",
    "funnel_cascade": "FUNNEL CASCADE", "shutter_gates": "SHUTTER GATES",
    "split_merge": "SPLIT & MERGE", "wave_run": "WAVE RUN", "bumper_field": "BUMPER FIELD",
    "chevron_field": "CHEVRON FIELD", "windmill_row": "WINDMILL ROW", "staircase": "STAIRCASE",
    "ring_maze": "RING MAZE", "lane_race": "LANE RACE", "giant_wheel": "GIANT WHEEL",
}

THEMES = {
    "midnight_steel": dict(bg=("#0B1020", "#18213D"), rail="#B8C4D6", rail_hi="#F2F6FB", accent="#3FA9F5", peg="#E8EDF5", grid="#1E2A4A"),
    "copper_canyon": dict(bg=("#1A0F0B", "#3A2016"), rail="#C9824A", rail_hi="#F6C79A", accent="#FF7A2F", peg="#F3D2B0", grid="#40261A"),
    "glacier_hall": dict(bg=("#071A22", "#0F3443"), rail="#9ED8E8", rail_hi="#EFFFFF", accent="#5FF0E0", peg="#DDF7FF", grid="#13414F"),
    "neon_circuit": dict(bg=("#0A0614", "#1C0F33"), rail="#9B7BFF", rail_hi="#E4DBFF", accent="#FF3DA6", peg="#F0E8FF", grid="#24164A"),
    "jade_court": dict(bg=("#06140F", "#0F2E22"), rail="#6FC8A0", rail_hi="#DFFFF0", accent="#E9C46A", peg="#E6FFF3", grid="#123A2B"),
    "sandstone_arena": dict(bg=("#17120A", "#3B2F1B"), rail="#D9B77A", rail_hi="#FFF0CF", accent="#E63946", peg="#FFF4DC", grid="#3D311F"),
}


class Course:
    def __init__(self, design_seed: int, stage_types: list[str], theme: str, scale: float = 1.0):
        self.design_seed = design_seed
        self.stage_types = stage_types
        self.theme = theme
        self.scale = scale
        self.segments = []   # dict(a, b, r, mat, stage)
        self.pegs = []       # dict(c, r, mat, e, stage)
        self.spinners = []   # dict(c, arm, arms, w, phase, stage)
        self.shutters = []   # dict(x, y_closed, lift, period, open_frac, phase, stage)
        self.stages = []     # dict(type, title, y0, y1)
        self.start_slots = []
        self.finish_y = 0.0
        self.height = 0.0
        self.params = []     # per-stage parameter dicts used for fingerprinting

    # ---------- primitives ----------
    def seg(self, a, b, st, mat="rail", r=RAIL / 2):
        self.segments.append(dict(a=[round(a[0], 2), round(a[1], 2)], b=[round(b[0], 2), round(b[1], 2)], r=r, mat=mat, stage=st))

    def poly(self, pts, st, mat="rail"):
        for p, q in zip(pts, pts[1:]):
            self.seg(p, q, st, mat)

    def to_json(self):
        return dict(design_seed=self.design_seed, stage_types=self.stage_types, theme=self.theme, scale=self.scale,
                    segments=self.segments, pegs=self.pegs, spinners=self.spinners, shutters=self.shutters,
                    stages=self.stages, drum=getattr(self, 'drum', None), start_slots=self.start_slots, start_floor=getattr(self, 'start_floor', 270.0), finish_y=self.finish_y, finish_x=getattr(self,'finish_x',540.0), height=self.height,
                    params=self.params, R=R, walls=[WALL_L, WALL_R])

    def version_hash(self):
        blob = json.dumps(self.to_json(), sort_keys=True).encode()
        return hashlib.sha256(blob).hexdigest()[:16]


# ---------- stage modules: each returns (y_end, exit_x, params) ----------

def _ramp_y(x0, y0, x1, y1, x):
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def m_switchback(c, rng, st, y, ex, k):
    n = max(3, round(rng.randint(4, 6) * k))
    ang = math.radians(rng.uniform(9.5, 13.5))
    gap = rng.uniform(5.2, 5.8) * R
    dy = rng.uniform(165, 205)
    humps = rng.random() < 0.6
    go_right = ex < WORLD_W / 2
    y += 70
    for i in range(n):
        if go_right:
            x0, x1 = WALL_L, WALL_R - gap
        else:
            x0, x1 = WALL_R, WALL_L + gap
        y1 = y + abs(x1 - x0) * math.tan(ang)
        c.seg((x0, y), (x1, y1), st)
        if humps and i % 2 == 1:
            hx = (x0 + x1) / 2
            hy = _ramp_y(x0, y, x1, y1, hx)
            c.pegs.append(dict(c=[hx, hy - 4], r=10, mat="bump", e=0.5, stage=st))
        ex = x1
        y = y1 + dy - abs(x1 - x0) * math.tan(ang) * 0.55
        go_right = not go_right
    return y + 40, ex, dict(n=n, ang=round(math.degrees(ang), 1), gap=round(gap), dy=round(dy), humps=humps)


def m_banked_spiral(c, rng, st, y, ex, k):
    n = max(3, round(rng.randint(4, 6) * k))
    width = rng.uniform(560, 760)
    cx = rng.uniform(WALL_L + width / 2 + 100, WALL_R - width / 2 - 100)
    xl, xr = cx - width / 2, cx + width / 2
    rr = rng.uniform(100, 115)
    ang = math.radians(rng.uniform(7, 9.5))
    # entry funnel to the spiral's first ramp
    y += 40
    c.seg((WALL_L, y), (xl + 20, y + 120), st)
    c.seg((WALL_R, y), (xr - 20, y + 120), st)
    y += 200
    go_right = True
    for i in range(n):
        x0, x1 = (xl, xr) if go_right else (xr, xl)
        y1 = y + width * math.tan(ang)
        c.seg((x0, y), (x1, y1), st)
        if i == n - 1:
            ex = x1
            y = y1
            break
        top = y1 - 3.6 * R
        ycen = top + rr
        side = 1 if go_right else -1
        pts = [(x1 + side * rr * math.cos(t), ycen + rr * math.sin(t))
               for t in [math.radians(a) for a in range(-90, 91, 12)]]
        c.poly(pts, st, mat="bank")
        y = ycen + rr
        go_right = not go_right
    return y + 120, ex, dict(n=n, width=round(width), cx=round(cx), rr=round(rr), ang=round(math.degrees(ang), 1))


def m_peg_storm(c, rng, st, y, ex, k):
    rows = max(5, round(rng.randint(6, 9) * k))
    sx = rng.uniform(128, 160)
    sy = sx * rng.uniform(0.8, 0.95)
    pr = rng.uniform(9, 13)
    y += 120
    for r_ in range(rows):
        off = (sx / 2) if r_ % 2 else 0
        x = WALL_L + 60 + off
        while x < WALL_R - 50:
            c.pegs.append(dict(c=[round(x, 1), round(y, 1)], r=round(pr, 1), mat="peg", e=0.62, stage=st))
            x += sx
        y += sy
    out = rng.uniform(300, 780)
    c.seg((WALL_L, y), (out - 2.2 * R, y + 260), st)
    c.seg((WALL_R, y), (out + 2.2 * R, y + 260), st)
    return y + 330, out, dict(rows=rows, sx=round(sx), sy=round(sy), pr=round(pr, 1), out=round(out))


def m_spinner_gauntlet(c, rng, st, y, ex, k):
    n = max(2, round(rng.randint(3, 4) * k))
    ang = math.radians(rng.uniform(10, 13.5))
    go_right = ex < WORLD_W / 2
    specs = []
    y += 60
    for i in range(n):
        gap = 5.4 * R
        x0, x1 = (WALL_L, WALL_R - gap) if go_right else (WALL_R, WALL_L + gap)
        y1 = y + abs(x1 - x0) * math.tan(ang)
        c.seg((x0, y), (x1, y1), st)
        arm = rng.uniform(95, 125)
        arms = rng.choice([2, 3, 4])
        w = rng.choice([-1, 1]) * rng.uniform(1.6, 3.2)
        sx_ = (x1 + (WALL_R if go_right else WALL_L)) / 2
        sx_ = min(max(sx_, WALL_L + arm + 6), WALL_R - arm - 6) if False else sx_
        cy = y1 + arm + 40
        c.spinners.append(dict(c=[round(sx_, 1), round(cy, 1)], arm=round(arm, 1), arms=arms, w=round(w, 3), phase=round(rng.uniform(0, math.pi), 3), stage=st))
        specs.append((arms, round(w, 1), round(arm)))
        y = cy + arm + 70 - abs(x1 - x0) * math.tan(ang) * 0.1
        go_right = not go_right
        ex = sx_
    return y + 40, ex, dict(n=n, ang=round(math.degrees(ang), 1), spinners=specs)


def m_funnel_cascade(c, rng, st, y, ex, k):
    n = max(2, round(rng.randint(3, 4) * k))
    xs = []
    y += 60
    prev = ex
    for i in range(n):
        out = rng.uniform(260, 820)
        while abs(out - prev) < 180:
            out = rng.uniform(260, 820)
        h = rng.uniform(230, 300)
        g = rng.uniform(2.1, 2.5) * R
        c.seg((WALL_L, y), (out - g, y + h), st)
        c.seg((WALL_R, y), (out + g, y + h), st)
        # short collar keeps the bottleneck readable
        c.seg((out - g, y + h), (out - g, y + h + 30), st)
        c.seg((out + g, y + h), (out + g, y + h + 30), st)
        xs.append((round(out), round(g)))
        y += h + 150
        prev = out
    return y, prev, dict(n=n, outs=xs)


def m_shutter_gates(c, rng, st, y, ex, k):
    n = max(2, round(rng.randint(3, 4) * k))
    ang = math.radians(rng.uniform(9.5, 12.5))
    gap = 5.2 * R
    go_right = ex < WORLD_W / 2
    specs = []
    y += 60
    for i in range(n):
        x0, x1 = (WALL_L, WALL_R - gap) if go_right else (WALL_R, WALL_L + gap)
        y1 = y + abs(x1 - x0) * math.tan(ang)
        c.seg((x0, y), (x1, y1), st)
        gx = x0 + (x1 - x0) * rng.uniform(0.5, 0.72)
        gy = _ramp_y(x0, y, x1, y1, gx)
        period = rng.uniform(1.2, 2.0)
        of = rng.uniform(0.55, 0.7)
        c.shutters.append(dict(x=round(gx, 1), y_closed=round(gy - 0.9 * R, 1), lift=round(4.6 * R, 1), len=110.0,
                               period=round(period, 3), open_frac=round(of, 3), phase=round(rng.uniform(0, 1), 3), stage=st))
        specs.append((round(period, 1), round(of, 2)))
        ex = x1
        y = y1 + 190 - abs(x1 - x0) * math.tan(ang) * 0.55
        go_right = not go_right
    return y + 40, ex, dict(n=n, ang=round(math.degrees(ang), 1), gates=specs)


def m_split_merge(c, rng, st, y, ex, k):
    # funnel to centre, wedge splits into two lanes of different character, then merge
    split_x = rng.uniform(470, 610)
    y += 40
    c.seg((WALL_L, y), (split_x - 2.2 * R, y + 200), st)
    c.seg((WALL_R, y), (split_x + 2.2 * R, y + 200), st)
    y += 260
    c.seg((split_x, y + 10), (split_x - 60, y + 90), st)
    c.seg((split_x, y + 10), (split_x + 60, y + 90), st)
    c.seg((split_x, y + 10), (split_x, y + 900 * k), st, mat="divider")
    top = y + 120
    left_pegs = rng.random() < 0.5
    lane_h = 820 * k
    # lane A: pegs; lane B: mini switchback
    for side in (-1, 1):
        lo, hi = (WALL_L, split_x - 8) if side < 0 else (split_x + 8, WALL_R)
        pegs_here = (side < 0) == left_pegs
        if pegs_here:
            yy, r_ = top + 40, 0
            while yy < top + lane_h - 60:
                off = 55 if r_ % 2 else 0
                x = lo + 60 + off
                while x < hi - 45:
                    c.pegs.append(dict(c=[round(x, 1), round(yy, 1)], r=10, mat="peg", e=0.6, stage=st))
                    x += 120
                yy += 105
                r_ += 1
        else:
            yy, d = top + 30, 1
            while yy < top + lane_h - 140:
                x0, x1 = (lo, hi - 4.6 * R) if d > 0 else (hi, lo + 4.6 * R)
                c.seg((x0, yy), (x1, yy + 50), st)
                yy += 170
                d = -d
    y = top + lane_h
    out = rng.uniform(320, 760)
    c.seg((WALL_L, y), (out - 2.2 * R, y + 240), st)
    c.seg((WALL_R, y), (out + 2.2 * R, y + 240), st)
    return y + 320, out, dict(split_x=round(split_x), pegs_left=left_pegs, lane_h=round(lane_h), out=round(out))


def m_wave_run(c, rng, st, y, ex, k):
    n = max(2, round(rng.randint(3, 4) * k))
    amp = rng.uniform(18, 30)
    lam = rng.uniform(230, 320)
    slope = math.tan(math.radians(rng.uniform(11, 14)))
    go_right = ex < WORLD_W / 2
    gap = 5.2 * R
    y += 70
    for i in range(n):
        x0, x1 = (WALL_L, WALL_R - gap) if go_right else (WALL_R, WALL_L + gap)
        pts = []
        steps = 40
        for s in range(steps + 1):
            x = x0 + (x1 - x0) * s / steps
            d = abs(x - x0)
            pts.append((x, y + d * slope + amp * math.sin(2 * math.pi * d / lam) * min(1, d / 80)))
        c.poly(pts, st, mat="wave")
        ex = x1
        y = pts[-1][1] + 200 - abs(x1 - x0) * slope * 0.55
        go_right = not go_right
    return y + 40, ex, dict(n=n, amp=round(amp), lam=round(lam), slope=round(slope, 3))


def m_bumper_field(c, rng, st, y, ex, k):
    rows = max(3, round(rng.randint(4, 5) * k))
    br = rng.uniform(30, 40)
    y += 140
    for r_ in range(rows):
        cols = 3 if r_ % 2 == 0 else 4
        span = WALL_R - WALL_L
        for j in range(cols):
            x = WALL_L + span * (j + (1.0 if cols == 3 else 0.5)) / (cols + (1 if cols == 3 else 0))
            x += rng.uniform(-30, 30)
            c.pegs.append(dict(c=[round(x, 1), round(y, 1)], r=round(br, 1), mat="bumper", e=0.85, stage=st))
        # small deflector ledges between rows
        lx = rng.uniform(WALL_L + 120, WALL_R - 260)
        c.seg((lx, y + 95), (lx + 140, y + 95 + rng.choice([-1, 1]) * 25), st)
        y += rng.uniform(210, 240)
    out = rng.uniform(320, 760)
    c.seg((WALL_L, y), (out - 2.2 * R, y + 250), st)
    c.seg((WALL_R, y), (out + 2.2 * R, y + 250), st)
    return y + 320, out, dict(rows=rows, br=round(br), out=round(out))


def _exit_funnel(c, rng, st, y, h=260):
    out = rng.uniform(320, 760)
    c.seg((WALL_L, y), (out - 2.2 * R, y + h), st)
    c.seg((WALL_R, y), (out + 2.2 * R, y + h), st)
    return y + h + 70, out


def _chevron_rows(c, st, y, rows, half, rise, sx, sy, jitter_rng=None):
    """Staggered ^-shaped deflectors. Ends stay >= 140 px from the walls (clear gap well over one
    marble after rail and wall thickness), so marbles cannot wedge between a chevron and a wall."""
    for r_ in range(rows):
        off = sx / 2 if r_ % 2 else 0
        x = WALL_L + 140 + half + off
        while x + half < WALL_R - 140:
            xx = x + (jitter_rng.uniform(-10, 10) if jitter_rng else 0)
            c.seg((xx - half, y + rise), (xx, y), st, mat="deflector")
            c.seg((xx, y), (xx + half, y + rise), st, mat="deflector")
            x += sx
        y += sy
    return y


def m_chevron_field(c, rng, st, y, ex, k):
    rows = max(4, round(rng.randint(5, 7) * k))
    half = rng.uniform(55, 72)
    rise = rng.uniform(32, 46)
    sx = rng.uniform(235, 280)
    sy = rng.uniform(150, 180)
    y = _chevron_rows(c, st, y + 120, rows, half, rise, sx, sy, rng)
    y, out = _exit_funnel(c, rng, st, y)
    return y, out, dict(rows=rows, half=round(half), rise=round(rise), sx=round(sx), sy=round(sy), out=round(out))


def m_windmill_row(c, rng, st, y, ex, k):
    rows = max(2, round(rng.randint(2, 3) * k))
    y += 80
    specs = []
    span = WALL_R - WALL_L
    for r_ in range(rows):
        cols = rng.choice([2, 3])
        pitch = 300.0 if cols == 3 else 460.0
        arm = rng.uniform(92, 104) if cols == 3 else rng.uniform(120, 140)    # tips stay >= 80 px clear of walls
        arms = rng.choice([2, 3, 4])
        sign = rng.choice([-1, 1])
        cy = y + arm + 20
        xs = [WORLD_W / 2 + (j - (cols - 1) / 2) * pitch for j in range(cols)]
        for j, x in enumerate(xs):
            w = sign * (-1) ** j * rng.uniform(1.3, 2.4)
            c.spinners.append(dict(c=[round(x, 1), round(cy, 1)], arm=round(arm, 1), arms=arms, w=round(w, 3),
                                   phase=round(rng.uniform(0, math.pi), 3), stage=st))
        # posts between this row and the next nudge the pack sideways
        py = cy + arm + 70
        for x in [(a + b) / 2 for a, b in zip(xs, xs[1:])]:
            if True:
                c.pegs.append(dict(c=[round(x, 1), round(py, 1)], r=15, mat="post", e=0.7, stage=st))
        specs.append((cols, arms, round(arm)))
        y = py + 80
    y, out = _exit_funnel(c, rng, st, y)
    return y, out, dict(rows=rows, spinners=specs, out=round(out))


def m_staircase(c, rng, st, y, ex, k):
    flights = max(2, round(rng.randint(2, 3) * k))
    tread = rng.uniform(170, 215)
    drop = rng.uniform(58, 80)
    slope = math.tan(math.radians(rng.uniform(5, 9)))
    go_right = ex < WORLD_W / 2
    y += 60
    steps_total = 0
    for f in range(flights):
        x = WALL_L if go_right else WALL_R
        d = 1 if go_right else -1
        while True:
            x1 = x + d * tread
            if (go_right and x1 > WALL_R - 78) or (not go_right and x1 < WALL_L + 78):
                break
            c.seg((x, y), (x1, y + tread * slope), st, mat="step")
            steps_total += 1
            x = x1 + d * 12
            y += drop + tread * slope
        y += 150
        go_right = not go_right
        ex = WALL_R - 40 if not go_right else WALL_L + 40
    return y + 40, ex, dict(flights=flights, tread=round(tread), drop=round(drop), slope=round(slope, 3), steps=steps_total)


def m_ring_maze(c, rng, st, y, ex, k):
    n = max(2, round(rng.randint(2, 3) * k))
    y += 80
    specs = []
    for i in range(n):
        rr = rng.uniform(165, 215)
        cx = rng.uniform(WALL_L + rr + 115, WALL_R - rr - 115)
        m = max(9, int(2 * math.pi * rr / 108))
        ph = rng.uniform(0, 2 * math.pi)
        cy = y + rr + 20
        for j in range(m):
            a = ph + 2 * math.pi * j / m
            c.pegs.append(dict(c=[round(cx + rr * math.cos(a), 1), round(cy + rr * math.sin(a), 1)], r=12, mat="post", e=0.66, stage=st))
        c.pegs.append(dict(c=[round(cx, 1), round(cy, 1)], r=34, mat="bumper", e=0.85, stage=st))
        # wall kickers below the ring steer the pack back toward the middle
        ky = cy + rr + 30
        c.seg((WALL_L, ky), (WALL_L + 120, ky + 50), st, mat="deflector")
        c.seg((WALL_R, ky), (WALL_R - 120, ky + 50), st, mat="deflector")
        specs.append((round(cx), round(rr), m))
        y = cy + rr + 160
    y, out = _exit_funnel(c, rng, st, y)
    return y, out, dict(n=n, rings=specs, out=round(out))


def m_lane_race(c, rng, st, y, ex, k):
    lanes = rng.choice([3, 4])
    w = (WALL_R - WALL_L) / lanes
    lane_h = 880 * k
    y += 60
    kinds = ["ledges", "posts", "bumpers", "ledges", "posts"]
    rng.shuffle(kinds)
    kinds = kinds[:lanes]
    if len(set(kinds)) == 1:
        kinds[-1] = "bumpers"
    for j in range(1, lanes):
        dx = WALL_L + j * w
        c.seg((dx - 30, y + 40), (dx, y), st, mat="deflector")
        c.seg((dx, y), (dx + 30, y + 40), st, mat="deflector")
        c.seg((dx, y), (dx, y + lane_h), st, mat="divider")
    for j, kind in enumerate(kinds):
        lo, hi = WALL_L + j * w, WALL_L + (j + 1) * w
        mid = (lo + hi) / 2
        yy = y + 90
        if kind == "ledges":
            L, side = w * 0.55, rng.choice([-1, 1])
            while yy < y + lane_h - 120:
                x0 = lo if side < 0 else hi
                c.seg((x0, yy), (x0 - side * L, yy + L * 0.36), st)
                yy += 150
                side = -side
        elif kind == "posts":
            while yy < y + lane_h - 80:
                c.pegs.append(dict(c=[round(mid + rng.uniform(-0.15, 0.15) * w, 1), round(yy, 1)], r=11, mat="post", e=0.66, stage=st))
                yy += 95
        else:
            while yy < y + lane_h - 100:
                c.pegs.append(dict(c=[round(mid + rng.uniform(-0.1, 0.1) * w, 1), round(yy, 1)], r=26, mat="bumper", e=0.85, stage=st))
                yy += 190
    y, out = _exit_funnel(c, rng, st, y + lane_h, h=240)
    return y, out, dict(lanes=lanes, kinds=kinds, lane_h=round(lane_h), out=round(out))


def m_giant_wheel(c, rng, st, y, ex, k):
    n = max(1, min(2, round(rng.choice([1, 2]) * k)))
    y += 40
    specs = []
    for i in range(n):
        cx = rng.uniform(470, 610)
        arm = min(rng.uniform(220, 270), cx - WALL_L - 185, WALL_R - cx - 185)
        arms = rng.choice([3, 4, 5, 6])
        w = rng.choice([-1, 1]) * rng.uniform(0.9, 1.5)
        feed = cx + rng.choice([-1, 1]) * arm * 0.5
        c.seg((WALL_L, y), (feed - 2.3 * R, y + 220), st)
        c.seg((WALL_R, y), (feed + 2.3 * R, y + 220), st)
        cy = y + 220 + 70 + arm
        c.spinners.append(dict(c=[round(cx, 1), round(cy, 1)], arm=round(arm, 1), arms=arms, w=round(w, 3),
                               phase=round(rng.uniform(0, math.pi), 3), stage=st))
        for px in ((WALL_L + cx - arm) / 2, (WALL_R + cx + arm) / 2):
            c.pegs.append(dict(c=[round(px, 1), round(cy, 1)], r=12, mat="post", e=0.7, stage=st))
        specs.append((round(cx), round(arm), arms, round(w, 1)))
        y = cy + arm + 90
    y, out = _exit_funnel(c, rng, st, y)
    return y, out, dict(n=n, wheels=specs, out=round(out))


BUILDERS = {
    "switchback": m_switchback, "banked_spiral": m_banked_spiral, "peg_storm": m_peg_storm,
    "spinner_gauntlet": m_spinner_gauntlet, "funnel_cascade": m_funnel_cascade, "shutter_gates": m_shutter_gates,
    "split_merge": m_split_merge, "wave_run": m_wave_run, "bumper_field": m_bumper_field,
    "chevron_field": m_chevron_field, "windmill_row": m_windmill_row, "staircase": m_staircase,
    "ring_maze": m_ring_maze, "lane_race": m_lane_race, "giant_wheel": m_giant_wheel,
}


def build(design_seed: int, stage_types: list[str], theme: str, scale: float = 1.0) -> Course:
    rng = random.Random(design_seed)
    c = Course(design_seed, stage_types, theme, scale)
    # start: THE DRAW CHAMBER. All 30 marbles are blown around a sealed chamber by
    # seeded random air-jet kicks (same rule for every marble), like a lottery machine,
    # then the floor opens. This removes start-slot advantages before the race begins.
    c.drum = dict(kind="chamber", x0=WALL_L, x1=WALL_R, top=110.0, floor=760.0)
    for row in range(5):
        for j in range(6):
            c.start_slots.append([round(540 - 400 + j * 160 + (40 if row % 2 else -40), 1), round(560 + row * 0 + (row - 2) * 64, 1)])
    c.start_floor = 0.0
    # opening mixer ("THE DROP"): staggered peg rows + spinners scramble the grid order
    # before the first stage, so start slots carry no systematic advantage
    y = 820.0
    mix_rng = random.Random(design_seed ^ 0xD20F)
    c.mixer = mix_rng.choice(["pegs", "chevrons", "bumpers", "posts"])
    if c.mixer == "pegs":
        for r_ in range(6):
            off = 60 if r_ % 2 else 0
            x = WALL_L + 70 + off
            while x < WALL_R - 50:
                c.pegs.append(dict(c=[round(x, 1), round(y, 1)], r=11, mat="peg", e=0.62, stage=0))
                x += 120
            y += 95
    elif c.mixer == "chevrons":
        y = _chevron_rows(c, 0, y + 20, 5, 58, 34, 240, 118)
    elif c.mixer == "bumpers":
        span = WALL_R - WALL_L
        for r_ in range(4):
            cols = 3 if r_ % 2 == 0 else 4
            for j in range(cols):
                x = WALL_L + span * (j + 0.5) / cols
                c.pegs.append(dict(c=[round(x, 1), round(y + 20, 1)], r=30, mat="bumper", e=0.85, stage=0))
            y += 140
    else:
        for r_ in range(5):
            off = 90 if r_ % 2 else 0
            x = WALL_L + 110 + off
            while x < WALL_R - 90:
                c.pegs.append(dict(c=[round(x, 1), round(y, 1)], r=15, mat="post", e=0.7, stage=0))
                x += 180
            y += 112
    if c.mixer == "bumpers":
        c.spinners.append(dict(c=[540.0, y + 120], arm=120, arms=4, w=round(mix_rng.choice([-1, 1]) * mix_rng.uniform(2.0, 2.8), 3),
                               phase=round(mix_rng.uniform(0, 3.14), 3), stage=0))
    else:
        for sx_ in (WALL_L + 250, WALL_R - 250):
            c.spinners.append(dict(c=[sx_, y + 110], arm=105, arms=mix_rng.choice([2, 3, 4]), w=round(mix_rng.choice([-1, 1]) * mix_rng.uniform(2.2, 3.0), 3),
                                   phase=round(mix_rng.uniform(0, 3.14), 3), stage=0))
    y += 230
    mx = mix_rng.uniform(380, 700)
    c.seg((WALL_L, y), (mx - 2.3 * R, y + 230), 0)
    c.seg((WALL_R, y), (mx + 2.3 * R, y + 230), 0)
    y += 300
    ex = mx
    for i, t in enumerate(stage_types):
        y0 = y
        y, ex, p = BUILDERS[t](c, rng, i, y, ex, scale)
        c.stages.append(dict(type=t, title=TITLES[t], y0=round(y0, 1), y1=round(y, 1)))
        c.params.append(dict(type=t, **p))
    # finish chute: funnel to a single-file lane with a timing line
    fx = ex
    c.seg((WALL_L, y), (fx - 1.9 * R, y + 220), len(stage_types) - 1)
    c.seg((WALL_R, y), (fx + 1.9 * R, y + 220), len(stage_types) - 1)
    c.seg((fx - 1.9 * R, y + 220), (fx - 1.9 * R, y + 330), len(stage_types) - 1, mat="chute")
    c.seg((fx + 1.9 * R, y + 220), (fx + 1.9 * R, y + 330), len(stage_types) - 1, mat="chute")
    c.finish_y = round(y + 300, 1)
    c.finish_x = round(fx, 1)
    c.height = c.finish_y + 500
    # side walls + hopper lid
    c.seg((WALL_L, 60), (WALL_R, 60), -1, mat="wall", r=8)
    c.seg((WALL_L, 0), (WALL_L, c.height), -1, mat="wall", r=10)
    c.seg((WALL_R, 0), (WALL_R, c.height), -1, mat="wall", r=10)
    return c


def course_from_json(d) -> Course:
    c = Course(d["design_seed"], d["stage_types"], d["theme"], d.get("scale", 1.0))
    for k in ("segments", "pegs", "spinners", "shutters", "stages", "drum", "start_slots", "start_floor", "finish_y", "finish_x", "height", "params"):
        setattr(c, k, d[k])
    return c
