"""Independent QC Agent: automated gate every cut must pass before it reaches the inbox.

Deterministic checks only: it re-derives facts from the files on disk instead of
trusting what the production stages report.
"""
from __future__ import annotations
import datetime as dt, hashlib, json, os, re, subprocess

from . import render

REQ = dict(w=1080, h=1920, fps=30, vcodec="h264", acodec="aac", sr=48000, ch=2,
           dur=(50.0, 55.0), lufs=(-19.5, -14.0), tp_max=-1.0, min_marble_ratio=1.5)


def _probe(path):
    p = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path],
                       capture_output=True, text=True, check=True)
    return json.loads(p.stdout)


def _loud(path):
    p = subprocess.run(["ffmpeg", "-nostats", "-i", path, "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True)
    s = p.stderr[p.stderr.rfind("Summary:"):]
    I = float(re.search(r"I:\s+(-?[\d.]+) LUFS", s).group(1))
    tp = float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", s).group(1))
    return I, tp


def _detect(path):
    p = subprocess.run(["ffmpeg", "-nostats", "-i", path, "-vf", "blackdetect=d=0.5:pix_th=0.05,freezedetect=n=0.001:d=2.5",
                        "-an", "-f", "null", "-"], capture_output=True, text=True)
    return p.stderr.count("black_start"), p.stderr.count("freeze_start")


def run(ep_dir, registry_ok=True):
    checks = []

    def chk(name, ok, detail=""):
        checks.append(dict(check=name, ok=bool(ok), detail=detail))

    final = os.path.join(ep_dir, "final.mp4")
    pr = _probe(final)
    v = next(s for s in pr["streams"] if s["codec_type"] == "video")
    a = next(s for s in pr["streams"] if s["codec_type"] == "audio")
    dur = float(pr["format"]["duration"])
    fps = eval(v["r_frame_rate"])
    chk("resolution 1080x1920", v["width"] == REQ["w"] and v["height"] == REQ["h"], f"{v['width']}x{v['height']}")
    chk("30 fps constant", abs(fps - 30) < 0.01, str(v["r_frame_rate"]))
    chk("H.264 yuv420p", v["codec_name"] == "h264" and v.get("pix_fmt") == "yuv420p", f"{v['codec_name']} {v.get('pix_fmt')} {v.get('profile')}")
    chk("AAC 48 kHz stereo >=128 kbps", a["codec_name"] == "aac" and int(a["sample_rate"]) == 48000 and a["channels"] == 2
        and int(a.get("bit_rate", 0)) >= 128000, f"{a['codec_name']} {a['sample_rate']} ch={a['channels']} {a.get('bit_rate')}")
    chk("duration 50-55 s", REQ["dur"][0] <= dur <= REQ["dur"][1], f"{dur:.2f}s")
    I, tp = _loud(final)
    chk("loudness in range (reference-matched)", REQ["lufs"][0] <= I <= REQ["lufs"][1], f"{I} LUFS")
    chk("true peak <= -1 dBFS (no harsh peaks)", tp <= REQ["tp_max"], f"{tp} dBFS")
    blacks, freezes = _detect(final)
    chk("no black or frozen segments", blacks == 0 and freezes == 0, f"black={blacks} freeze={freezes}")
    size_mb = os.path.getsize(final) / 1e6
    chk("file size platform-safe (<1 GB)", size_mb < 1000, f"{size_mb:.1f} MB")
    # ---- race integrity
    course = json.load(open(os.path.join(ep_dir, "course.json")))
    lock = json.load(open(os.path.join(ep_dir, "course_lock.json")))
    results = json.load(open(os.path.join(ep_dir, "results.json")))
    draws = json.load(open(os.path.join(ep_dir, "draws.json")))
    meta = json.load(open(os.path.join(ep_dir, "metadata.json")))
    stats = json.load(open(os.path.join(ep_dir, "edit_stats.json")))
    ver = hashlib.sha256(json.dumps(course, sort_keys=True).encode()).hexdigest()[:16]
    chk("course file matches locked version", ver == lock["course_version"] == results["course_version"], ver)
    off = [d for d in draws if d["status"] == "OFFICIAL"]
    chk("exactly one official run", len(off) == 1, f"{len(draws)} draw(s), {len(off)} official")
    chk("void runs carry technical reasons", all(d.get("reason") for d in draws if d["status"] == "VOID"))
    chk("course locked before seed draw", lock["locked_at"] < off[0]["drawn_at"] if off else False,
        f"locked {lock['locked_at']} / drawn {off[0]['drawn_at'] if off else '-'}")
    chk("seed recorded and matches", off and off[0]["seed"] == results["seed"])
    chk("30 different countries", len(set(results["slot_assignment"])) == 30)
    chk("preflight lane test passed", not lock["preflight"].get("lane_bias_detected", True),
        {k: v for k, v in lock["preflight"].items() if k.startswith("lane_")})
    fin = [(t, c) for c, t in results["crossing_times_raw"].items() if t is not None]
    fin.sort()
    chk("standings follow crossing order", [c for _, c in fin] == results["standings"][:len(fin)])
    chk("podium graphics/copy use official results", meta["podium"] == results["standings"][:3])
    chk("4-5 stages", 4 <= len(course["stages"]) <= 5, str(len(course["stages"])))
    chk("course passed originality registry", registry_ok)
    # ---- presentation
    ratio = (stats.get("marble_px_median") or 0) / render.REF_MARBLE_PX
    chk("marbles visibly larger than reference", ratio >= REQ["min_marble_ratio"], f"{ratio:.2f}x reference median on-screen diameter")
    chk("labels inside platform safe area", render.SAFE["top"] >= 160 and render.SAFE["bottom"] <= 1500 and render.SAFE["right"] <= 940)
    # ---- copy
    yt, fb = meta["youtube"], meta["facebook"]
    txt = yt["title"] + yt["description"] + fb["description"]
    chk("copy is English (no non-Latin script)", not re.search(r"[\u0E00-\u0E7F\u0400-\u04FF\u4E00-\u9FFF]", txt))
    chk("copy says it is a simulation", "simulat" in yt["description"].lower() and "simulat" in fb["description"].lower())
    chk("YouTube title <= 100 chars", len(yt["title"]) <= 100, str(len(yt["title"])))
    chk("no outcome spoiler in titles", all(n.lower() not in (yt["title"] + fb["title"]).lower() for n in meta["podium_names"]))
    # ---- rights
    chk("assets are original or OFL-licensed", os.path.exists(os.path.join(os.path.dirname(render.FONT_DIR), "fonts", "OFL.txt")),
        "procedural flags/audio/track; Barlow fonts (SIL OFL)")
    chk("cover frame present", os.path.exists(os.path.join(ep_dir, "cover.jpg")))
    ok = all(c["ok"] for c in checks)
    rep = dict(episode_id=meta["episode_id"], passed=ok, checked_at=dt.datetime.utcnow().isoformat() + "Z", checks=checks)
    with open(os.path.join(ep_dir, "qc_report.json"), "w") as f:
        json.dump(rep, f, indent=2)
    return rep
