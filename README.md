# World Marble Champion — automated production pipeline

Original simulated marble-racing series: 3 vertical clips a day (50–55 s, 1080×1920, H.264/AAC),
each published as a YouTube Short and a Facebook Reel **only after email approval**.

## How the pieces run (all cloud, THB 0)

| Stage (agent) | Runs on | Code |
|---|---|---|
| Executive Producer: daily slate, retries, manifest | GitHub Actions cron 12:15 Bangkok | `wmc/cli.py`, `wmc/producer.py` |
| Race Designer & Simulation Engineer | GitHub Actions | `wmc/course.py`, `wmc/sim.py`, `wmc/registry.py` |
| Creative Director & Graphics | GitHub Actions | `wmc/render.py`, `wmc/countries.py`, `assets/fonts` (SIL OFL) |
| Camera Director & Video Editor | GitHub Actions | `wmc/render.py` (shot plan), `wmc/edit.py` |
| Sound Designer | GitHub Actions | `wmc/audio.py` (100% synthesised) |
| Independent QC | GitHub Actions | `wmc/qc.py` → `qc_report.json` |
| Delivery (private) | GitHub Actions → private release of this private repo | `.github/workflows/daily.yml` |
| Email Approval Agent | Google Apps Script, 15:00 + every 5 min | `apps_script/Code.gs` |
| Publishing & Reliability Agent | Google Apps Script | `apps_script/Code.gs` |
| Analytics & Improvement | Apps Script (24 h / 7 d, Monday report) + `experiments.json` | `apps_script/Code.gs`, `wmc/experiments.py` |

Daily timeline (Asia/Bangkok): 12:15 render starts → ~12:45 private release ready → 15:00 approval email →
cutoffs 17:44 / 18:33 / 19:11 → native scheduling to 18:44 / 19:33 / 20:11 → verification → delivery summary ~20:25.

## Fairness rules (enforced in code)
* Identical marbles: radius 28, mass 1, friction 0.3, elasticity 0.42. Country codes never enter physics.
* Course is generated, calibrated and **locked** (hash + timestamp) before the official seed is drawn
  from the OS CSPRNG. One official run. Technical failure → VOID with reason, then a fresh draw.
  Results never trigger a redraw; a render failure re-renders the stored log (`wmc.cli rerender`).
* Start: "draw chamber" — seeded random air-jet kicks (same rule for every marble) before the floor opens.
* Preflight: 20 randomised simulations per course; permutation test on start x / y / distance from centre.
  Course rejected before the draw if any p < 0.01.
* Ranking: crossing time interpolated at 1/240 s, seeded equal-probability tiebreak, unfinished by depth.
* Uniform anti-jam rule: any marble still for 2.5 s gets the same-size random nudge.

## Commands
```
pip install -r requirements.txt            # plus ffmpeg
python -m wmc.cli produce-day --date 2026-12-16 --out out
python -m wmc.cli rerender --ep out/2026-12-16/E1
python -m wmc.cli registry --stage peg_storm
node tests/approval_dryrun.test.js          # approval/publishing dry run (mocked platforms)
```

## One-time setup (owner)
See `SETUP.md`.
