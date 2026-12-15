"""Country pool and original, procedurally drawn flag textures.

Flags are drawn from geometric descriptions (no third-party artwork). Some
emblems are simplified; Spain uses its civil flag (no coat of arms).
Country identity is purely visual: it never touches physics.
"""
from __future__ import annotations
import math
from PIL import Image, ImageDraw

# code -> (English name, drawing spec)
R, W, B, G, Y, K = "#C8102E", "#FFFFFF", "#0033A0", "#009A44", "#FFCD00", "#111111"

def _h(*cols, weights=None):
    return ("h", cols, weights)

def _v(*cols, weights=None):
    return ("v", cols, weights)

POOL = {
    "THA": ("Thailand", _h(R, W, "#2D2A4A", W, R, weights=[1, 1, 2, 1, 1])),
    "JPN": ("Japan", ("disc", W, "#BC002D", 0.5, 0.3)),
    "VNM": ("Vietnam", ("star", "#DA251D", "#FFFF00", 0.5, 0.5, 0.3)),
    "CHN": ("China", ("star", "#EE1C25", "#FFFF00", 0.25, 0.3, 0.17)),
    "IDN": ("Indonesia", _h("#CE1126", W)),
    "BGD": ("Bangladesh", ("disc", "#006A4E", "#F42A41", 0.45, 0.3)),
    "IND": ("India", ("india",)),
    "TUR": ("Turkiye", ("crescent", "#E30A17", W)),
    "BRA": ("Brazil", ("brazil",)),
    "ARG": ("Argentina", ("argentina",)),
    "COL": ("Colombia", _h("#FCD116", "#003893", "#CE1126", weights=[2, 1, 1])),
    "PER": ("Peru", _v("#D91023", W, "#D91023")),
    "CHL": ("Chile", ("chile",)),
    "USA": ("United States", ("usa",)),
    "GBR": ("United Kingdom", ("uk",)),
    "FRA": ("France", _v("#002654", W, "#CE1126")),
    "DEU": ("Germany", _h(K, "#DD0000", "#FFCE00")),
    "ITA": ("Italy", _v("#008C45", "#F4F5F0", "#CD212A")),
    "ESP": ("Spain", _h("#AA151B", "#F1BF00", "#AA151B", weights=[1, 2, 1])),
    "NLD": ("Netherlands", _h("#AE1C28", W, "#21468B")),
    "BEL": ("Belgium", _v(K, "#FDDA24", "#EF3340")),
    "IRL": ("Ireland", _v("#169B62", W, "#FF883E")),
    "SWE": ("Sweden", ("nordic", "#006AA7", "#FECC02", None)),
    "DNK": ("Denmark", ("nordic", "#C8102E", W, None)),
    "NOR": ("Norway", ("nordic", "#BA0C2F", W, "#00205B")),
    "FIN": ("Finland", ("nordic", W, "#002F6C", None)),
    "CHE": ("Switzerland", ("swiss",)),
    "GRC": ("Greece", ("greece",)),
    "POL": ("Poland", _h(W, "#DC143C")),
    "UKR": ("Ukraine", _h("#0057B7", "#FFD700")),
    "AUT": ("Austria", _h("#ED2939", W, "#ED2939")),
    "CZE": ("Czechia", ("czech",)),
    "NGA": ("Nigeria", _v("#008751", W, "#008751")),
    "GHA": ("Ghana", ("ghana",)),
    "ZAF": ("South Africa", ("rsa",)),
    "JAM": ("Jamaica", ("jamaica",)),
    "EST": ("Estonia", _h("#0072CE", K, W)),
    "HUN": ("Hungary", _h("#CE2939", W, "#477050")),
    "MLI": ("Mali", _v("#14B53A", "#FCD116", "#CE1126")),
    "GIN": ("Guinea", _v("#CE1126", "#FCD116", "#009460")),
    "CIV": ("Cote d'Ivoire", _v("#F77F00", W, "#009E60")),
    "ROU": ("Romania", _v("#002B7F", "#FCD116", "#CE1126")),
    "LTU": ("Lithuania", _h("#FDB913", "#006A44", "#C1272D")),
    "BGR": ("Bulgaria", _h(W, "#00966E", "#D62612")),
    "LUX": ("Luxembourg", _h("#EA141D", W, "#51ADDA")),
    "SLE": ("Sierra Leone", _h("#1EB53A", W, "#0072C6")),
    "GAB": ("Gabon", _h("#009E60", "#FCD116", "#3A75C4")),
    "ARM": ("Armenia", _h("#D90012", "#0033A0", "#F2A800")),
    "LVA": ("Latvia", _h("#9E3039", W, "#9E3039", weights=[2, 1, 2])),
    "ISL": ("Iceland", ("nordic", "#02529C", W, "#DC1E35")),
}


def name(code: str) -> str:
    return POOL[code][0]


def _star(d, cx, cy, r, fill, rot=-math.pi / 2):
    pts = []
    for i in range(10):
        rr = r if i % 2 == 0 else r * 0.382
        a = rot + i * math.pi / 5
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(pts, fill=fill)


def draw_flag(code: str, w: int, h: int) -> Image.Image:
    spec = POOL[code][1]
    img = Image.new("RGB", (w, h), W)
    d = ImageDraw.Draw(img)
    kind = spec[0]
    if kind in ("h", "v"):
        cols, weights = spec[1], spec[2] or [1] * len(spec[1])
        tot, acc = sum(weights), 0
        for c, wt in zip(cols, weights):
            if kind == "h":
                d.rectangle([0, h * acc / tot, w, h * (acc + wt) / tot], fill=c)
            else:
                d.rectangle([w * acc / tot, 0, w * (acc + wt) / tot, h], fill=c)
            acc += wt
    elif kind == "disc":
        _, bg, fg, cx, rr = spec
        d.rectangle([0, 0, w, h], fill=bg)
        r = rr * h
        d.ellipse([cx * w - r, h / 2 - r, cx * w + r, h / 2 + r], fill=fg)
    elif kind == "star":
        _, bg, fg, cx, cy, rr = spec
        d.rectangle([0, 0, w, h], fill=bg)
        _star(d, cx * w, cy * h, rr * h, fg)
        if code == "CHN":
            for sx, sy in [(0.4, 0.13), (0.47, 0.25), (0.47, 0.4), (0.4, 0.52)]:
                _star(d, sx * w, sy * h, 0.06 * h, fg)
    elif kind == "nordic":
        _, bg, cross, inner = spec
        d.rectangle([0, 0, w, h], fill=bg)
        t = h * 0.22
        x0 = w * 0.36
        d.rectangle([x0 - t / 2, 0, x0 + t / 2, h], fill=cross)
        d.rectangle([0, h / 2 - t / 2, w, h / 2 + t / 2], fill=cross)
        if inner:
            t2 = t * 0.5
            d.rectangle([x0 - t2 / 2, 0, x0 + t2 / 2, h], fill=inner)
            d.rectangle([0, h / 2 - t2 / 2, w, h / 2 + t2 / 2], fill=inner)
    elif kind == "swiss":
        d.rectangle([0, 0, w, h], fill="#DA291C")
        s = h * 0.6
        a, t = s / 2, s * 0.2
        d.rectangle([w / 2 - t, h / 2 - a, w / 2 + t, h / 2 + a], fill=W)
        d.rectangle([w / 2 - a, h / 2 - t, w / 2 + a, h / 2 + t], fill=W)
    elif kind == "india":
        for i, c in enumerate(["#FF9933", W, "#138808"]):
            d.rectangle([0, h * i / 3, w, h * (i + 1) / 3], fill=c)
        r = h * 0.13
        d.ellipse([w / 2 - r, h / 2 - r, w / 2 + r, h / 2 + r], outline="#000080", width=max(1, int(h * 0.025)))
        for k in range(12):
            a = k * math.pi / 6
            d.line([w / 2, h / 2, w / 2 + r * math.cos(a), h / 2 + r * math.sin(a)], fill="#000080", width=max(1, int(h * 0.012)))
    elif kind == "crescent":
        d.rectangle([0, 0, w, h], fill=spec[1])
        r = h * 0.25
        cx = w * 0.38
        d.ellipse([cx - r, h / 2 - r, cx + r, h / 2 + r], fill=spec[2])
        r2 = r * 0.8
        d.ellipse([cx - r2 + r * 0.25, h / 2 - r2, cx + r2 + r * 0.25, h / 2 + r2], fill=spec[1])
        _star(d, cx + r * 1.05, h / 2, h * 0.12, spec[2], rot=0)
    elif kind == "brazil":
        d.rectangle([0, 0, w, h], fill="#009C3B")
        m = h * 0.1
        d.polygon([(w * 0.06, h / 2), (w / 2, m), (w * 0.94, h / 2), (w / 2, h - m)], fill="#FFDF00")
        r = h * 0.25
        d.ellipse([w / 2 - r, h / 2 - r, w / 2 + r, h / 2 + r], fill="#002776")
        d.arc([w / 2 - r * 1.6, h / 2 - r * 0.6, w / 2 + r * 1.2, h / 2 + r * 2.6], 230, 300, fill=W, width=max(1, int(h * 0.04)))
    elif kind == "argentina":
        for i, c in enumerate(["#74ACDF", W, "#74ACDF"]):
            d.rectangle([0, h * i / 3, w, h * (i + 1) / 3], fill=c)
        r = h * 0.09
        d.ellipse([w / 2 - r, h / 2 - r, w / 2 + r, h / 2 + r], fill="#F6B40E")
    elif kind == "chile":
        d.rectangle([0, 0, w, h / 2], fill=W)
        d.rectangle([0, h / 2, w, h], fill="#D52B1E")
        d.rectangle([0, 0, h / 2, h / 2], fill="#0039A6")
        _star(d, h / 4, h / 4, h * 0.12, W)
    elif kind == "usa":
        for i in range(13):
            d.rectangle([0, h * i / 13, w, h * (i + 1) / 13], fill="#B22234" if i % 2 == 0 else W)
        cw, ch = w * 0.4, h * 7 / 13
        d.rectangle([0, 0, cw, ch], fill="#3C3B6E")
        for row in range(5):
            for col in range(6):
                x = cw * (col + 0.5 + (0.5 if row % 2 else 0)) / 6.5
                y = ch * (row + 0.6) / 5.2
                rr = max(1, h * 0.022)
                d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=W)
    elif kind == "uk":
        d.rectangle([0, 0, w, h], fill="#012169")
        t = h * 0.2
        d.line([0, 0, w, h], fill=W, width=int(t))
        d.line([0, h, w, 0], fill=W, width=int(t))
        d.line([0, 0, w, h], fill="#C8102E", width=max(1, int(t * 0.35)))
        d.line([0, h, w, 0], fill="#C8102E", width=max(1, int(t * 0.35)))
        d.rectangle([w / 2 - t * 0.8, 0, w / 2 + t * 0.8, h], fill=W)
        d.rectangle([0, h / 2 - t * 0.8, w, h / 2 + t * 0.8], fill=W)
        d.rectangle([w / 2 - t * 0.45, 0, w / 2 + t * 0.45, h], fill="#C8102E")
        d.rectangle([0, h / 2 - t * 0.45, w, h / 2 + t * 0.45], fill="#C8102E")
    elif kind == "greece":
        for i in range(9):
            d.rectangle([0, h * i / 9, w, h * (i + 1) / 9], fill="#0D5EAF" if i % 2 == 0 else W)
        s = h * 5 / 9
        d.rectangle([0, 0, s, s], fill="#0D5EAF")
        t = h / 9
        d.rectangle([s / 2 - t / 2, 0, s / 2 + t / 2, s], fill=W)
        d.rectangle([0, s / 2 - t / 2, s, s / 2 + t / 2], fill=W)
    elif kind == "czech":
        d.rectangle([0, 0, w, h / 2], fill=W)
        d.rectangle([0, h / 2, w, h], fill="#D7141A")
        d.polygon([(0, 0), (w / 2, h / 2), (0, h)], fill="#11457E")
    elif kind == "ghana":
        for i, c in enumerate(["#CE1126", "#FCD116", "#006B3F"]):
            d.rectangle([0, h * i / 3, w, h * (i + 1) / 3], fill=c)
        _star(d, w / 2, h / 2, h * 0.17, K)
    elif kind == "rsa":
        d.rectangle([0, 0, w, h / 2], fill="#E03C31")
        d.rectangle([0, h / 2, w, h], fill="#001489")
        t = h * 0.2
        d.polygon([(0, 0), (w * 0.33, h / 2), (0, h)], fill=W)
        d.rectangle([w * 0.25, h / 2 - t, w, h / 2 + t], fill=W)
        d.polygon([(0, t * 0.4), (w * 0.28, h / 2), (0, h - t * 0.4)], fill="#007749")
        d.rectangle([w * 0.28, h / 2 - t * 0.6, w, h / 2 + t * 0.6], fill="#007749")
        d.polygon([(0, t * 1.1), (w * 0.2, h / 2), (0, h - t * 1.1)], fill="#FFB81C")
        d.polygon([(0, t * 1.5), (w * 0.15, h / 2), (0, h - t * 1.5)], fill=K)
    elif kind == "jamaica":
        d.rectangle([0, 0, w, h], fill="#009B3A")
        d.polygon([(0, 0), (w / 2, h / 2), (0, h)], fill=K)
        d.polygon([(w, 0), (w / 2, h / 2), (w, h)], fill=K)
        d.line([0, 0, w, h], fill="#FED100", width=max(2, int(h * 0.14)))
        d.line([0, h, w, 0], fill="#FED100", width=max(2, int(h * 0.14)))
    return img
