"""Sound Designer: original procedural mix synced to the official race log.

Every sound is synthesised here (no samples, no third-party audio). Rolling
layers follow per-frame marble speed and contact surface; impacts follow the
physics engine's recorded collision impulses; gate, start and finish cues follow
recorded events. Camera-aware: on-screen marbles are loud, off-screen ones are
pushed back so the mix tells the same story as the picture.
"""
from __future__ import annotations
import math, random
import numpy as np
from scipy import signal

SR = 48000


def _lp(x, fc, order=2):
    b, a = signal.butter(order, fc / (SR / 2), "low")
    return signal.lfilter(b, a, x)


def _bp(x, lo, hi, order=2):
    b, a = signal.butter(order, [lo / (SR / 2), hi / (SR / 2)], "band")
    return signal.lfilter(b, a, x)


def _modal(freqs, decays, amps, dur, rng, jitter=0.04):
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for f, d, a in zip(freqs, decays, amps):
        f *= 1 + rng.uniform(-jitter, jitter)
        out += a * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28)) * np.exp(-t / d)
    att = np.minimum(1, t / 0.0008)
    return out * att


IMPACT_VOICES = {
    "marble": dict(freqs=[2950, 4300, 6100], decays=[0.03, 0.022, 0.015], amps=[1, 0.6, 0.35], noise=0.25),
    "rail": dict(freqs=[620, 1180, 2050], decays=[0.05, 0.035, 0.02], amps=[1, 0.5, 0.3], noise=0.5),
    "bank": dict(freqs=[480, 960, 1730], decays=[0.06, 0.04, 0.025], amps=[1, 0.5, 0.25], noise=0.45),
    "wave": dict(freqs=[540, 1080, 1900], decays=[0.05, 0.03, 0.02], amps=[1, 0.45, 0.25], noise=0.45),
    "peg": dict(freqs=[1760, 3520, 5280], decays=[0.14, 0.07, 0.04], amps=[0.8, 0.4, 0.15], noise=0.15),
    "bump": dict(freqs=[1320, 2640], decays=[0.09, 0.05], amps=[0.7, 0.3], noise=0.2),
    "bumper": dict(freqs=[196, 392, 784], decays=[0.16, 0.1, 0.06], amps=[1, 0.6, 0.3], noise=0.1),
    "spinner": dict(freqs=[310, 640, 1500], decays=[0.07, 0.05, 0.03], amps=[1, 0.5, 0.3], noise=0.5),
    "shutter": dict(freqs=[880, 1760, 3100], decays=[0.06, 0.04, 0.02], amps=[1, 0.5, 0.3], noise=0.4),
    "wall": dict(freqs=[400, 820], decays=[0.05, 0.03], amps=[1, 0.4], noise=0.6),
}
IMPACT_VOICES["divider"] = IMPACT_VOICES["rail"]
IMPACT_VOICES["chute"] = IMPACT_VOICES["rail"]

ROLL_GROUPS = {1: "rail", 8: "rail", 2: "bank", 3: "wave", 6: "rail", 7: "rail"}
ROLL_BANDS = {"rail": ((90, 700), (160, 1500)), "bank": ((140, 1100), (260, 2400)), "wave": ((70, 520), (120, 1100))}


def place(buf, x, start, gainL, gainR):
    s = int(start)
    if s >= buf.shape[1] or s < 0:
        return
    e = min(buf.shape[1], s + len(x))
    buf[0, s:e] += x[: e - s] * gainL
    buf[1, s:e] += x[: e - s] * gainR


def pan_gains(p):  # p in [-1, 1], constant power
    a = (p + 1) * math.pi / 4
    return math.cos(a), math.sin(a)


def crowd_cheer(dur, nprng, claps_per_s=180, swell=0.35, decay=3.0):
    """Original synthesized stadium reaction: dense applause (thousands of tiny noise
    'claps') plus a vowel-like cheer bed with slow swells. Returns stereo (2, n)."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    env = np.minimum(1, t / swell) * np.exp(-np.maximum(0, t - 1.2) / decay)
    out = np.zeros((2, n))
    clap_len = int(0.012 * SR)
    shape = np.exp(-np.arange(clap_len) / (0.0025 * SR))
    k = int(claps_per_s * dur)
    starts = nprng.integers(0, max(1, n - clap_len), k)
    gains = nprng.uniform(0.3, 1.0, k)
    pans = nprng.uniform(0.15, 0.85, k)
    for st, g, pn in zip(starts, gains, pans):
        burst = nprng.standard_normal(clap_len) * shape * g * env[st]
        out[0, st:st + clap_len] += burst * math.cos(pn * math.pi / 2)
        out[1, st:st + clap_len] += burst * math.sin(pn * math.pi / 2)
    out = np.stack([_bp(out[c], 900, 6500) for c in range(2)]) * 1.6
    cheer = np.zeros(n)
    for f0, bw in ((480, 260), (820, 380), (1250, 500)):        # crowd "whoa" formants
        band = _bp(nprng.standard_normal(n), f0 - bw / 2, f0 + bw / 2)
        mod = 0.6 + 0.4 * np.sin(2 * np.pi * nprng.uniform(0.3, 0.8) * t + nprng.uniform(0, 6.28))
        cheer += band * mod
    cheer *= env * 0.9
    out[0] += cheer * 0.95
    out[1] += cheer
    return out


def _brass(f, dur, attack=0.03, rel=0.25, bright=1.0):
    """Band-limited synth brass: additive harmonics (no aliasing) whose upper partials bloom on the attack
    and settle, slight stereo detune. Returns stereo (2, n)."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    env = np.minimum(1, t / attack) * np.minimum(1, np.maximum(0, dur - t) / rel)
    bloom = 0.35 + 0.65 * np.exp(-t / 0.35)
    out = np.zeros((2, n))
    k = 1
    while k * f < 5000 and k <= 14:
        a = (1.0 / k) * (bloom ** (0.5 * (k - 1)) if k > 1 else 1.0) * (bright if k > 3 else 1.0)
        for c, det in enumerate((0.9985, 1.0015)):
            out[c] += a * np.sin(2 * np.pi * f * det * k * t + 0.3 * k)
        k += 1
    vib = 1 + 0.004 * np.sin(2 * np.pi * 5.2 * t) * np.minimum(1, t / 0.4)
    return out * env * vib * 0.22


def _cymbal_swell(dur, nprng, peak_at):
    n = int(dur * SR)
    t = np.arange(n) / SR
    env = np.where(t < peak_at, (t / peak_at) ** 2, np.exp(-(t - peak_at) / 0.9))
    env *= np.minimum(1, (dur - t) / 0.5)                     # fade to silence, no hard edge
    return np.stack([_bp(nprng.standard_normal(n), 6000, 12000, order=4) * env for _ in range(2)]) * 0.5


def _supersaw(f, dur, voices=5, spread=0.012, top=7000, attack=0.005, rel=0.08):
    """Band-limited detuned saw stack (big EDM-style lead/chord), stereo."""
    n = int(dur * SR); t = np.arange(n) / SR
    env = np.minimum(1, t / attack) * np.minimum(1, np.maximum(0, dur - t) / rel)
    out = np.zeros((2, n))
    for v in range(voices):
        det = 1 + spread * (v - (voices - 1) / 2) / ((voices - 1) / 2)
        ph0 = 0.37 * v
        sig = np.zeros(n); k = 1
        while k * f * det < top and k <= 40:
            sig += np.sin(2 * np.pi * f * det * k * t + ph0 * k) / k
            k += 1
        pan = v / (voices - 1)
        out[0] += sig * math.cos(pan * math.pi / 2); out[1] += sig * math.sin(pan * math.pi / 2)
    return out * env / voices


def _kick(nprng, dur=0.45):
    n = int(dur * SR); t = np.arange(n) / SR
    f = 50 + 130 * np.exp(-t / 0.035)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.22)
    click = nprng.standard_normal(n) * np.exp(-t / 0.003) * 0.4
    return np.tanh((body + click) * 1.8)


def _snare(nprng, dur=0.25):
    n = int(dur * SR); t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.06)
    noise = _bp(nprng.standard_normal(n), 1500, 9000) * np.exp(-t / 0.09)
    return tone * 0.6 + noise * 1.1


def _crash(nprng, dur=2.2):
    n = int(dur * SR); t = np.arange(n) / SR
    return np.stack([_bp(nprng.standard_normal(n), 3500, 15000, order=4) * np.exp(-t / 0.7) for _ in range(2)])


def _riser(nprng, dur):
    """Rising noise sweep + rising pitch that builds into the winner's moment."""
    n = int(dur * SR); t = np.arange(n) / SR
    env = (t / dur) ** 2
    out = np.zeros((2, n))
    for c in range(2):
        nz = nprng.standard_normal(n)
        lo = _bp(nz, 400, 2000); hi = _bp(nz, 2500, 9000)
        w = t / dur
        out[c] = (lo * (1 - w) + hi * w) * env
    f = 220 * 2 ** (2 * t / dur)                           # two octaves up
    tone = np.sin(2 * np.pi * np.cumsum(f) / SR) * env * 0.5
    return out * 0.8 + tone


def victory_fanfare(kind, nprng, rng):
    """Original synthesized victory music (no applause). 'sting': punchy hit + fast rising stabs when the
    winner crosses (~3 s). 'fanfare': driving 140 BPM drums, big supersaw chords and a lead hook with a final
    hit for the podium (~7 s). Returns stereo (2, n)."""
    beat = 60.0 / 140
    if kind == "sting":
        total = 3.2
    else:
        total = 7.4
    n = int(total * SR)
    out = np.zeros((2, n))

    def put(x, at, g=1.0):
        s_ = int(at * SR)
        if s_ >= n:
            return
        e_ = min(n, s_ + x.shape[-1])
        out[:, s_:e_] += (x[: e_ - s_] if x.ndim == 1 else x[:, : e_ - s_]) * g

    C, E, G, A_, F, B_ = 261.63, 329.63, 392.0, 440.0, 349.23, 493.88
    if kind == "sting":
        put(_kick(nprng, 0.8), 0.0, 1.0)
        put(_modal([41, 55], [0.9, 0.6], [1, 0.5], 1.2, rng, 0.0), 0.0, 0.9)     # sub boom
        put(_crash(nprng), 0.0, 0.5)
        stabs = [(0.00, (C, E, G)), (beat / 2, (C, E, G)), (beat, (F, A_, C * 2)), (beat * 1.5, (G, B_, 587.33)),
                 (beat * 2, (C * 2, E * 2, G * 2))]
        for k, (at, ch) in enumerate(stabs):
            d = 0.16 if k < len(stabs) - 1 else 1.9
            for f in ch:
                put(_supersaw(f, d, rel=0.05 if d < 1 else 0.9), at, 0.55)
            put(_snare(nprng), at, 0.5 if k < len(stabs) - 1 else 0.9)
        put(_crash(nprng), beat * 2, 0.45)
    else:
        bars = [(C, E, G), (G, B_, 587.33), (A_, C * 2, E * 2), (F, A_, C * 2)]     # I-V-vi-IV, half a bar each
        for step in range(12):                                                    # 3 bars of driving drums
            at = step * beat
            put(_kick(nprng), at, 0.95)
            if step % 2 == 1:
                put(_snare(nprng), at, 0.75)
            hat = _bp(nprng.standard_normal(int(0.05 * SR)), 7000, 14000) * np.exp(-np.arange(int(0.05 * SR)) / (0.01 * SR))
            put(hat, at + beat / 2, 0.25)
        for b, ch in enumerate(bars):                                             # pumping supersaw chords
            for q in range(4):
                at = (b * 2 + q * 0.5) * beat
                for f in ch:
                    put(_supersaw(f, beat * 0.45, rel=0.06), at, 0.33)
                    put(_supersaw(f / 2, beat * 0.45, rel=0.06), at, 0.18)
        hook = [(0, 783.99, 1), (1, 783.99, 0.5), (1.5, 880.0, 0.5), (2, 1046.5, 1.5), (4, 987.77, 0.5),
                (4.5, 1046.5, 0.5), (5, 1174.66, 1), (6, 1318.5, 2)]
        for at, f, d in hook:                                                     # lead hook on top
            put(_supersaw(f, d * beat * 0.95, voices=3, spread=0.006, rel=0.08), at * beat, 0.42)
        for k in range(8):                                                        # snare roll into the final hit
            put(_snare(nprng), 6 * beat + k * beat / 4, 0.35 + 0.08 * k)
        end = 8 * beat
        put(_kick(nprng, 0.9), end, 1.0)
        put(_modal([41, 55], [1.2, 0.8], [1, 0.5], 1.6, rng, 0.0), end, 0.9)
        put(_crash(nprng, 2.6), end, 0.6)
        for f in (C * 2, E * 2, G * 2, C):
            put(_supersaw(f, total - end - 0.05, rel=1.4), end, 0.35)
        for i2, f in enumerate((1046.5, 1318.5, 1568.0, 2093.0)):
            put(np.stack([_modal([f, f * 2.76], [0.8, 0.3], [1, 0.25], 1.2, rng, 0.001)] * 2), end + 0.06 * i2, 0.18)
    out = np.tanh(out * 1.4)
    return out / (np.abs(out).max() or 1) * 0.9


def synthesize(log, timeline, cams, screen_fn, total_frames, fps, seed, cues):
    """timeline[vf] -> sim frame (or None during the podium card)."""
    rng = random.Random(seed ^ 0xA0D10)
    nprng = np.random.default_rng(seed & 0xFFFFFFFF)
    N = int(total_frames / fps * SR) + SR
    mix = np.zeros((2, N))
    F = log["frames"]
    spd, mat, pos = F["spd"], F["mat"], F["pos"]
    spf = SR / fps
    # ---------------- rolling layers
    env = {g: np.zeros(total_frames) for g in ROLL_BANDS}
    bright = {g: np.zeros(total_frames) for g in ROLL_BANDS}
    panv = {g: np.zeros(total_frames) for g in ROLL_BANDS}
    for vf in range(total_frames):
        sf = timeline[vf]
        if sf is None:
            continue
        cam = cams[vf]
        for i in range(pos.shape[1]):
            m = int(mat[sf, i])
            if m == 0 or m not in ROLL_GROUPS:
                continue
            g = ROLL_GROUPS[m]
            x, y = screen_fn(cam, pos[sf, i, 0], pos[sf, i, 1])
            vis = 1.0 if (-50 < x < 1130 and -50 < y < 1970) else 0.18
            v = min(1.0, float(spd[sf, i]) / 700.0)
            w = vis * v ** 0.8
            env[g][vf] += w
            bright[g][vf] += w * v
            panv[g][vf] += w * max(-1, min(1, (x - 540) / 700))
    t_frames = np.arange(total_frames) * spf
    t_samples = np.arange(N)
    for g, (slow_band, fast_band) in ROLL_BANDS.items():
        e = env[g]
        if e.max() <= 0:
            continue
        br = np.divide(bright[g], e, out=np.zeros_like(e), where=e > 0)
        pn = np.divide(panv[g], e, out=np.zeros_like(e), where=e > 0)
        e = np.tanh(e / 3.0)          # many marbles saturate gracefully instead of summing to a roar
        e = np.convolve(e, np.ones(3) / 3, mode="same")
        noise = nprng.standard_normal(N)
        slow = _bp(noise, *slow_band)
        fast = _bp(noise, *fast_band)
        # hollow-track resonance: light comb
        d = int(SR / (210 if g == "rail" else 330 if g == "bank" else 160))
        for layer in (slow, fast):
            layer[d:] += 0.2 * layer[:-d]
        es = np.interp(t_samples, t_frames, e)
        bs = np.interp(t_samples, t_frames, br)
        ps = np.interp(t_samples, t_frames, pn)
        sig = (slow * (1 - bs) + fast * bs) * es
        # rolling "grain": tiny amplitude flutter from surface texture
        sig *= 1 + 0.25 * _lp(nprng.standard_normal(N), 35)
        mix[0] += sig * 0.55 * np.cos((ps + 1) * math.pi / 4)
        mix[1] += sig * 0.55 * np.sin((ps + 1) * math.pi / 4)
    # ---------------- impacts (from physics collision impulses)
    sim_to_video = {}
    for vf in range(total_frames):
        sf = timeline[vf]
        if sf is not None and sf not in sim_to_video:
            sim_to_video[sf] = vf
    per_frame = {}
    for (t, idx, other, imp, x, y) in log["impacts"]:
        sf = int(t * fps)
        vf = sim_to_video.get(sf)
        if vf is None:
            continue
        per_frame.setdefault(vf, []).append((t, idx, other, imp, x, y, sf))
    for vf, evs in per_frame.items():
        cam = cams[vf]
        scored = []
        for (t, idx, other, imp, x, y, sf) in evs:
            sx, sy = screen_fn(cam, x, y)
            vis = 1.0 if (-40 < sx < 1120 and -40 < sy < 1960) else 0.12
            a = min(1.0, (imp / 450.0) ** 0.6) * vis
            scored.append((a, t, other, sx, sf))
        scored.sort(reverse=True)
        for a, t, other, sx, sf in scored[:6]:   # density cap keeps the mix clean
            if a < 0.02:
                continue
            vc = IMPACT_VOICES.get(other, IMPACT_VOICES["rail"])
            x = _modal(vc["freqs"], vc["decays"], vc["amps"], 0.25, rng)
            nb = int(0.004 * SR)
            x[:nb] += nprng.standard_normal(nb) * vc["noise"] * np.exp(-np.arange(nb) / (0.001 * SR))
            off = (vf + (t * fps - sf)) * spf
            gl, gr = pan_gains(max(-1, min(1, (sx - 540) / 650)))
            place(mix, x * a * 0.32, off, gl, gr)
    # ---------------- cues
    for kind, vt in cues:
        s0 = vt * SR
        if kind == "release":
            th = _modal([110, 220, 660], [0.12, 0.08, 0.04], [1, 0.5, 0.3], 0.5, rng)
            place(mix, th * 0.5, s0, 0.7, 0.7)
            n = int(0.9 * SR)
            sw = _bp(nprng.standard_normal(n), 400, 3000) * np.sin(np.linspace(0, math.pi, n)) ** 2
            place(mix, sw * 0.12, s0 - 0.3 * SR, 0.7, 0.7)
        elif kind == "gate":
            x = _modal([880, 1760], [0.03, 0.02], [1, 0.4], 0.12, rng)
            place(mix, x * 0.12, s0, 0.7, 0.7)
        elif kind == "stage":
            n = int(0.7 * SR)
            sw = _bp(nprng.standard_normal(n), 600, 5000) * np.sin(np.linspace(0, math.pi, n)) ** 3
            place(mix, sw * 0.10, s0, 0.6, 0.8)
        elif kind == "finish1":
            chord = sum(_modal([f, f * 2.01, f * 3.0], [1.6, 0.9, 0.5], [1, 0.35, 0.15], 2.5, rng, 0.002)
                        for f in (523.25, 659.25, 783.99, 1046.5))
            place(mix, chord * 0.11, s0, 0.72, 0.72)
            rz = _riser(nprng, 1.2)
            rs = max(0, int(s0 - 1.2 * SR))
            mix[:, rs:rs + rz.shape[1]] += rz[:, : mix.shape[1] - rs] * 0.12
            vf = victory_fanfare("sting", nprng, rng)
            s_ = int(s0)
            e_ = min(mix.shape[1], s_ + vf.shape[1])
            mix[:, s_:e_] += vf[:, : e_ - s_] * 0.62
        elif kind in ("finish2", "finish3"):
            f = 783.99 if kind == "finish2" else 659.25
            place(mix, _modal([f, f * 2], [0.6, 0.3], [1, 0.3], 1.0, rng, 0.002) * 0.08, s0, 0.7, 0.7)
        elif kind == "podium":
            vf = victory_fanfare("fanfare", nprng, rng)
            s_ = int(s0)
            e_ = min(mix.shape[1], s_ + vf.shape[1])
            mix[:, s_:e_] += vf[:, : e_ - s_] * 0.72
    # ---------------- room tone + short synthetic room reverb
    mix += _lp(nprng.standard_normal((2, N)), 900) * 0.004
    ir_n = int(0.45 * SR)
    ir = nprng.standard_normal(ir_n) * np.exp(-np.arange(ir_n) / (0.09 * SR))
    ir = _lp(ir, 6000)
    ir /= np.sqrt((ir ** 2).sum())
    wet = np.stack([signal.fftconvolve(mix[c], ir)[:N] for c in range(2)])
    out = mix + 0.18 * wet
    out = out[:, : int(total_frames / fps * SR)]
    # gentle pre-limiter; final loudness via ffmpeg loudnorm (two-pass)
    peak = np.abs(out).max() or 1
    out = out / peak * 0.8
    return out.astype(np.float32)


def write_wav(path, stereo):
    import wave
    pcm = (np.clip(stereo.T, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(pcm.tobytes())
