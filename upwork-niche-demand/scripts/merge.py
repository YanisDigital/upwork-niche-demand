"""Merge per-niche part files from a collection run into one snapshot v2, and report what is still missing.

Usage:
    python merge.py data/run_<date>                       # status: which niches are done, which are missing
    python merge.py data/run_<date> --write data/niches_<date>.json

The run folder holds plan.json (snapshot_date, niche, source, niches: [{name, group, title}]) and one
part_<slug>.json per title query, written by whoever collected it (you or a subagent):
    {"title": "klaviyo", "velocity": [[40, "2026-11-23T22:32:00Z"]], "jobs": [job rows], "calls": 3, "done": true}
A part with "done": false is a checkpoint: the run can resume from it after a context reset or a rate-limit stall.

Merging dedupes jobs by hash (queries are united), keeps only the job fields of snapshot v2 and refuses rows
whose hash is not a jobhash.py hash, so raw IDs, URLs, names or job text cannot reach the snapshot.
Standard library only. Format: references/collection.md.
"""
import sys
if hasattr(sys.stdout, "reconfigure"):  # Windows consoles default to a legacy codepage and choke on Cyrillic notes
    sys.stdout.reconfigure(encoding="utf-8")
import argparse
import json
import re
import sys
from pathlib import Path

JOB_KEYS = {"h", "created", "queries", "tier", "budget", "filled", "client", "duration", "workload", "units", "off",
            "labels", "in_base"}
CLIENT_KEYS = {"verified", "spent", "reviews"}
SPENT = {"0", "<1k", "1k-10k", "10k+"}
HASH = re.compile(r"^[0-9a-f]{10}$")
MAX_LABEL = 40  # label values are short generic words, never copied job text


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-") or "query"


def clean_job(j, problems):
    """Keep only whitelisted, bucketed fields; return None for a row that cannot be trusted."""
    if not isinstance(j, dict) or not HASH.match(str(j.get("h", ""))) or not j.get("created"):
        problems.append(f"dropped a row without a valid 10-char hash or created date: keys {sorted(j)[:6] if isinstance(j, dict) else type(j).__name__}")
        return None
    extra = set(j) - JOB_KEYS
    if extra:
        problems.append(f"{j['h']}: removed fields {sorted(extra)}")
    out = {k: v for k, v in j.items() if k in JOB_KEYS}
    c = out.get("client")
    if c is not None:
        if not isinstance(c, dict):
            out.pop("client")
        else:
            if set(c) - CLIENT_KEYS:
                problems.append(f"{j['h']}: removed client fields {sorted(set(c) - CLIENT_KEYS)}")
            c = {k: v for k, v in c.items() if k in CLIENT_KEYS}
            if "spent" in c and str(c["spent"]) not in SPENT:
                problems.append(f"{j['h']}: client spend '{c['spent']}' is not a bucket; dropped")
                c.pop("spent")
            out["client"] = c
    labels = out.get("labels")
    if isinstance(labels, dict):
        for k, v in list(labels.items()):
            vals = v if isinstance(v, list) else [v]
            if any(len(str(x)) > MAX_LABEL for x in vals):
                problems.append(f"{j['h']}: label '{k}' longer than {MAX_LABEL} chars removed (labels are short words, not job text)")
                labels.pop(k)
    return out


def load(run):
    plan = json.loads((run / "plan.json").read_text(encoding="utf-8"))
    parts = {}
    for p in sorted(run.glob("part_*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        parts[str(d.get("title", "")).strip().lower()] = d
    return plan, parts


def status(plan, parts):
    rows, calls = [], 0
    for n in plan["niches"]:
        p = parts.get(n["title"].strip().lower())
        calls += (p or {}).get("calls", 0)
        state = "missing" if p is None else ("done" if p.get("done") else "partial")
        mature = 0
        if p:
            mature = len([j for j in p.get("jobs", []) if j.get("tier")])
        rows.append((n["title"], state, len((p or {}).get("velocity", [])), mature))
    return rows, calls


def merge(plan, parts):
    problems, jobs = [], {}
    niches = []
    for n in plan["niches"]:
        q = n["title"].strip().lower()
        p = parts.get(q, {})
        niche = {k: v for k, v in n.items()}
        if p.get("velocity"):
            niche["velocity"] = p["velocity"]
        if p.get("velocity_override") is not None:
            niche["velocity_override"] = p["velocity_override"]
        niches.append(niche)
        for raw in p.get("jobs", []):
            j = clean_job(raw, problems)
            if j is None:
                continue
            qs = set(j.get("queries") or []) | {n["title"]}
            if j["h"] in jobs:
                old = jobs[j["h"]]
                old["queries"] = sorted(set(old["queries"]) | qs)
                for k, v in j.items():
                    if k != "queries" and old.get(k) in (None, "", "-") and v not in (None, "", "-"):
                        old[k] = v
            else:
                j["queries"] = sorted(qs)
                jobs[j["h"]] = j
    snap = {k: plan[k] for k in ("snapshot_date", "niche", "source") if k in plan}
    snap["niches"] = niches
    snap["jobs"] = sorted(jobs.values(), key=lambda j: j["created"], reverse=True)
    return snap, problems


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run")
    ap.add_argument("--write", help="path of the snapshot to write")
    a = ap.parse_args()
    run = Path(a.run)
    plan, parts = load(run)
    rows, calls = status(plan, parts)
    print(f"{'query':<28} {'state':<8} {'probes':>6} {'jobs':>5}")
    for q, st, pr, m in rows:
        print(f"{q[:28]:<28} {st:<8} {pr:>6} {m:>5}")
    todo = [q for q, st, _, _ in rows if st != "done"]
    print(f"\n{len(rows) - len(todo)}/{len(rows)} done, {calls} calls logged" + (f"; next: {', '.join(todo)}" if todo else ""))
    for q, d in parts.items():
        if d.get("notes"):
            print(f"notes [{q}]: {str(d['notes'])[:300]}")
    unplanned = set(parts) - {n["title"].strip().lower() for n in plan["niches"]}
    if unplanned:
        print(f"parts not in plan.json (ignored): {', '.join(sorted(unplanned))}")
    if a.write:
        snap, problems = merge(plan, parts)
        for p in problems:
            print("warning:", p, file=sys.stderr)
        Path(a.write).write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Wrote {a.write}: {len(snap['niches'])} niches, {len(snap['jobs'])} unique jobs")


if __name__ == "__main__":
    main()
