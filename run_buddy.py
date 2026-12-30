#!/usr/bin/env python3
"""Read Apple Watch runs (one JSON file each), choose the next run, post to Discord."""
import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# (run minutes, walk minutes, session minutes); walk 0 means continuous
LADDER = [(1, 1, 25), (2, 1, 30), (3, 1, 30), (5, 1, 30), (8, 1, 35), (30, 0, 30)]
START_LEVEL = 1


def load_runs(folder):
    runs, problems = [], []
    for path in sorted(Path(folder).glob("*.json")):
        try:
            d = json.loads(path.read_text())
            run = {
                "id": path.name,
                "start": datetime.fromisoformat(d["start"].replace("Z", "+00:00")).replace(tzinfo=None),
                "miles": float(d["distance_mi"]),
                "minutes": float(d["duration_min"]),
                "hr": float(d["avg_hr"]),
            }
            if min(run["miles"], run["minutes"], run["hr"]) <= 0:
                raise ValueError("distance, duration and heart rate must be above zero")
            runs.append(run)
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as e:
            problems.append(f"{path.name}: {e!r}")
    return sorted(runs, key=lambda r: r["start"]), problems


def pace(run):
    secs = round(run["minutes"] * 60 / run["miles"])
    return f"{secs // 60}:{secs % 60:02d}/mi"


def meters_per_beat(run):
    return run["miles"] * 1609.344 / (run["minutes"] * run["hr"])


def level_for(runs, cap):
    """Two runs at/under the cap move up a step; two in a row 15+ over move down."""
    level, good, high = START_LEVEL, 0, 0
    for r in runs:
        if r["hr"] <= cap:
            good, high = good + 1, 0
        elif r["hr"] >= cap + 15:
            good, high = 0, high + 1
        else:
            high = 0
        if good == 2:
            level, good = min(level + 1, len(LADDER) - 1), 0
        if high == 2:
            level, high = max(level - 1, 0), 0
    return level


def next_run(runs, cfg):
    cap = cfg["easy_hr_cap"]
    plan_start = datetime.fromisoformat(cfg["plan_start"])
    planned = [r for r in runs if r["start"] >= plan_start]
    last = runs[-1]
    level = level_for(planned, cap)
    when = (last["start"] + timedelta(days=2)).strftime("%A %b %d").replace(" 0", " ")
    week = max(0, (last["start"] - plan_start).days // 7)

    # A hard day needs clearance, the top step, and two easy runs since the last one.
    since_hard = 0
    for r in reversed(planned):
        if r["hr"] > cap + 10:
            break
        since_hard += 1
    if (cfg["hard_sessions_enabled"] and level == len(LADDER) - 1
            and since_hard >= 2 and week % 4 != 3):
        return when, "Hard day: 10 min easy, 4 x (3 min hard / 3 min easy jog), 5 min easy."

    run, walk, total = LADDER[level]
    note = ""
    if week % 4 == 3:
        total, note = round(total * 0.75), " Lighter week."
    shape = f"repeat {run} min easy jog / {walk} min walk" if walk else "continuous easy jog"
    return when, (f"Easy {total} min: {shape}.{note} You should be able to speak in full "
                  f"sentences. Walk whenever heart rate goes above about {cap}.")


def message(runs, cfg):
    last = runs[-1]
    lines = [f"**Run logged: {last['start']:%b %d}**",
             f"{last['miles']:.2f} mi in {last['minutes']:.0f} min, {pace(last)}, avg HR {last['hr']:.0f}"]
    before = [r for r in runs[:-1] if last["start"] - r["start"] <= timedelta(days=28)]
    if before:
        base = sum(map(meters_per_beat, before)) / len(before)
        change = (meters_per_beat(last) / base - 1) * 100
        lines.append(f"Distance per heartbeat: {change:+.0f}% vs your last 4 weeks")
    week = [r for r in runs if last["start"] - r["start"] < timedelta(days=7)]
    lines.append(f"Last 7 days: {len(week)} run(s), {sum(r['miles'] for r in week):.1f} mi")
    if last["hr"] >= cfg["high_hr_alert"]:
        lines.append(f"⚠️ Average HR was {last['hr']:.0f}. That is very high. Keep it easy and get it "
                     "checked by a doctor if you haven't.")
    when, plan = next_run(runs, cfg)
    lines += ["", f"**Next run: {when} or later**", plan]
    return "\n".join(lines)


def post(url, text):
    body = json.dumps({"content": text, "allowed_mentions": {"parse": []}}).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json",
                                             "User-Agent": "run-buddy/1.0"})
    with urllib.request.urlopen(req, timeout=20):
        pass


def webhook_url():
    """Environment variable first, then the DISCORD_WEBHOOK_URL= line in .env."""
    url = os.environ.get("DISCORD_WEBHOOK_URL", "")
    env = ROOT / ".env"
    if not url and env.exists():
        for line in env.read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "DISCORD_WEBHOOK_URL":
                url = value.strip().strip("\"'")
    return url


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runs", help="folder of run files (default: runs_folder in config.json)")
    p.add_argument("--dry-run", action="store_true", help="print the message without posting")
    args = p.parse_args()
    cfg = json.loads((ROOT / "config.json").read_text())
    folder = Path(args.runs or cfg["runs_folder"]).expanduser()
    if not folder.is_dir():
        sys.exit(f"Runs folder not found: {folder}")
    runs, problems = load_runs(folder)
    for problem in problems:
        print("Skipped", problem, file=sys.stderr)
    if not runs:
        sys.exit("No runs found.")
    if args.dry_run:
        print(message(runs, cfg))
        return
    state = ROOT / "posted.json"
    posted = set(json.loads(state.read_text())) if state.exists() else set()
    if runs[-1]["id"] in posted:
        print("Nothing new.")
        return
    url = webhook_url()
    if not url:
        sys.exit("Add your webhook URL to .env first, or use --dry-run.")
    post(url, message(runs, cfg))
    state.write_text(json.dumps(sorted(posted | {r["id"] for r in runs})))
    print("Posted.")


if __name__ == "__main__":
    main()
