"""Command line entry points used by the cloud workflow.

  python -m wmc.cli produce-day --date 2026-12-16 --out out/      # EP: slate -> 3 episodes -> QC -> manifest
  python -m wmc.cli rerender --ep out/2026-12-16/E1                 # re-render the same official log
  python -m wmc.cli registry --stage peg_storm                      # search originality registry
"""
from __future__ import annotations
import argparse, datetime as dt, json, os, sys, time, traceback

from . import delivery, experiments, metadata, producer, qc, registry

SLOTS_BKK = ["18:44", "19:33", "20:11"]          # fixed by the owner; UTC 11:44, 12:33, 13:11
BKK = dt.timezone(dt.timedelta(hours=7))


def slot_iso(date, hhmm):
    h, m = map(int, hhmm.split(":"))
    d = dt.datetime.strptime(date, "%Y-%m-%d").replace(hour=h, minute=m, tzinfo=BKK)
    return d.isoformat(), d.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def produce_day(date, out, reg_path, preflight_runs=20, slate_seed=None):
    day_dir = os.path.join(out, date)
    os.makedirs(day_dir, exist_ok=True)
    reg = registry.Registry(reg_path)
    batch_id = "B" + date.replace("-", "")
    concepts = producer.slate(date, reg, slate_seed)
    exp = experiments.plan_for(date)
    eps = []
    logf = open(os.path.join(day_dir, "producer.log"), "a")
    log = lambda m: (print(m), logf.write(m + "\n"), logf.flush())
    t0 = time.time()
    for k, concept in enumerate(concepts, 1):
        ep_id = f"WMC-{date.replace('-', '')}-E{k}"
        ep_dir = os.path.join(day_dir, f"E{k}")
        local_bkk, utc = slot_iso(date, SLOTS_BKK[k - 1])
        arm, val = experiments.arm_for(date, k, exp)
        xp = dict(variable=exp["variable"], arm=arm, value=val) if arm else None
        rec = dict(episode_id=ep_id, revision=1, slot_bkk=local_bkk, slot_utc=utc, concept=concept, dir=f"E{k}", experiment=xp)
        for attempt in range(3):          # concept-level retries happen BEFORE any official draw
            try:
                results, stats, bench = producer.produce_episode(concept, ep_dir, ep_id, reg, log, preflight_runs, experiment=xp)
                rep = qc.run(ep_dir)
                if rep["passed"]:
                    delivery.make_preview(ep_dir)
                    rec["fingerprint"] = delivery.fingerprint(ep_dir)
                    rec["race_tag"] = json.load(open(os.path.join(ep_dir, "metadata.json")))["race_tag"]
                rec.update(status="READY" if rep["passed"] else "QC_FAILED", duration_s=stats["duration_s"],
                           qc_passed=rep["passed"], failed_checks=[c["check"] for c in rep["checks"] if not c["ok"]],
                           benchmark=bench)
                break
            except RuntimeError as e:
                msg = str(e)
                log(f"[{ep_id}] attempt {attempt} failed: {msg}")
                if os.path.exists(os.path.join(ep_dir, "results.json")):
                    # official race already happened: never redraw; only re-render is allowed
                    rec.update(status="RENDER_FAILED", error=msg)
                    break
                # first retry keeps the stage line-up with a new layout; after that, try a fresh concept
                fresh = "originality" in msg or attempt >= 1
                concept = producer.slate(date, reg, None, n=1)[0] if fresh else dict(concept, design_seed=concept["design_seed"] + 7919)
                rec["concept"] = concept
                rec.update(status="FAILED", error=msg)
            except Exception as e:
                log(traceback.format_exc())
                rec.update(status="FAILED", error=repr(e))
                if os.path.exists(os.path.join(ep_dir, "results.json")):
                    break
        eps.append(rec)
    manifest = dict(batch_id=batch_id, date=date, created_at=dt.datetime.utcnow().isoformat() + "Z", episodes=eps,
                    produce_seconds=round(time.time() - t0, 1))
    with open(os.path.join(day_dir, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser("wmc")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("produce-day"); p.add_argument("--date"); p.add_argument("--out", default="out"); p.add_argument("--registry", default="registry/courses.jsonl"); p.add_argument("--preflight-runs", type=int, default=20)
    p = sub.add_parser("rerender"); p.add_argument("--ep", required=True)
    p = sub.add_parser("upload"); p.add_argument("--day", required=True)
    p = sub.add_parser("registry"); p.add_argument("--registry", default="registry/courses.jsonl"); p.add_argument("--stage"); p.add_argument("--theme"); p.add_argument("--episode")
    a = ap.parse_args(argv)
    if a.cmd == "produce-day":
        date = a.date or (dt.datetime.now(BKK) + dt.timedelta(days=0)).strftime("%Y-%m-%d")
        m = produce_day(date, a.out, a.registry, a.preflight_runs)
        print(json.dumps({e["episode_id"]: e["status"] for e in m["episodes"]}))
        sys.exit(0 if any(e["status"] == "READY" for e in m["episodes"]) else 2)
    if a.cmd == "rerender":
        meta = json.load(open(os.path.join(a.ep, "metadata.json")))
        n = meta.get("race_no")
        producer.render_episode(a.ep, meta["episode_id"], metadata.episode_title(meta["episode_id"], None, n), experiment=meta.get("experiment"), race_no=n)
        print(json.dumps(qc.run(a.ep)["passed"]))
    if a.cmd == "upload":
        delivery.upload_day(a.day, os.environ["WMC_DRIVE_FOLDER_ID"],
                            (os.environ["GOOGLE_CLIENT_ID"], os.environ["GOOGLE_CLIENT_SECRET"], os.environ["GOOGLE_REFRESH_TOKEN"]))
    if a.cmd == "registry":
        for r in registry.Registry(a.registry).search(a.stage, a.theme, a.episode):
            print(json.dumps({k: r[k] for k in ("episode_id", "stage_types", "theme", "geometry_hash")}))


if __name__ == "__main__":
    main()
