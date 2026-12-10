"""Add one search page to a run folder's part file, with checks, so collection needs no hand-made JSON.

Two input forms:
  1. Raw connector output (preferred): save the whole find_jobs response as JSON OUTSIDE the project (it holds job
     IDs and job text) and pass it with --raw. With --cursor the page's last job also becomes a velocity probe.
         python addpage.py data/run_<date> "klaviyo" --raw <scratch>/page.json --cursor 30 [--off ID,ID] [--done]
  2. Pipe rows on stdin, one job per line (when you transcribe by hand):
         id|created|tier|budget|hired|offered|to_hire|V/N|spent|reviews|off(0/1)|level(e/i/x)|duration(<1m,1-3m,3-6m,6m+,-)
         python addpage.py data/run_<date> "klaviyo" --velocity "40,2026-11-30T22:32:00Z" < rows.txt

Only hashes, dates, tiers, budgets and bucketed client data reach the part file (snapshot v2 rows). Rows that fail
a check are rejected with a message: a created date in the future or older than 60 days before the snapshot, a tier
the scripts cannot read. Suspicious budgets (placeholders like 123456, hourly above $500) are blanked with a warning.
"""
import argparse
import json
import re
import sys
from datetime import timedelta
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import TIER_MID, norm_tier, utc  # noqa: E402
from jobhash import short_hash  # noqa: E402

MAX_AGE_DAYS = 60
MIN_PROBE_DAYS = 2.0          # same rule as analyze.py
MAX_FIXED = 50000             # above this a fixed budget is almost always a placeholder
MAX_HOURLY = 500
LEVELS = {"e": "entry", "i": "intermediate", "x": "expert", "entry_level": "entry", "intermediate": "intermediate",
          "expert": "expert"}
DURATIONS = {"Less than 1 month": "<1m", "1 to 3 months": "1-3m", "3 to 6 months": "3-6m", "More than 6 months": "6m+"}


def spent_bucket(v):
    v = float(re.sub(r"[^\d.]", "", str(v)) or 0)
    return "0" if v == 0 else "<1k" if v < 1000 else "1k-10k" if v < 10000 else "10k+"


def budget(raw, warn):
    b = str(raw or "").strip().replace(",", "").replace("–", "-")
    if b in ("", "-"):
        return "-"
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", b)]
    if not nums:
        return "-"
    fmt = lambda x: str(int(x)) if x == int(x) else str(x)  # noqa: E731
    if "/h" in b:
        lo, hi = min(nums), max(nums)
        if hi > MAX_HOURLY:
            warn(f"hourly ${hi:g} looks wrong, blanked")
            return "-"
        return f"{fmt(lo)}/h" if lo == hi else f"{fmt(lo)}-{fmt(hi)}/h"
    v = nums[0]
    if v > MAX_FIXED or re.fullmatch(r"(1234+5?6?|9{4,}|0)", fmt(v)):
        warn(f"fixed ${v:g} looks like a placeholder, blanked")
        return "-"
    return f"${fmt(v)}"


def from_raw(job, off_ids):
    c = job.get("client") or {}
    act = job.get("job_activity") or {}
    b = job.get("budget") or ""
    if job.get("job_type") == "hourly" and b and "/h" not in b:
        b += "/hr"
    return {"id": str(job.get("id", "")), "created": job.get("created_date", ""), "tier": job.get("proposals_tier", ""),
            "budget": b, "hired": int(act.get("total_hired") or 0), "offered": int(act.get("total_offered") or 0),
            "to_hire": int(job.get("freelancers_to_hire") or 1), "verified": c.get("verification_status") == "VERIFIED",
            "spent": c.get("total_spent") or 0, "reviews": int(c.get("total_reviews") or 0),
            "off": str(job.get("id")) in off_ids, "level": LEVELS.get(job.get("experience_level") or "", ""),
            "duration": DURATIONS.get(job.get("duration") or "", "")}


def from_pipe(line):
    i, created, tier, bud, h, o, f, v, sp, rev, off, lv, du = [x.strip() for x in line.split("|")]
    return {"id": i, "created": created, "tier": tier, "budget": bud, "hired": int(h), "offered": int(o),
            "to_hire": int(f), "verified": v.upper() == "V", "spent": 0 if sp in ("", "-") else sp,
            "reviews": int(rev or 0), "off": off == "1", "level": LEVELS.get(lv, ""),
            "duration": "" if du == "-" else du}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("run", help="run folder with plan.json")
    ap.add_argument("title", help="the title query, exactly as in plan.json")
    ap.add_argument("--raw", help="saved find_jobs response (JSON), kept outside the project")
    ap.add_argument("--cursor", type=int, help="cursor of that page; adds the last job as a velocity probe")
    ap.add_argument("--off", default="", help="comma-separated job IDs that are off-topic (raw mode)")
    ap.add_argument("--velocity", default="", help='extra probes "offset,iso;offset,iso"')
    ap.add_argument("--override", type=float, help="velocity_override in jobs/week")
    ap.add_argument("--notes", default="", help="qualitative notes, appended")
    ap.add_argument("--calls", type=int, default=1)
    ap.add_argument("--done", action="store_true")
    a = ap.parse_args()

    run = Path(a.run)
    plan = json.loads((run / "plan.json").read_text(encoding="utf-8"))
    snap = utc(plan["snapshot_date"])
    if a.title not in {n["title"] for n in plan["niches"]}:
        sys.exit(f"'{a.title}' is not a title query in plan.json")
    slug = re.sub(r"[^a-z0-9]+", "-", a.title.lower()).strip("-")
    path = run / f"part_{slug}.json"
    d = json.loads(path.read_text(encoding="utf-8")) if path.exists() else \
        {"title": a.title, "velocity": [], "jobs": [], "calls": 0, "done": False}
    d["calls"] += a.calls

    probes = [p.split(",", 1) for p in a.velocity.split(";") if p.strip()]
    if a.raw:
        data = json.loads(Path(a.raw).read_text(encoding="utf-8"))
        jobs = data.get("jobs", []) if isinstance(data, dict) else data
        off_ids = {x.strip() for x in a.off.split(",") if x.strip()}
        rows = [from_raw(j, off_ids) for j in jobs]
        if a.cursor is not None and jobs:
            probes.append([a.cursor + len(jobs) - 1, jobs[-1].get("created_date", "")])
    else:
        rows = [from_pipe(ln) for ln in sys.stdin.read().splitlines() if ln.strip() and not ln.startswith("#")]

    for off, iso in probes:
        age = (snap - utc(iso)).total_seconds() / 86400
        if age < MIN_PROBE_DAYS:
            print(f"probe {off} skipped: {age:.1f} days old (the script ignores probes under {MIN_PROBE_DAYS:g} days)")
        elif [int(off), iso] not in d["velocity"]:
            d["velocity"].append([int(off), iso])
    if a.override is not None:
        d["velocity_override"] = a.override
    if a.notes:
        d["notes"] = (d.get("notes", "") + " " + a.notes).strip()

    have = {j["h"] for j in d["jobs"]}
    added, rejected = 0, 0
    for r in rows:
        label = r["id"][-4:] or "?"

        def warn(msg):
            print(f"job …{label}: {msg}")
        try:
            created = utc(r["created"])
        except ValueError:
            warn(f"unreadable date '{r['created']}', rejected")
            rejected += 1
            continue
        age = (snap - created).total_seconds() / 86400
        if age < -1 or age > MAX_AGE_DAYS:
            warn(f"created {r['created']} is {age:.0f} days from the snapshot (typo in the year?), rejected")
            rejected += 1
            continue
        tier = norm_tier(r["tier"])
        if tier not in TIER_MID and not tier.isdigit():
            warn(f"unknown proposals tier '{r['tier']}', rejected")
            rejected += 1
            continue
        h = short_hash(r["id"])
        if h in have:
            continue
        filled = "hired" if r["hired"] >= max(1, r["to_hire"]) else ("offer" if r["offered"] > 0 else "")
        row = {"h": h, "created": created.strftime("%Y-%m-%dT%H:%M:%SZ"), "queries": [a.title], "tier": tier,
               "budget": budget(r["budget"], warn), "filled": filled,
               "client": {"verified": r["verified"], "spent": spent_bucket(r["spent"]), "reviews": r["reviews"]}}
        if r["off"]:
            row["off"] = True
        if r["level"]:
            row["labels"] = {"level": r["level"]}
        if r["duration"]:
            row["duration"] = r["duration"]
        d["jobs"].append(row)
        have.add(h)
        added += 1
    if a.done:
        d["done"] = True
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{a.title}: +{added} jobs ({rejected} rejected), total {len(d['jobs'])}, probes {len(d['velocity'])}, "
          f"calls {d['calls']}, done={d['done']}")


if __name__ == "__main__":
    main()
