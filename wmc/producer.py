"""Executive Producer + Race Designer orchestration.

daily slate -> 3 distinct concepts -> course calibration -> preflight lane test ->
lock -> official seed draw -> one official run -> render -> QC -> queue for approval.
"""
from __future__ import annotations
import datetime as dt, hashlib, json, os, random, secrets, time
import numpy as np

from . import countries, course as C, sim, registry, metadata

T3_WINDOW = (39.0, 47.5)       # target median sim time for 3rd place (gives 50-55 s cuts)


def slate(day: str, reg, rng_seed=None, n=3):
    """Pick n concepts: unique stage sequences, distinct openers/finales/themes within the day."""
    rng = random.Random(rng_seed if rng_seed is not None else secrets.randbits(64))
    chosen, openers, finales, themes = [], set(), set(), set()
    recent = {}
    for r in reg.rows[-9:]:                      # the last three days of episodes
        for t in r["stage_types"]:
            recent[t] = recent.get(t, 0) + 1
    today = {}

    def pick(k):
        pool, seq = list(C.MODULES), []
        while len(seq) < k:
            w = [1.0 / (1 + 1.5 * recent.get(t, 0) + 4 * today.get(t, 0)) for t in pool]
            t = rng.choices(pool, weights=w)[0]
            pool.remove(t)
            seq.append(t)
        return seq

    tries = 0
    while len(chosen) < n:
        tries += 1
        if tries > 5000:
            raise RuntimeError("slate: could not find original concepts")
        k = rng.choice([4, 5])
        seq = pick(k)
        ramps = [t in C.RAMP_FAMILY for t in seq]
        if sum(ramps) > 2 or any(a and b for a, b in zip(ramps, ramps[1:])):
            continue                             # at most two ramp-style stages, never back to back
        if seq[0] in openers or seq[-1] in finales:
            continue
        if reg.sequence_used(seq) or any(seq == c["stage_types"] for c in chosen):
            continue
        theme = rng.choice([t for t in C.THEMES if t not in themes])
        chosen.append(dict(stage_types=seq, theme=theme, design_seed=rng.getrandbits(48)))
        openers.add(seq[0]); finales.add(seq[-1]); themes.add(theme)
        for t in seq:
            today[t] = today.get(t, 0) + 1
    return chosen


def calibrate(concept, log=print, runs=5, iters=10):
    """Adjust the module length scale until 3rd place lands in the target window.
    Proportional steps until the window is bracketed, then bisection between the
    closest short and long scales (the response is noisy and not always monotonic)."""
    scale = 1.0
    hist = []
    lo = hi = None                      # (scale, t3) with t3 below / above the window
    target = sum(T3_WINDOW) / 2
    for it in range(iters):
        c = C.build(concept["design_seed"], concept["stage_types"], concept["theme"], scale).to_json()
        st = sim.preflight(c, runs=runs, base_seed=it + 11)
        hist.append(dict(scale=round(scale, 3), **{k: st.get(k) for k in ("t3_median", "max_stall", "failures", "dnf_runs")}))
        log(f"    calibrate it={it} scale={scale:.2f} t3={st.get('t3_median')} stall={st.get('max_stall')} fail={st['failures']} dnf={st['dnf_runs']}")
        t3 = st.get("t3_median")
        if st["failures"] > 0 or t3 is None:
            concept["design_seed"] = (concept["design_seed"] * 6364136223846793005 + 1) % (1 << 48)
            lo = hi = None              # new layout: old brackets no longer apply
            continue
        if T3_WINDOW[0] <= t3 <= T3_WINDOW[1]:
            return c, hist
        if t3 < T3_WINDOW[0]:
            lo = (scale, t3) if lo is None or scale > lo[0] else lo
        else:
            hi = (scale, t3) if hi is None or scale < hi[0] else hi
        if lo and hi and lo[0] < hi[0]:
            f = (target - lo[1]) / max(1e-6, hi[1] - lo[1])
            scale = lo[0] + (hi[0] - lo[0]) * min(0.75, max(0.25, f))
        else:
            scale *= max(0.6, min(1.5, (target - 4) / max(1.0, t3 - 4)))
    raise RuntimeError(f"calibration failed: {hist}")


def lock_course(c, outdir, preflight_runs=20, log=print):
    st = sim.preflight(c, runs=preflight_runs, base_seed=97)
    log(f"    preflight: {json.dumps({k: v for k, v in st.items() if k != 'mean_rank_by_slot'})}")
    if st["failures"] > 0:
        raise RuntimeError("preflight technical failures; course rejected before draw")
    if st.get("lane_bias_detected"):
        raise RuntimeError("start-slot advantage detected; course rejected before draw")
    version = hashlib.sha256(json.dumps(c, sort_keys=True).encode()).hexdigest()[:16]
    lock = dict(course_version=version, locked_at=dt.datetime.utcnow().isoformat() + "Z", preflight=st,
                rules=dict(marble=sim.MARBLE, radius=C.R, dt=sim.DT, jitter="pos +/-3,+/-2 px; v +/-12,0..8 px/s; w +/-1 rad/s",
                           vibrate_after_s=sim.VIBRATE_AFTER, vibrate_impulse=sim.VIBRATE_IMPULSE, t_max=120.0,
                           ranking="crossing time at 1/240 s interpolation; seeded equal-probability tiebreak; unfinished by depth"))
    with open(os.path.join(outdir, "course.json"), "w") as f:
        json.dump(c, f)
    with open(os.path.join(outdir, "course_lock.json"), "w") as f:
        json.dump(lock, f, indent=2)
    return version, lock


def official_run(c, outdir, lock, log=print):
    """Draw a fresh seed, assign countries and slots, run once. Technical failures void
    the run (logged) and a replacement seed is drawn; results never trigger a redraw."""
    attempts = []
    for attempt in range(3):
        seed = secrets.randbits(63)
        rng = random.Random(seed)
        field = rng.sample(sorted(countries.POOL), 30)        # which 30 nations race: random
        slots = field[:]; rng.shuffle(slots)                   # who starts where: random
        rec = dict(attempt=attempt, seed=str(seed), drawn_at=dt.datetime.utcnow().isoformat() + "Z",
                   course_version=lock["course_version"], slot_assignment=slots)
        try:
            res = sim.run_race(c, list(range(30)), seed=seed, record=True, t_max=120.0)
        except sim.TechnicalFailure as e:
            rec.update(status="VOID", reason=str(e))
            attempts.append(rec)
            log(f"    official attempt {attempt} VOID: {e}")
            continue
        rec["status"] = "OFFICIAL"
        attempts.append(rec)
        with open(os.path.join(outdir, "draws.json"), "w") as f:
            json.dump(attempts, f, indent=2)
        cross = [res["crossing_times"][str(i)] for i in range(30)]
        standings = [slots[i] for i in res["standing_slots"]]
        results = dict(seed=str(seed), course_version=lock["course_version"], slot_assignment=slots,
                       standings=standings,
                       times={slots[i]: (round(cross[i] - res["release_t"], 3) if cross[i] is not None else None) for i in range(30)},
                       crossing_times_raw={slots[i]: cross[i] for i in range(30)},
                       dnf=[slots[i] for i in range(30) if cross[i] is None],
                       vibrations=len(res["vibrations"]), max_stall=res["max_stall"],
                       stage_entry={slots[i]: res["stage_entry"][i] for i in range(30)})
        np.savez_compressed(os.path.join(outdir, "race_log.npz"), **res["frames"])
        ev = dict(impacts=res["impacts"], gate_events=res["gate_events"], vibrations=res["vibrations"],
                  release_t=res["release_t"], sim_end=res["sim_end"], cross_by_slot=cross)
        with open(os.path.join(outdir, "events.json"), "w") as f:
            json.dump(ev, f)
        with open(os.path.join(outdir, "results.json"), "w") as f:
            json.dump(results, f, indent=2)
        results["_digest"] = hashlib.sha256(json.dumps(results, sort_keys=True).encode()).hexdigest()
        return results
    with open(os.path.join(outdir, "draws.json"), "w") as f:
        json.dump(attempts, f, indent=2)
    raise RuntimeError("three consecutive technical failures; episode skipped")


def load_log(outdir):
    fr = dict(np.load(os.path.join(outdir, "race_log.npz")))
    ev = json.load(open(os.path.join(outdir, "events.json")))
    ev["frames"] = fr
    ev["first_cross"] = min(c for c in ev["cross_by_slot"] if c is not None)
    return ev


def render_episode(outdir, episode_id, title, preset="veryfast", experiment=None, race_no=None):
    """Pure function of the stored official log: safe to repeat after a render failure."""
    from . import edit
    c = json.load(open(os.path.join(outdir, "course.json")))
    lock = json.load(open(os.path.join(outdir, "course_lock.json")))
    results = json.load(open(os.path.join(outdir, "results.json")))
    log = load_log(outdir)
    meta = dict(slot_codes=results["slot_assignment"], seed=int(results["seed"]), seed_short=results["seed"][-6:],
                course_version=lock["course_version"][:8], episode_id=episode_id, episode_title=title, race_no=race_no,
                results=results)
    if experiment and experiment.get("variable") == "close_zoom":
        meta["close_zoom"] = log["close_zoom"] = float(experiment["value"])
    meta["experiment"] = experiment
    return edit.make_episode(c, log, meta, outdir, encode_preset=preset)


def produce_episode(concept, outdir, episode_id, reg, log=print, preflight_runs=20, calib_runs=5, experiment=None):
    os.makedirs(outdir, exist_ok=True)
    t0 = time.time()
    log(f"[{episode_id}] concept {concept['stage_types']} theme={concept['theme']}")
    c, hist = calibrate(concept, log, runs=calib_runs)
    ok, why = reg.check_original(c)
    if not ok:
        raise RuntimeError(f"originality check failed: {why}")
    t_cal = time.time() - t0
    version, lock = lock_course(c, outdir, preflight_runs, log)
    t_pre = time.time() - t0 - t_cal
    results = official_run(c, outdir, lock, log)
    t_off = time.time() - t0 - t_cal - t_pre
    log(f"    official: winner={results['standings'][0]} top3={results['standings'][:3]} seed=...{results['seed'][-6:]}")
    race_no = len(reg.rows) + 1
    title = metadata.episode_title(episode_id, c, race_no)
    meta0 = metadata.build(episode_id, c, results, dict(duration_s=0), race_no)
    with open(os.path.join(outdir, "metadata.json"), "w") as f:
        json.dump(meta0, f, indent=2)
    stats = render_episode(outdir, episode_id, title, experiment=experiment, race_no=race_no)
    reg.add(c, episode_id, version)
    meta = metadata.build(episode_id, c, results, stats, race_no)
    meta["experiment"] = experiment
    with open(os.path.join(outdir, "metadata.json"), "w") as f:
        json.dump(meta, f, indent=2)
    bench = dict(calibration_s=round(t_cal, 1), preflight_s=round(t_pre, 1), official_s=round(t_off, 1),
                 render=stats["timings"], total_s=round(time.time() - t0, 1), calibration=hist)
    with open(os.path.join(outdir, "benchmark.json"), "w") as f:
        json.dump(bench, f, indent=2)
    return results, stats, bench
