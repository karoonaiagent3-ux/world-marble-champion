"""English public copy, generated from official results only (no outcome spoilers in titles)."""
from __future__ import annotations
from . import countries

YT_TITLE_MAX, YT_DESC_MAX, FB_DESC_MAX = 100, 5000, 2200


def episode_title(episode_id, c, race_no=None):
    return f"RACE #{race_no:03d}" if race_no else "RACE"


def race_tag(race_no):
    return f"WMC-R{race_no:03d}"


def build(episode_id, c, results, stats, race_no=None):
    stages = " → ".join(s["title"].title() for s in c["stages"])
    n = len(c["stages"])
    top3 = results["standings"][:3]
    yt_title = f"30 Nations, {n} Stages, One Marble Champion | World Marble Champion #Shorts"
    label = f"Race #{race_no:03d}" if race_no else "Race"
    body = (f"World Marble Champion — {label}\n"
            f"30 national marbles race through {n} stages: {stages}.\n\n"
            "This is a computer simulation. Every marble has the same size, mass, friction and bounce; "
            "start positions and the race seed are drawn at random after the course is locked, and the race is run once.\n\n"
            "Which nation are you backing next time? Tell us in the comments.\n\n"
            "#marblerace #marblerun #simulation #worldmarblechampion")
    fb = (f"30 nations. {n} stages. One champion. 🏁\n{stages}\n\n"
          "Simulated race: identical marbles, random start positions, one official run.\n"
          "#marblerace #simulation #worldmarblechampion")
    meta = dict(
        episode_id=episode_id, race_no=race_no, race_tag=race_tag(race_no) if race_no else episode_id, course_version=results["course_version"], seed=results["seed"],
        duration_s=stats["duration_s"], podium=top3,
        podium_names=[countries.name(c_) for c_ in top3],
        youtube=dict(title=yt_title[:YT_TITLE_MAX], description=body[:YT_DESC_MAX], tags=["marble race", "simulation", "world marble champion", "marble run"],
                     categoryId="20", madeForKids=False, containsSyntheticMedia=False),
        facebook=dict(title=f"World Marble Champion — {label}", description=fb[:FB_DESC_MAX]),
    )
    return meta
