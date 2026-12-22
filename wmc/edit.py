"""Video Editor: builds the 50-55 s cut from the official log, then encodes it."""
from __future__ import annotations
import json, math, os, subprocess, tempfile, time
import numpy as np
from PIL import Image, ImageDraw

from . import audio, render
from .render import FPS, OUT_W, OUT_H, SAFE, F_XB, F_B, F_M

TARGET, MIN_LEN, MAX_LEN = 53.0, 50.0, 55.0
PODIUM_MIN, PODIUM_MAX = 4.5, 9.0


def build_timeline(log):
    """Map video frames -> sim frames. Uses true time; only if the race is too long
    for 55 s does it apply a labelled speed-up in mid-race, and only if too short
    does it add a labelled slow-motion finish replay. Order of events is never altered."""
    ct = sorted(v for v in log["cross_by_slot"] if v is not None)
    nsim = log["frames"]["pos"].shape[0]
    end = min(nsim - 1, int((ct[2] + 1.3) * FPS))
    tl = list(range(0, end))
    labels = [None] * len(tl)
    base = len(tl) / FPS
    podium = min(PODIUM_MAX, max(PODIUM_MIN, TARGET - base))
    if base + PODIUM_MIN > MAX_LEN - 0.3:
        excess = base + 5.5 - TARGET
        a = int(5 * FPS)
        b = int((ct[0] - 5.0) * FPS)
        span = b - a
        if span <= 0:
            raise ValueError("race too long to edit within 55 s")
        drop_frac = (excess * FPS) / span
        if drop_frac > 0.5:                     # up to a labelled 2.0x mid-race speed-up
            raise ValueError(f"race too long: would need {1/(1-drop_frac):.2f}x speed-up")
        keep, acc = [], 0.0
        for f in tl:
            if a <= f < b:
                acc += drop_frac
                if acc >= 1:
                    acc -= 1
                    continue
            keep.append(f)
        speed = round(1 / (1 - drop_frac), 2)
        labels = [(f"{speed}x" if a <= f < b else None) for f in keep]
        tl = keep
        podium = min(PODIUM_MAX, max(PODIUM_MIN, TARGET - len(tl) / FPS))
    elif base + PODIUM_MAX < MIN_LEN + 0.5:
        need = (TARGET - PODIUM_MAX) - base
        r0, r1 = int((ct[0] - 1.6) * FPS), int((ct[2] + 0.3) * FPS)
        rep = []
        f = float(r0)
        while f < r1 and len(rep) / FPS < need:
            rep.append(int(f)); f += 0.5
        tl += rep
        labels += ["REPLAY 0.5x"] * len(rep)
        podium = min(PODIUM_MAX, max(PODIUM_MIN, TARGET - len(tl) / FPS))
    return tl, labels, podium


def make_episode(course, log, meta, outdir, encode_preset="veryfast"):
    t0 = time.time()
    os.makedirs(outdir, exist_ok=True)
    rd = render.Renderer(course, log, meta)
    t_course = time.time() - t0
    tl, labels, podium = build_timeline(log)
    npod = int(round(podium * FPS))
    total = len(tl) + npod
    full_tl = tl + [None] * npod
    pos = log["frames"]["pos"]
    cross = log["cross_by_slot"]
    log["finished_at"] = lambda i, sf: cross[i] is not None and sf / FPS >= cross[i]
    order_cache = []
    for sf in tl:
        fin = [log["finished_at"](i, sf) for i in range(pos.shape[1])]
        order_cache.append(render.progress_order(pos[sf], fin, [c if c is not None else 1e9 for c in cross], sf / FPS))
    shots = [("follow", 0, len(tl))]       # one continuous camera: fixed zoom, scrolls with the race
    cams = render.camera_track(course, log, tl, shots, order_cache)
    cams_full = cams + [cams[-1]] * npod
    # stage banner timing (leader enters a stage)
    banners = {}
    cues = [("release", log["release_t"])]
    prev_stage = -1
    stage_y0 = [s["y0"] for s in course["stages"]]
    for vf, sf in enumerate(tl):
        if labels[vf] == "REPLAY 0.5x":
            break
        ly = pos[sf][order_cache[vf][0], 1]
        st = sum(1 for y0 in stage_y0 if ly >= y0) - 1
        if st != prev_stage and st >= 1:
            for k in range(int(1.4 * FPS)):
                a = min(1, k / 5, (1.4 * FPS - k) / 6)
                banners[vf + k] = (f"STAGE {st + 1} · {course['stages'][st]['title']}", a)
            cues.append(("stage", vf / FPS))
        prev_stage = max(prev_stage, st)
    ct_sorted = sorted([(c, i) for i, c in enumerate(cross) if c is not None])
    for k, (c, i) in enumerate(ct_sorted[:3]):
        vf = next((v for v, sf in enumerate(tl) if sf / FPS >= c), None)
        if vf is not None:
            cues.append((f"finish{k + 1}", vf / FPS))
    cues.append(("podium", len(tl) / FPS))
    for (t, gi, kind) in log["gate_events"]:
        if kind == "open":
            vf = next((v for v, sf in enumerate(tl) if sf / FPS >= t), None)
            if vf is not None:
                g = course["shutters"][gi]
                sx, sy = rd.world_to_screen(cams[vf], g["x"], g["y_closed"])
                if 0 < sy < OUT_H:
                    cues.append(("gate", vf / FPS))
    # ---------------- audio
    ta = time.time()
    stereo = audio.synthesize(log, full_tl, cams_full, lambda cam, x, y: rd.world_to_screen(cam, x, y), total, FPS,
                              meta["seed"], cues)
    wav = os.path.join(outdir, "mix_raw.wav")
    audio.write_wav(wav, stereo)
    t_audio = time.time() - ta
    # ---------------- video frames -> ffmpeg
    tv = time.time()
    silent = os.path.join(outdir, "video_silent.mp4")
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{OUT_W}x{OUT_H}",
                           "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", encode_preset, "-crf", "19",
                           "-pix_fmt", "yuv420p", "-g", str(2 * FPS), "-keyint_min", str(2 * FPS), "-sc_threshold", "0",
                           "-profile:v", "high", "-movflags", "+faststart", silent], stdin=subprocess.PIPE)
    last = None
    results = meta["results"]
    for vf in range(total):
        if vf < len(tl):
            sf = tl[vf]
            cam = cams[vf]
            im = rd.base_frame(cam).convert("RGBA")
            rd.draw_dynamic(im, cam, sf)
            rd.draw_marbles(im, cam, sf, order_cache[vf], True)
            rd.draw_hud(im, vf, sf, order_cache[vf], vf / FPS, banners.get(vf))
            if labels[vf]:
                d = ImageDraw.Draw(im, "RGBA")
                w = d.textlength(labels[vf], font=F_B(34)) + 36
                d.rounded_rectangle([SAFE["right"] - w, SAFE["top"] + 86, SAFE["right"], SAFE["top"] + 134], 12, fill=(255, 255, 255, 230))
                d.text((SAFE["right"] - w / 2, SAFE["top"] + 110), labels[vf], font=F_B(34), fill=(10, 10, 14), anchor="mm")
            last = im.convert("RGB")
            frame = last
            if vf == int(1.0 * FPS):
                last.save(os.path.join(outdir, "still_start.jpg"), quality=90)
        else:
            k = vf - len(tl)
            frame = rd.podium_card(last, k / FPS, podium, results).convert("RGB")
            if k == int(2.5 * FPS):
                frame.save(os.path.join(outdir, "still_podium.jpg"), quality=90)
        if vf == len(tl) // 2:
            frame.save(os.path.join(outdir, "still_mid.jpg"), quality=90)
        ff.stdin.write(frame.tobytes())
    ff.stdin.close()
    ff.wait()
    t_video = time.time() - tv
    # ---------------- loudness: two-pass loudnorm to the reference-matched target
    tm = time.time()
    target = dict(I=-17.0, TP=-2.0, LRA=9.0)
    p = subprocess.run(["ffmpeg", "-hide_banner", "-i", wav, "-af",
                        f"loudnorm=I={target['I']}:TP={target['TP']}:LRA={target['LRA']}:print_format=json", "-f", "null", "-"],
                       capture_output=True, text=True)
    js = json.loads(p.stderr[p.stderr.rfind("{"):p.stderr.rfind("}") + 1])
    final = os.path.join(outdir, "final.mp4")
    af = (f"loudnorm=I={target['I']}:TP={target['TP']}:LRA={target['LRA']}:measured_I={js['input_i']}:"
          f"measured_TP={js['input_tp']}:measured_LRA={js['input_lra']}:measured_thresh={js['input_thresh']}:"
          f"offset={js['target_offset']}:linear=true,"
          # true-peak safety: limit at 4x oversampling so AAC encoding can't push peaks over -1 dBFS
          f"aresample=192000,alimiter=limit=0.76:attack=1:release=60:level=false,aresample=48000")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", silent, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                    "-af", af, "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest",
                    "-movflags", "+faststart", final], check=True)
    os.remove(silent)
    t_mux = time.time() - tm
    cover = make_cover(rd, cams[int(1.0 * FPS)], tl[int(1.0 * FPS)], order_cache[int(1.0 * FPS)], meta, os.path.join(outdir, "cover.jpg"))
    stats = dict(frames=total, race_frames=len(tl), podium_s=round(podium, 2), duration_s=round(total / FPS, 3),
                 speed_label=next((l for l in labels if l), None), shots=len(shots),
                 marble_px_median=float(np.median(rd.marble_px)) if rd.marble_px else None,
                 marble_px_close=round(2 * render.R * render.ZOOM_CLOSE, 1),
                 timings=dict(course_art=round(t_course, 1), audio=round(t_audio, 1), video=round(t_video, 1), mux=round(t_mux, 1),
                              total=round(time.time() - t0, 1)))
    with open(os.path.join(outdir, "edit_stats.json"), "w") as f:
        json.dump(stats, f, indent=2)
    return stats


def make_cover(rd, cam, sf, order, meta, path):
    im = rd.base_frame(cam).convert("RGBA")
    rd.draw_dynamic(im, cam, sf)
    rd.draw_marbles(im, cam, sf, order, False)
    d = ImageDraw.Draw(im, "RGBA")
    d.rectangle([0, 1080, OUT_W, OUT_H], fill=(6, 8, 14, 215))
    d.rectangle([SAFE["left"], 1130, SAFE["left"] + 14, 1450], fill=rd.accent + (255,))
    d.text((SAFE["left"] + 40, 1180), "WORLD MARBLE CHAMPION", font=F_B(46), fill=(230, 232, 240), anchor="lm")
    d.text((SAFE["left"] + 36, 1290), "30 NATIONS.", font=F_XB(130), fill=(255, 255, 255), anchor="lm")
    d.text((SAFE["left"] + 36, 1410), "ONE CHAMPION.", font=F_XB(130), fill=rd.accent, anchor="lm")
    d.text((SAFE["left"] + 40, 1500), f"{meta['episode_title']}  ·  {len(rd.course['stages'])} STAGES  ·  SIMULATED RACE",
           font=F_B(40), fill=(200, 205, 215), anchor="lm")
    im.convert("RGB").save(path, quality=92)
    return path
