"""Creative Director + Camera Director: art, camera plan and frame renderer.

Renders the *recorded* official race log; it never re-simulates, so a re-render
always reproduces the same race.
"""
from __future__ import annotations
import math, os, subprocess
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import countries
from .course import R, THEMES, WALL_L, WALL_R

OUT_W, OUT_H, FPS = 1080, 1920, 30
S = 1.5                     # course raster: pixels per world unit (max zoom)
MARGIN = 300                # world-unit margin left/right of the course raster
ZOOM_CLOSE, ZOOM_MID, ZOOM_WIDE, ZOOM_START = 1.45, 1.1, 0.80, 0.96
# platform UI safe area (Reels/Shorts): keep key graphics inside this box
SAFE = dict(top=170, bottom=OUT_H - 430, left=48, right=OUT_W - 150)
FONT_DIR = os.path.join(os.path.dirname(__file__), "..", "assets", "fonts")
REF_MARBLE_PX = 36.0        # measured on-screen marble diameter in the reference clip


def font(name, size):
    return ImageFont.truetype(os.path.join(FONT_DIR, name), size)


F_XB = lambda s: font("BarlowCondensed-ExtraBold.ttf", s)
F_B = lambda s: font("BarlowCondensed-Bold.ttf", s)
F_SB = lambda s: font("BarlowCondensed-SemiBold.ttf", s)
F_M = lambda s: font("Barlow-Medium.ttf", s)


def hexrgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


# ---------------------------------------------------------------- course art
def render_course(course):
    th = THEMES[course["theme"]]
    Wpx = int((1080 + 2 * MARGIN) * S)
    Hpx = int(course["height"] * S)
    bg0, bg1 = hexrgb(th["bg"][0]), hexrgb(th["bg"][1])
    grad = np.linspace(0, 1, Hpx)[:, None]
    # gentle vertical gradient that pulses per stage so stages read differently
    base = np.zeros((Hpx, Wpx, 3), np.float32)
    for i in range(3):
        base[..., i] = bg0[i] + (bg1[i] - bg0[i]) * (0.35 + 0.65 * (0.5 + 0.5 * np.sin(grad * 6.0)))
    xs = np.linspace(-1, 1, Wpx)[None, :]
    vign = 1.0 - 0.35 * xs ** 2
    base *= vign[..., None]
    img = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    SS = 2
    band = 1400
    rail, rail_hi, accent, peg = hexrgb(th["rail"]), hexrgb(th["rail_hi"]), hexrgb(th["accent"]), hexrgb(th["peg"])
    grid = hexrgb(th["grid"])
    ox = MARGIN
    for y0 in range(0, Hpx, band):
        y1 = min(Hpx, y0 + band)
        pad = 120
        tile = img.crop((0, max(0, y0 - pad), Wpx, min(Hpx, y1 + pad))).resize((Wpx * SS, (min(Hpx, y1 + pad) - max(0, y0 - pad)) * SS))
        top = max(0, y0 - pad)
        k = S * SS

        def P(x, y):
            return ((x + ox) * k, y * k - top * SS)

        d = ImageDraw.Draw(tile)
        # course backplate (the "arena wall") between the side walls
        x0p, _ = P(WALL_L, 0); x1p, _ = P(WALL_R, 0)
        d.rectangle([x0p, 0, x1p, tile.height], fill=mix(bg0, grid, 0.55))
        for gx in np.arange(WALL_L, WALL_R, 120):
            d.line([P(gx, 0)[0], 0, P(gx, 0)[0], tile.height], fill=mix(bg0, grid, 0.8), width=2)
        for gy in np.arange((top // (120 * S)) * 120, (top + tile.height / SS) / S + 120, 120):
            yy = P(0, gy)[1]
            d.line([x0p, yy, x1p, yy], fill=mix(bg0, grid, 0.8), width=2)
        # stage signage painted on the backplate
        for i, st in enumerate(course["stages"]):
            sx, sy = P(WALL_L + 40, st["y0"] + 40)
            if -400 < sy < tile.height + 400:
                d.text((sx, sy), f"{i + 1:02d}", font=F_XB(int(150 * k)), fill=mix(mix(bg0, grid, 0.55), accent, 0.22))
                d.text((sx + 4 * k, sy + 150 * k), st["title"], font=F_B(int(44 * k)), fill=mix(mix(bg0, grid, 0.55), accent, 0.30))
        # shadows (directional light from top-left)
        sh = Image.new("L", tile.size, 0)
        sd = ImageDraw.Draw(sh)
        for s in course["segments"]:
            a, b = P(*s["a"]), P(*s["b"])
            off = 9 * k
            sd.line([a[0] + off, a[1] + off * 1.4, b[0] + off, b[1] + off * 1.4], fill=150, width=int(2 * s["r"] * k + 6))
        for p in course["pegs"]:
            c = P(*p["c"]); r = p["r"] * k; off = 8 * k
            sd.ellipse([c[0] - r + off, c[1] - r + off * 1.4, c[0] + r + off, c[1] + r + off * 1.4], fill=150)
        sh = sh.filter(ImageFilter.GaussianBlur(10 * SS))
        tile.paste((0, 0, 0), (0, 0), sh)
        d = ImageDraw.Draw(tile)
        for s in course["segments"]:
            a, b = P(*s["a"]), P(*s["b"])
            w = int(2 * s["r"] * k)
            col = rail if s["mat"] not in ("wall",) else mix(bg0, (0, 0, 0), 0.3)
            if s["mat"] == "bank":
                col = mix(rail, accent, 0.45)
            if s["mat"] == "wave":
                col = mix(rail, accent, 0.25)
            if s["mat"] == "deflector":
                col = mix(rail, accent, 0.7)
            if s["mat"] == "step":
                col = mix(rail, accent, 0.35)
            dep = 7 * k
            d.line([(a[0], a[1] + dep), (b[0], b[1] + dep)], fill=mix(col, (0, 0, 0), 0.62), width=w)
            d.line([a, b], fill=mix(col, (0, 0, 0), 0.35), width=w + int(2 * k))
            d.line([a, b], fill=col, width=w)
            for pt in (a, b):
                d.ellipse([pt[0] - w / 2, pt[1] - w / 2, pt[0] + w / 2, pt[1] + w / 2], fill=col)
            # specular highlight on the lit (upper) edge
            nx, ny = (b[1] - a[1]), -(b[0] - a[0])
            ln = math.hypot(nx, ny) or 1
            if ny > 0:
                nx, ny = -nx, -ny
            o = w * 0.22
            d.line([a[0] + nx / ln * o, a[1] + ny / ln * o, b[0] + nx / ln * o, b[1] + ny / ln * o], fill=rail_hi, width=max(2, int(w * 0.22)))
        for p in course["pegs"]:
            c = P(*p["c"]); r = p["r"] * k
            if p["mat"] == "bumper":
                d.ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], fill=mix(accent, (0, 0, 0), 0.35))
                d.ellipse([c[0] - r * 0.82, c[1] - r * 0.82, c[0] + r * 0.82, c[1] + r * 0.82], fill=accent)
                d.ellipse([c[0] - r * 0.45, c[1] - r * 0.45, c[0] + r * 0.45, c[1] + r * 0.45], fill=mix(accent, (255, 255, 255), 0.55))
            elif p["mat"] == "post":
                d.ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], fill=mix(accent, (0, 0, 0), 0.25))
                d.ellipse([c[0] - r * 0.62, c[1] - r * 0.62, c[0] + r * 0.62, c[1] + r * 0.62], fill=peg)
            else:
                d.ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], fill=mix(peg, (0, 0, 0), 0.45))
                d.ellipse([c[0] - r * 0.8, c[1] - r * 0.85, c[0] + r * 0.7, c[1] + r * 0.65], fill=peg)
                d.ellipse([c[0] - r * 0.5, c[1] - r * 0.55, c[0] - r * 0.05, c[1] - r * 0.1], fill=(255, 255, 255))
        # finish line: checkered strip in the chute
        fy = course["finish_y"]
        fx = course.get("finish_x", 540)
        cw = 2.0 * R
        for j in range(8):
            for row in range(2):
                xa = fx - cw + j * (2 * cw / 8)
                ya = fy - 6 + row * 6
                pa, pb = P(xa, ya), P(xa + 2 * cw / 8, ya + 6)
                d.rectangle([pa, pb], fill=(245, 245, 245) if (j + row) % 2 == 0 else (15, 15, 15))
        tx, ty = P(fx + 2.6 * R, fy - 34)
        d.text((tx, ty), "FINISH", font=F_XB(int(46 * k)), fill=accent)
        tile = tile.resize((Wpx, tile.height // SS), Image.LANCZOS)
        img.paste(tile.crop((0, (y0 - top), Wpx, (y0 - top) + (y1 - y0))), (0, y0))
    return img


# ---------------------------------------------------------------- marble sprites
class MarbleSprites:
    def __init__(self, codes, diam_px=int(2 * R * ZOOM_CLOSE) + 2, steps=36):
        self.steps = steps
        self.base = {}
        D = diam_px * 3
        yy, xx = np.mgrid[0:D, 0:D]
        cx = cy = (D - 1) / 2
        rr = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / (D / 2)
        mask = np.clip((1.0 - rr) * D / 2.5, 0, 1)
        # sphere shading: lambert from top-left + rim darkening + specular
        nz = np.sqrt(np.clip(1 - rr ** 2, 0, 1))
        nx, ny = (xx - cx) / (D / 2), (yy - cy) / (D / 2)
        L = np.array([-0.45, -0.6, 0.66]); L /= np.linalg.norm(L)
        lam = np.clip(nx * L[0] + ny * L[1] + nz * L[2], 0, 1)
        shade = 0.45 + 0.65 * lam
        spec = np.clip(nx * L[0] + ny * L[1] + nz * L[2], 0, 1) ** 40 * 0.9
        rim = np.clip((rr - 0.82) / 0.18, 0, 1) * 0.35
        self.mask = Image.fromarray((mask * 255).astype(np.uint8))
        for code in codes:
            flag = countries.draw_flag(code, int(D * 1.5), D)
            frames = []
            for s in range(steps):
                ang = 360.0 * s / steps
                rot = flag.rotate(ang, resample=Image.BICUBIC, expand=False, center=(flag.width / 2, flag.height / 2))
                crop = rot.crop(((rot.width - D) // 2, 0, (rot.width - D) // 2 + D, D))
                a = np.asarray(crop, np.float32)
                a = a * shade[..., None] + spec[..., None] * 255 - rim[..., None] * 255
                a = np.clip(a, 0, 255).astype(np.uint8)
                im = Image.fromarray(a).convert("RGBA")
                im.putalpha(self.mask)
                frames.append(im.resize((diam_px, diam_px), Image.LANCZOS))
            self.base[code] = frames
        sd = diam_px
        shadow = Image.new("L", (sd * 2, sd * 2), 0)
        ImageDraw.Draw(shadow).ellipse([sd * 0.5, sd * 0.6, sd * 1.5, sd * 1.4], fill=120)
        self.shadow = shadow.filter(ImageFilter.GaussianBlur(sd * 0.12))
        self.cache = {}

    def get(self, code, angle, d):
        s = int(round((-math.degrees(angle) % 360) / 360 * self.steps)) % self.steps
        key = (code, s, d)
        im = self.cache.get(key)
        if im is None:
            im = self.base[code][s].resize((d, d), Image.BILINEAR)
            self.cache[key] = im
        return im

    def shadow_at(self, d):
        key = ("_sh", d)
        if key not in self.cache:
            self.cache[key] = self.shadow.resize((d * 2, d * 2), Image.BILINEAR)
        return self.cache[key]


# ---------------------------------------------------------------- camera plan
def progress_order(pos, finished_mask, cross_t, t):
    # crossed marbles first (by crossing time), then deepest y
    keys = []
    for i in range(len(pos)):
        if finished_mask[i]:
            keys.append((0, cross_t[i]))
        else:
            keys.append((1, -pos[i, 1]))
    return sorted(range(len(pos)), key=lambda i: keys[i])


def plan_shots(course, log, timeline):
    """Shot list over *video* frames. timeline[f] = sim frame index shown at video frame f."""
    pos = log["frames"]["pos"]
    cross = log["cross_by_slot"]
    stage_y0 = [s["y0"] for s in course["stages"]]
    fy = course["finish_y"]
    shots = []
    n = len(timeline)
    first_cross_f = next((f for f in range(n) if timeline[f] / FPS >= min(c for c in cross if c is not None)), n)
    f = 0
    shots.append(("start", 0, int(2.3 * FPS)))
    f = int(2.3 * FPS)
    # detect leader stage changes to place reveal shots
    lead_stage = []
    for vf in range(n):
        sf = timeline[vf]
        ly = pos[sf][:, 1].max()
        lead_stage.append(sum(1 for y0 in stage_y0 if ly >= y0) - 1)
    pattern = [("close", 4.2), ("wide", 2.4), ("close", 3.6), ("mid", 2.6)]
    pi = 0
    finish_lead_f = max(f + FPS, first_cross_f - int(5.0 * FPS))
    while f < finish_lead_f:
        kind, dur = pattern[pi % len(pattern)]
        end = min(finish_lead_f, f + int(dur * FPS))
        # a leader entering a new stage forces a wide reveal for 1.6 s
        for vf in range(f + 1, end):
            if lead_stage[vf] != lead_stage[vf - 1] and vf - f > FPS:
                end = vf
                break
        shots.append((kind, f, end))
        if end < finish_lead_f and lead_stage[min(end, n - 1)] != lead_stage[max(0, end - 1)]:
            e2 = min(finish_lead_f, end + int(1.8 * FPS))
            shots.append(("reveal", end, e2))
            end = e2
        f = end
        pi += 1
    shots.append(("finish_approach", f, first_cross_f))
    shots.append(("finish_line", first_cross_f, n))
    return [s for s in shots if s[2] > s[1]]


ZOOM_FOLLOW = 1.0          # one fixed zoom for the whole race: full course width, no zoom changes
PACK_SCREEN_Y = 900        # where the leading pack sits on screen (below the HUD)


def camera_track(course, log, timeline, shots, order_cache):
    """Single continuous shot: fixed zoom, fixed horizontal framing (whole course width),
    vertical scroll that smoothly follows the leading pack from stage to stage."""
    pos = log["frames"]["pos"]
    fy = course["finish_y"]
    z = ZOOM_FOLLOW
    half_h = OUT_H / (2 * z)
    chamber_cy = 110 - (300 - OUT_H / 2) / z
    cy_max = min(course["height"] - half_h, fy - (1260 - OUT_H / 2) / z)   # finish line rests low on screen
    tau = 0.55
    k = 1 - math.exp(-1 / (FPS * tau))
    cams, cy, prev_sf = [], chamber_cy, None
    for vf, sf in enumerate(timeline):
        order = order_cache[vf]
        p = pos[sf]
        active = [i for i in order if not log["finished_at"](i, sf)]
        if sf / FPS < log["release_t"] + 0.4:
            target = chamber_cy
        else:
            grp = active[:3] if active else order[:1]
            lead = float(np.mean(p[grp, 1]))
            body = float(np.median(p[(active or order)[:15], 1]))
            focus = 0.5 * lead + 0.5 * body              # leaders low-centre, chasing pack above them
            target = focus - (PACK_SCREEN_Y - OUT_H / 2) / z
            target = max(target, lead - (1360 - OUT_H / 2) / z)   # leaders never drop below the safe area
        target = min(max(target, chamber_cy), cy_max)
        if prev_sf is not None and sf < prev_sf:      # replay jumps back in time: cut
            cy = target
        cy += (target - cy) * k
        cy = min(max(cy, chamber_cy), cy_max)
        prev_sf = sf
        cams.append((540.0, cy, z, "follow"))
    return cams


# ---------------------------------------------------------------- HUD helpers
def rounded(d, box, r, fill, outline=None, width=1):
    d.rounded_rectangle(box, r, fill=fill, outline=outline, width=width)


def text_c(d, xy, s, f, fill, anchor="mm"):
    d.text(xy, s, font=f, fill=fill, anchor=anchor)


def flag_chip(code, w, h, radius=6):
    fl = countries.draw_flag(code, w * 3, h * 3).resize((w, h), Image.LANCZOS)
    m = Image.new("L", (w * 3, h * 3), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w * 3 - 1, h * 3 - 1], radius * 3, fill=255)
    fl.putalpha(m.resize((w, h), Image.LANCZOS))
    return fl


class Renderer:
    def __init__(self, course, log, meta):
        self.course, self.log, self.meta = course, log, meta
        self.th = THEMES[course["theme"]]
        self.accent = hexrgb(self.th["accent"])
        self.codes = meta["slot_codes"]
        self.course_img = render_course(course)
        self.sprites = MarbleSprites(sorted(set(self.codes)), diam_px=int(2 * R * max(ZOOM_CLOSE, meta.get('close_zoom', ZOOM_CLOSE))) + 2)
        self.chips = {c: flag_chip(c, 54, 36) for c in set(self.codes)}
        self.chips_big = {c: flag_chip(c, 96, 64, 10) for c in set(self.codes)}
        self.marble_px = []

    def world_to_screen(self, cam, x, y):
        cx, cy, z, _ = cam
        return (x - cx) * z + OUT_W / 2, (y - cy) * z + OUT_H / 2

    def base_frame(self, cam):
        cx, cy, z, _ = cam
        vw, vh = OUT_W / z, OUT_H / z
        x0 = (cx - vw / 2 + MARGIN) * S
        y0 = (cy - vh / 2) * S
        box = (int(x0), int(y0), int(x0 + vw * S), int(y0 + vh * S))
        return self.course_img.crop(box).resize((OUT_W, OUT_H), Image.BILINEAR)

    def draw_dynamic(self, im, cam, sf):
        d = ImageDraw.Draw(im)
        kin = self.log["frames"]["kin"][sf]
        cx, cy, z, _ = cam
        rail, hi = hexrgb(self.th["rail"]), hexrgb(self.th["rail_hi"])
        ki = 0
        for sp in self.course["spinners"]:
            ang = float(kin[ki]); ki += 1
            c = self.world_to_screen(cam, *sp["c"])
            if -300 < c[1] < OUT_H + 300:
                for k in range(sp["arms"]):
                    a = ang + 2 * math.pi * k / sp["arms"]
                    e = (c[0] + sp["arm"] * z * math.cos(a), c[1] + sp["arm"] * z * math.sin(a))
                    d.line([c, e], fill=self.accent, width=int(15 * z))
                    d.ellipse([e[0] - 7 * z, e[1] - 7 * z, e[0] + 7 * z, e[1] + 7 * z], fill=self.accent)
                d.ellipse([c[0] - 14 * z, c[1] - 14 * z, c[0] + 14 * z, c[1] + 14 * z], fill=hi)
        for g in self.course["shutters"]:
            yb = float(kin[ki]); ki += 1
            a = self.world_to_screen(cam, g["x"], yb)
            b = self.world_to_screen(cam, g["x"], yb - g["len"])
            if -300 < a[1] < OUT_H + 300:
                d.line([a, b], fill=self.accent, width=int(16 * z))
                d.ellipse([a[0] - 8 * z, a[1] - 8 * z, a[0] + 8 * z, a[1] + 8 * z], fill=self.accent)

        # draw chamber floor until the release (last kin channel = 1 while closed)
        dr = self.course.get("drum")
        if dr and float(kin[-1]) > 0.5:
            a = self.world_to_screen(cam, dr["x0"], dr["floor"])
            b = self.world_to_screen(cam, dr["x1"], dr["floor"])
            d.line([a, b], fill=self.accent, width=int(18 * z))
            for k in range(0, 9):
                xk = a[0] + (b[0] - a[0]) * k / 8
                d.ellipse([xk - 6 * z, a[1] - 6 * z, xk + 6 * z, a[1] + 6 * z], fill=hi)

    def draw_marbles(self, im, cam, sf, order, tags):
        pos = self.log["frames"]["pos"][sf]
        ang = self.log["frames"]["ang"][sf]
        cx, cy, z, kind = cam
        d = int(round(2 * R * z))
        sh = self.sprites.shadow_at(d)
        vis = []
        for i in range(len(pos)):
            x, y = self.world_to_screen(cam, pos[i, 0], pos[i, 1])
            if -d < x < OUT_W + d and -d < y < OUT_H + d:
                vis.append((i, x, y))
        for i, x, y in vis:
            im.paste((0, 0, 0), (int(x - d), int(y - d)), sh)
        for i, x, y in vis:
            spr = self.sprites.get(self.codes[i], float(ang[i]), d)
            im.alpha_composite(spr, (int(x - d / 2), int(y - d / 2))) if im.mode == "RGBA" else im.paste(spr, (int(x - d / 2), int(y - d / 2)), spr)
        if vis:
            self.marble_px.append(d)
        # identifiers: code tags on screen
        dr = ImageDraw.Draw(im)
        rank = {i: r for r, i in enumerate(order)}
        show = [v for v in vis if len(vis) <= 12 or rank[v[0]] < 5]
        f = F_B(30 if z >= 1.2 else 26)
        for i, x, y in show:
            code = self.codes[i]
            ty = y - d / 2 - 22
            w = dr.textlength(code, font=f) + 18
            top3 = rank[i] < 3
            fill = self.accent if top3 else (12, 14, 22)
            dr.rounded_rectangle([x - w / 2, ty - 18, x + w / 2, ty + 16], 8, fill=fill)
            dr.text((x, ty), code, font=f, fill=(10, 10, 14) if top3 else (240, 242, 248), anchor="mm")

    def draw_hud(self, im, vf, sf, order, t_video, banner):
        d = ImageDraw.Draw(im, "RGBA")
        meta = self.meta
        # top strip: brand + stage + clock
        top = SAFE["top"]
        d.rounded_rectangle([SAFE["left"], top, SAFE["right"], top + 74], 16, fill=(8, 10, 18, 215))
        d.rectangle([SAFE["left"], top, SAFE["left"] + 10, top + 74], fill=self.accent + (255,))
        d.text((SAFE["left"] + 28, top + 37), "WORLD MARBLE CHAMPION", font=F_XB(36), fill=(255, 255, 255), anchor="lm")
        race_t = max(0.0, sf / FPS - self.log["release_t"])
        d.text((SAFE["right"] - 22, top + 37), f"{race_t:05.2f}", font=F_B(38), fill=self.accent, anchor="rm")
        # stage pill
        pos = self.log["frames"]["pos"][sf]
        lead_y = float(pos[:, 1].max())
        st_idx = max(0, sum(1 for s in self.course["stages"] if lead_y >= s["y0"]) - 1)
        st = self.course["stages"][st_idx]
        ns = len(self.course["stages"])
        label = f"STAGE {st_idx + 1}/{ns}  ·  {st['title']}"
        if sf / FPS >= self.log["first_cross"]:
            label = "FINISH"
        w = d.textlength(label, font=F_B(32)) + 40
        d.rounded_rectangle([SAFE["left"], top + 86, SAFE["left"] + w, top + 134], 12, fill=self.accent + (235,))
        d.text((SAFE["left"] + 20, top + 110), label, font=F_B(32), fill=(10, 10, 14), anchor="lm")
        # live top-5 leaderboard (left column, clear of right-side buttons); hidden during the draw
        y = top + 156
        if sf / FPS < self.log["release_t"] + 0.8:
            order = []
        if order:
            d.rounded_rectangle([SAFE["left"], y, SAFE["left"] + 210, y + 5 * 56 + 16], 14, fill=(8, 10, 18, 190))
        for r_, i in enumerate(order[:5]):
            yy = y + 12 + r_ * 56
            d.text((SAFE["left"] + 26, yy + 22), str(r_ + 1), font=F_XB(36), fill=self.accent if r_ == 0 else (230, 232, 240), anchor="mm")
            im.paste(self.chips[self.codes[i]], (SAFE["left"] + 52, yy + 4), self.chips[self.codes[i]])
            d.text((SAFE["left"] + 118, yy + 22), self.codes[i], font=F_B(34), fill=(255, 255, 255), anchor="lm")
        # intro title card
        if t_video < 2.3:
            a = int(255 * min(1, (2.3 - t_video) / 0.4))
            yb = SAFE["bottom"] - 230
            d.rounded_rectangle([SAFE["left"], yb, SAFE["right"], yb + 200], 20, fill=(8, 10, 18, int(a * 0.85)))
            d.text((SAFE["left"] + 30, yb + 52), meta["episode_title"], font=F_XB(64), fill=(255, 255, 255, a), anchor="lm")
            d.text((SAFE["left"] + 30, yb + 128), f"30 NATIONS  ·  {ns} STAGES  ·  ONE RUN", font=F_B(44), fill=self.accent + (a,), anchor="lm")
            d.text((SAFE["left"] + 30, yb + 172), "Fair physics simulation · random seed drawn live", font=F_M(26), fill=(200, 205, 215, a), anchor="lm")
            if 0.6 <= t_video < 1.3:
                d.text((OUT_W / 2, 760), "GO!", font=F_XB(190), fill=self.accent + (int(255 * (1.3 - t_video) / 0.7),), anchor="mm")
        if banner:
            title, alpha = banner
            a = int(255 * alpha)
            wb = d.textlength(title, font=F_XB(72)) + 80
            yb = 900
            d.rounded_rectangle([OUT_W / 2 - wb / 2, yb - 60, OUT_W / 2 + wb / 2, yb + 60], 18, fill=(8, 10, 18, int(a * 0.85)))
            d.rectangle([OUT_W / 2 - wb / 2, yb + 52, OUT_W / 2 + wb / 2, yb + 60], fill=self.accent + (a,))
            d.text((OUT_W / 2, yb), title, font=F_XB(72), fill=(255, 255, 255, a), anchor="mm")

    def _confetti(self, d, t):
        """Continuous falling confetti so the podium is never a frozen frame (and it celebrates)."""
        if getattr(self, "_conf", None) is None:
            g = np.random.default_rng(int(self.meta.get("seed", 0)) & 0xFFFFFFFF)
            n = 140
            pal = [self.accent, (255, 255, 255), (255, 214, 74), (90, 200, 255), (255, 92, 120), (120, 230, 140)]
            self._conf = dict(x=g.uniform(0, OUT_W, n), y0=g.uniform(-OUT_H, OUT_H, n), vy=g.uniform(160, 340, n),
                              sway=g.uniform(20, 60, n), fs=g.uniform(0.6, 1.6, n), ph=g.uniform(0, 6.283, n),
                              spin=g.uniform(2.0, 7.0, n), w=g.uniform(10, 20, n), h=g.uniform(5, 10, n),
                              col=[pal[i % len(pal)] for i in g.integers(0, len(pal), n)])
        c = self._conf
        a = int(230 * min(1.0, t / 0.4))
        span = OUT_H + 80
        for i in range(len(c["x"])):
            y = (c["y0"][i] + c["vy"][i] * t) % span - 40
            x = c["x"][i] + c["sway"][i] * np.sin(c["fs"][i] * t * 2 + c["ph"][i])
            ang = c["spin"][i] * t + c["ph"][i]
            hw = c["w"][i] / 2 * abs(np.cos(ang)) + 1.5   # tumbling: width flickers as it turns
            hh = c["h"][i] / 2
            ca, sa = np.cos(ang * 0.5), np.sin(ang * 0.5)
            pts = [(x + px * ca - py * sa, y + px * sa + py * ca) for px, py in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))]
            d.polygon(pts, fill=tuple(c["col"][i][:3]) + (a,))

    def podium_card(self, last, t, dur, results):
        """Final podium overlay built only from official results."""
        im = last.filter(ImageFilter.GaussianBlur(14)).convert("RGBA")
        dim = Image.new("RGBA", im.size, (6, 8, 14, 205))
        im.alpha_composite(dim)
        d = ImageDraw.Draw(im, "RGBA")
        self._confetti(d, t)                       # behind the text, so results stay readable
        e = min(1.0, t / 0.5)
        top = SAFE["top"] + 30
        d.text((OUT_W / 2, top + 40), "WORLD MARBLE CHAMPION", font=F_B(40), fill=(220, 224, 235), anchor="mm")
        d.text((OUT_W / 2, top + 125), "RACE RESULT", font=F_XB(96), fill=self.accent, anchor="mm")
        w = results["standings"]
        times = results["times"]
        # winner block
        cy = top + 440
        win = w[0]
        spr = self.sprites.get(win, t * -1.2, 260)
        im.alpha_composite(spr, (int(OUT_W / 2 - 130), int(cy - 210 - 40 * (1 - e))))
        d.text((OUT_W / 2, cy + 100), "CHAMPION", font=F_B(46), fill=self.accent, anchor="mm")
        d.text((OUT_W / 2, cy + 175), countries.name(win).upper(), font=F_XB(104), fill=(255, 255, 255), anchor="mm")
        d.text((OUT_W / 2, cy + 250), f"{times[win]:.2f} s", font=F_B(46), fill=(220, 224, 235), anchor="mm")
        y = cy + 330
        for r_ in (1, 2):
            if t < 0.4 + 0.25 * r_:
                continue
            c = w[r_]
            yy = y + (r_ - 1) * 100
            d.rounded_rectangle([SAFE["left"] + 40, yy, SAFE["right"] - 40 + 60, yy + 84], 16, fill=(18, 22, 34, 230))
            d.text((SAFE["left"] + 90, yy + 42), str(r_ + 1), font=F_XB(56), fill=self.accent, anchor="mm")
            im.paste(self.chips_big[c], (SAFE["left"] + 130, yy + 10), self.chips_big[c])
            d.text((SAFE["left"] + 250, yy + 42), countries.name(c).upper(), font=F_XB(52), fill=(255, 255, 255), anchor="lm")
            d.text((SAFE["right"] + 20 - 10, yy + 42), f"+{times[c] - times[win]:.2f}s", font=F_B(44), fill=(200, 205, 215), anchor="rm")
        if t > 1.6:
            d.text((OUT_W / 2, SAFE["bottom"] + 10), f"Simulated race · seed {self.meta['seed_short']} · course {self.meta['course_version']}",
                   font=F_M(26), fill=(170, 176, 190), anchor="mm")
        return im
