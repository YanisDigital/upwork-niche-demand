"""Unit and regression tests for the skill's scripts. Standard library only.

Run from the repository root:
    python -m unittest discover -s tests -v
"""
import json
import math
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "upwork-niche-demand"
SCRIPTS = SKILL / "scripts"
GOLDEN = Path(__file__).resolve().parent / "golden"
sys.path.insert(0, str(SCRIPTS))

import analyze  # noqa: E402
import common  # noqa: E402
import jobhash  # noqa: E402
import premium  # noqa: E402

SNAP = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def iso(days_ago):
    return (SNAP - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def probes(rate_per_day, lam, ages):
    """Offsets a search would show for jobs posted at a steady rate that close with hazard lam."""
    pts = []
    for a in ages:
        n = rate_per_day * a if lam == 0 else rate_per_day * (1 - math.exp(-lam * a)) / lam
        pts.append([round(n), iso(a)])
    return pts


class CommonTests(unittest.TestCase):
    def test_wilson_known_values(self):
        self.assertEqual(common.wilson(29, 45), (52, 75))
        self.assertEqual(common.wilson(0, 10), (0, 21))
        self.assertIsNone(common.wilson(0, 0))

    def test_safe_html_drops_scripts_and_handlers(self):
        out = common.safe_html('<b onclick="x()">ok</b><script>alert(1)</script><a href="http://e">link</a>')
        self.assertEqual(out, "<b>ok</b>link")

    def test_safe_html_rejects_url_styles(self):
        self.assertNotIn("style", common.safe_html('<span style="background:url(x)">t</span>'))
        self.assertIn('style="color:red"', common.safe_html('<span style="color:red">t</span>'))

    def test_csv_safe(self):
        for bad in ("=1+1", "+cmd", "-2", "@x"):
            self.assertTrue(common.csv_safe(bad).startswith("'"))
        self.assertEqual(common.csv_safe("ok"), "ok")
        self.assertEqual(common.csv_safe(5), 5)

    def test_md_text(self):
        self.assertEqual(common.md_text("<b>Bold</b> a|b <i>x</i><script>y</script>"), "**Bold** a\\|b *x*y")

    def test_tiers(self):
        self.assertEqual(common.tier_value("20-50"), 35.0)
        self.assertEqual(common.tier_value("23"), 23.0)
        self.assertTrue(common.is_low("10-15"))
        self.assertFalse(common.is_low("15-20"))

    def test_utc(self):
        self.assertEqual(common.utc("2026-12-03T12:00:00Z"), SNAP)
        self.assertEqual(common.utc("2026-12-03T14:00:00+02:00"), SNAP)
        self.assertEqual(common.utc("2026-12-03T12:00:00"), SNAP)

    def test_jobhash_is_short_and_stable(self):
        h = jobhash.short_hash("1000000000000000001")
        self.assertEqual(h, jobhash.short_hash("1000000000000000001"))
        self.assertNotIn("1000000000000000001", h)


class VelocityTests(unittest.TestCase):
    def test_steady_niche(self):
        rate, decay, fast = analyze.weekly_velocity(probes(10, 0, [3, 6, 10]), SNAP)
        self.assertAlmostEqual(rate, 70, delta=1.5)
        self.assertFalse(fast)

    def test_fast_hiring_flag_uses_freshest_probe(self):
        rate, decay, fast = analyze.weekly_velocity(probes(10, 0.3, [3, 10]), SNAP)
        self.assertTrue(fast)
        self.assertGreater(decay, 20)
        self.assertAlmostEqual(rate, probes(10, 0.3, [3])[0][0] / 3 * 7, delta=0.5)

    def test_young_probes_ignored(self):
        self.assertEqual(analyze.weekly_velocity([[5, iso(0.2)]], SNAP), (0.0, None, False))


class EstimateTests(unittest.TestCase):
    def test_recovers_rate_and_lambda(self):
        est = analyze.estimate_rate(probes(20, 0.3, [3, 6, 10]), SNAP)
        self.assertIsNotNone(est)
        self.assertAlmostEqual(est[0], 140, delta=140 * 0.03)
        self.assertAlmostEqual(est[1], 0.3, delta=0.03)
        self.assertEqual(est[2], "probes")

    def test_no_closing_gives_floor(self):
        est = analyze.estimate_rate(probes(20, 0, [3, 6, 10]), SNAP)
        self.assertAlmostEqual(est[0], 140, delta=3)
        self.assertLess(est[1], 0.03)

    def test_refuses_weak_data(self):
        self.assertIsNone(analyze.estimate_rate(probes(20, 0.3, [1, 1.5]), SNAP))  # too young
        self.assertIsNone(analyze.estimate_rate(probes(20, 0.3, [3, 4.5]), SNAP))  # two probes too close

    def test_recheck_lambda_is_used(self):
        est = analyze.estimate_rate(probes(20, 0.2, [3, 8]), SNAP, lam=0.2)
        self.assertEqual(est[2], "recheck")
        self.assertAlmostEqual(est[0], 140, delta=4)


class ClosureTests(unittest.TestCase):
    def test_share_gone_and_half_life(self):
        tracked = [[f"h{i}", iso(5)] for i in range(10)]
        seen = [[f"h{i}", iso(5)] for i in range(5)] + [["new", iso(6)]]
        out = analyze.closure({"seen": seen}, {"tracked": tracked}, SNAP, SNAP - timedelta(days=2))
        self.assertEqual(out["closed_share"], 0.5)
        self.assertAlmostEqual(out["lam"], math.log(2) / 2, places=6)
        self.assertEqual(out["half_life_days"], 2.0)

    def test_too_few_tracked(self):
        out = analyze.closure({"seen": [["a", iso(1)]]}, {"tracked": [["a", iso(1)]]}, SNAP, SNAP - timedelta(days=1))
        self.assertIsNone(out)


class BudgetTests(unittest.TestCase):
    def test_parse_budgets(self):
        hourly, fixed = analyze.parse_budgets(["8-15/h", "15/h", "$400", "-", "$1,000"])
        self.assertEqual(hourly, [11.5, 15.0])
        self.assertEqual(fixed, [400.0, 1000.0])


def niche(name, tiers, rate=10, group="Services", **extra):
    n = {"name": name, "group": group, "title": name.lower(), "relevance": 1.0,
         "velocity": probes(rate, 0, [3, 9]), "tiers": tiers, "budgets": ["20-30/h", "$500"]}
    n.update(extra)
    return n


class AnalyzeTests(unittest.TestCase):
    def snapshot(self, niches):
        return {"snapshot_date": iso(0), "niche": "Test", "niches": niches}

    def test_umbrella_is_reference_only(self):
        niches = [niche(f"N{i}", ["<5", "20-50", "50+"], rate=5 + i) for i in range(5)]
        niches.append(niche("All", ["20-50"], rate=200, group="Umbrella"))
        rows = analyze.analyze(self.snapshot(niches))
        umb = [r for r in rows if r["umbrella"]]
        self.assertEqual(len(umb), 1)
        self.assertNotIn("score", umb[0])
        self.assertTrue(all("score" in r for r in rows if not r["umbrella"]))

    def test_no_score_below_min_rows(self):
        rows = analyze.analyze(self.snapshot([niche("A", ["<5"]), niche("B", ["50+"])]))
        self.assertTrue(all(r.get("score") is None for r in rows))

    def test_filled_jobs_leave_low_share(self):
        n = niche("A", ["<5", "<5", "20-50", "50+"], filled=["hired", "", "", ""])
        r = analyze.analyze(self.snapshot([n]))[0]
        self.assertEqual(r["low_comp_share"], 0.25)
        self.assertEqual(r["filled_share"], 0.25)

    def test_response_window(self):
        fresh = [[iso(h / 24), t] for h, t in [(2, "<5")] * 6 + [(9, "5-10")] * 5 + [(18, "20-50")] * 5]
        data = self.snapshot([niche("A", ["20-50", "50+", "10-15"], fresh=fresh)])
        rw = {b["key"]: b for b in analyze.response_window(data)}
        self.assertEqual(rw["0-6"]["low"], 1.0)
        self.assertEqual(rw["12-24"]["over20"], 1.0)
        self.assertEqual(rw["mature"]["n"], 3)
        self.assertIsNone(analyze.response_window(self.snapshot([niche("A", ["<5"], fresh=fresh[:3])])))

    def test_posting_hours(self):
        fresh = [[(SNAP - timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ"), "<5"] for h in range(0, 48)]
        ph = analyze.posting_hours(self.snapshot([niche("A", ["<5"], fresh=fresh)]))
        self.assertGreaterEqual(ph["n"], analyze.MIN_POSTED)
        self.assertAlmostEqual(sum(ph["blocks"]), 1.0)


def job(h, days, tier="<5", budget="20/h", q=("A",), **extra):
    j = {"h": h, "created": iso(days), "queries": list(q), "tier": tier, "budget": budget,
         "client": {"verified": True, "spent": "<1k", "reviews": 1}}
    j.update(extra)
    return j


class JobRowTests(unittest.TestCase):
    def test_parse_budget_and_token(self):
        self.assertEqual(common.parse_budget("$8.00–15.00/hr")["mid"], 11.5)
        self.assertEqual(common.parse_budget("1,000.00"), {"kind": "fixed", "value": 1000.0})
        self.assertIsNone(common.parse_budget("-"))
        self.assertTrue(common.is_token("5/h"))
        self.assertTrue(common.is_token("$60"))
        self.assertFalse(common.is_token("$400"))

    def test_credible(self):
        self.assertTrue(common.credible(job("a", 4)))
        self.assertFalse(common.credible(job("a", 4, client={"verified": False, "spent": "10k+", "reviews": 5})))
        self.assertFalse(common.credible(job("a", 4, client={"verified": True, "spent": "0", "reviews": 0})))
        self.assertFalse(common.credible(job("a", 4, budget="$50")))
        self.assertIsNone(common.credible({"budget": "$400"}))

    def test_expand_jobs_builds_lists(self):
        jobs = [job("a", 1), job("b", 4, "20-50"), job("c", 5, filled="hired"), job("d", 20), job("e", 4, off=True)]
        data = {"snapshot_date": iso(0), "niches": [{"name": "A", "title": "A", "velocity": [[5, iso(4)]]},
                                                    {"name": "B", "title": "B", "tiers": ["50+"]}],
                "jobs": jobs + [job("f", 4, q=["B"])]}
        out = analyze.expand_jobs(data)
        a, b = out["niches"]
        self.assertEqual(a["tiers"], ["20-50", "<5"])           # mature only (3-14 days), off-topic dropped
        self.assertEqual(a["filled"], ["", "hired"])
        self.assertEqual(a["quality"], [True, True])
        self.assertEqual(len(a["fresh"]), 1)
        self.assertEqual(a["relevance"], 0.8)
        self.assertEqual(b["tiers"], ["50+"])                    # v1 list wins
        self.assertNotIn("tiers", data["niches"][0])             # input is not mutated

    def test_overlap_pairs(self):
        jobs = [job(f"x{i}", 4, q=["A", "B"]) for i in range(3)] + [job(f"a{i}", 4) for i in range(3)] \
            + [job(f"b{i}", 4, q=["B"]) for i in range(5)]
        data = {"snapshot_date": iso(0), "jobs": jobs,
                "niches": [{"name": "A", "title": "A"}, {"name": "B", "title": "B"}]}
        self.assertEqual(analyze.overlap_pairs(data), [("A", "B", 3, 6, 8)])


class SampleTests(unittest.TestCase):
    def data(self):
        jobs = [job("1", 4, "<5", "$400", units=4, labels={"kind": "only", "with": []}),
                job("2", 5, "50+", "20/h", labels={"kind": "only", "with": ["google"]}),
                job("3", 1, "<5", "30/h", labels={"kind": "combo", "with": ["google", "tiktok"]}),
                job("4", 6, "10-15", "$1000", units=10, filled="hired", labels={"kind": "combo", "with": ["google"]}),
                job("5", 4, "5-10", "$300", in_base=False, labels={"kind": "only"})]
        return {"snapshot_date": iso(0), "title": "T", "jobs": jobs,
                "queries": [{"title": "A", "velocity": [[10, iso(5)]], "relevance": 0.5}],
                "tables": [{"key": "kind"}, {"key": "with", "multi": True, "empty": "nothing"}]}

    def test_build(self):
        import sample
        res = sample.build(self.data())
        self.assertEqual(res["base_n"], 4)
        self.assertEqual(res["volume"][0]["wk"], 7.0)
        kind = dict(res["tables"][0]["rows"])
        self.assertEqual(kind["only"]["n"], 2)
        self.assertEqual(kind["only"]["unit"], 100.0)
        self.assertEqual(kind["only"]["low"], 0.5)               # 1 of 2 mature
        self.assertEqual(kind["combo"]["mature_n"], 1)           # job 3 is too fresh
        self.assertIsNone(kind["combo"]["low"])                  # the only mature job is already hired
        with_ = dict(res["tables"][1]["rows"])
        self.assertEqual(with_["google"]["n"], 3)
        self.assertEqual(with_["nothing"]["n"], 1)

    def test_cli_all_languages(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "s.json"
            d = self.data()
            d["jobs"][0]["labels"]["kind"] = "<script>alert(1)</script>"
            src.write_text(json.dumps(d), encoding="utf-8")
            for lang in ("en", "ru", "uk"):
                res = subprocess.run([sys.executable, str(SCRIPTS / "sample.py"), str(src), "--lang", lang,
                                      "--out", str(Path(tmp) / lang)], capture_output=True, text=True, encoding="utf-8",
                                     env={"PYTHONUTF8": "1", "PATH": "",
                                          "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")})
                self.assertEqual(res.returncode, 0, res.stderr)
                stem = Path(tmp) / lang / f"upwork_sample_t_{iso(0)[:10]}"
                for ext in (".html", ".md", ".csv"):
                    self.assertTrue(stem.with_suffix(ext).exists(), ext)
                self.assertNotIn("<script", stem.with_suffix(".html").read_text(encoding="utf-8").lower())


def row(name, score, n=20, ci=(30, 50), demand=20.0, low=0.4, rate=20.0, **extra):
    r = {"name": name, "score": score, "sample_n": n, "low_ci": ci, "demand_wk": demand, "low_comp_share": low,
         "hourly_median": rate, "hourly_n": 5, "fixed_n": 0, "open_slots_wk": round(demand * low, 1), "umbrella": False}
    r.update(extra)
    return r


class ReportTests(unittest.TestCase):
    def test_reliability(self):
        self.assertEqual(analyze.reliability(row("a", 1, n=20, ci=(30, 55))), "solid")
        self.assertEqual(analyze.reliability(row("a", 1, n=20, ci=(20, 60))), "fair")
        self.assertEqual(analyze.reliability(row("a", 1, n=5)), "thin")

    def test_decision_confidence(self):
        d = analyze.decision([row("A", 90), row("B", 60), row("C", 40)])
        self.assertEqual((d["best"]["name"], d["conf"], d["ties"]), ("A", "high", []))
        d = analyze.decision([row("A", 90), row("B", 85), row("C", 82)])
        self.assertEqual(d["conf"], "low")                                   # three-way tie
        d = analyze.decision([row("A", 90, n=10), row("B", 50)])
        self.assertEqual(d["conf"], "mid")
        self.assertIsNone(analyze.decision([row("A", None)]))

    def test_opportunity_map(self):
        rows = [row(f"N{i}", 50 + i, demand=5 * (i + 1), rate=10 + i) for i in range(4)]
        svg = analyze.opportunity_svg(rows, analyze.LABELS["en"])
        self.assertEqual(svg.count("<circle"), 4)
        self.assertEqual(analyze.opportunity_svg(rows[:2], analyze.LABELS["en"]), "")


class TrendTests(unittest.TestCase):
    def test_series_and_change(self):
        import trend
        a = [row("Klaviyo", 50, demand=40, ci=(20, 40), title="klaviyo"), row("Tiny", 40, demand=3, title="tiny")]
        b = [row("Klaviyo", 50, demand=60, ci=(50, 70), low=0.6, title="Klaviyo"), row("Tiny", 40, demand=4.5, title="tiny")]
        dates, ser = trend.series([("2026-12-08", b), ("2026-12-01", a)])
        self.assertEqual(dates, ["2026-12-01", "2026-12-08"])
        c = trend.change(ser["klaviyo"]["points"])
        self.assertEqual((c["pct"], c["trend"]), (50, "up"))
        self.assertTrue(c["low"]["proven"])
        self.assertEqual(trend.change(ser["tiny"]["points"])["trend"], "flat")  # +50% but only 1.5 jobs/week

    def test_spark_shared_scale(self):
        import trend
        flat = trend.spark([{"demand_wk": 100}, {"demand_wk": 99}])
        self.assertIn("M4.0,15.0 L116.0,15", flat)


class MergeTests(unittest.TestCase):
    def test_merge_dedupes_and_strips(self):
        import merge
        plan = {"snapshot_date": iso(0), "niche": "T", "niches": [{"name": "A", "title": "a"}, {"name": "B", "title": "b"}]}
        j = {"h": "0123456789", "created": iso(4), "tier": "<5", "budget": "-", "url": "https://x", "client":
             {"verified": True, "spent": "$12,345", "name": "Acme"}}
        parts = {"a": {"title": "a", "velocity": [[5, iso(4)]], "jobs": [j, {"h": "RAWID", "created": iso(1)}], "done": True},
                 "b": {"title": "b", "jobs": [dict(j, budget="$400", tier="")], "done": False}}
        snap, problems = merge.merge(plan, parts)
        self.assertEqual(len(snap["jobs"]), 1)
        job_ = snap["jobs"][0]
        self.assertEqual(job_["queries"], ["a", "b"])
        self.assertEqual(job_["budget"], "$400")                  # a missing value is filled from the other part
        self.assertNotIn("url", job_)
        self.assertEqual(job_["client"], {"verified": True})
        self.assertGreaterEqual(len(problems), 3)
        rows, _ = merge.status(plan, parts)
        self.assertEqual([r[1] for r in rows], ["done", "partial"])


class PremiumTests(unittest.TestCase):
    def test_parsers(self):
        self.assertEqual(premium.parse_rate("$40.00–75.00/hr"), (40.0, 75.0))
        self.assertIsNone(premium.parse_rate("$500"))
        self.assertEqual(premium.parse_fixed("1,000.00"), 1000.0)
        self.assertIsNone(premium.parse_fixed("$20"))  # token budget

    def test_classify(self):
        self.assertEqual(premium.classify(45, 13, 5, 3), "premium")
        self.assertEqual(premium.classify(30, 13, 5, 3), "above")
        self.assertEqual(premium.classify(15, 13, 5, 3), "market")
        self.assertEqual(premium.classify(90, 13, 2, 3), "thin")

    def test_fixed_signal_can_decide(self):
        data = {"baseline": {"median_rate": 13, "fixed_median": 250}, "niches": [
            {"name": "Deck", "rates": ["15/h"], "fixed": ["$1500", "$2000", "$1800", "$2500"],
             "peer_fixed": ["$300", "$400", "$500"], "tiers": []}]}
        rows, market = premium.analyze(data)
        self.assertEqual(rows[0]["verdict"], "premium")
        self.assertEqual(rows[0]["basis"], "fixed")


class EndToEndTests(unittest.TestCase):
    def run_script(self, *args):
        return subprocess.run([sys.executable, *args], capture_output=True, text=True, encoding="utf-8",
                              env={"PYTHONUTF8": "1", "PATH": "", "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")})

    def test_example_snapshot_all_languages(self):
        example = SKILL / "references" / "example-snapshot-email.json"
        date = json.loads(example.read_text(encoding="utf-8"))["snapshot_date"][:10]
        with tempfile.TemporaryDirectory() as tmp:
            for lang in ("en", "ru", "uk"):
                out = Path(tmp) / lang
                res = self.run_script(str(SCRIPTS / "analyze.py"), str(example), "--lang", lang, "--out", str(out))
                self.assertEqual(res.returncode, 0, res.stderr)
                stem = out / f"upwork_niche_demand_{date}"
                for ext in (".html", ".md", ".csv"):
                    self.assertTrue(stem.with_suffix(ext).exists(), ext)
                self.assertNotIn("<script", stem.with_suffix(".html").read_text(encoding="utf-8").lower())
            golden = GOLDEN / "example-snapshot-email.csv"
            got = (Path(tmp) / "en" / f"upwork_niche_demand_{date}.csv").read_text(encoding="utf-8-sig")
            self.assertEqual(got, golden.read_text(encoding="utf-8-sig"),
                             "numbers changed for the example snapshot; if intended, regenerate tests/golden")


if __name__ == "__main__":
    unittest.main()


class V010Tests(unittest.TestCase):
    """Connector tier wording, probe age, addpage checks, shortlist groups and pooled facts."""

    def test_norm_tier_accepts_connector_wording(self):
        for raw, short in [("Fewer than 5", "<5"), ("15 to 20", "15-20"), ("20 to 50", "20-50"), ("50+", "50+"),
                           ("10-15", "10-15"), ("23", "23")]:
            self.assertEqual(common.norm_tier(raw), short)
        self.assertEqual(common.tier_value("Fewer than 5"), 2.5)

    def test_young_probes_ignored(self):
        rate, _, _ = analyze.weekly_velocity([[30, iso(1.0)], [40, iso(4.0)]], SNAP)
        self.assertAlmostEqual(rate, 70.0)  # only the 4-day probe counts

    def test_addpage_checks(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run"
            run.mkdir()
            (run / "plan.json").write_text(json.dumps({"snapshot_date": iso(0), "niches": [
                {"name": "MCP", "group": "G", "title": "mcp"}]}), encoding="utf-8")
            page = {"jobs": [
                {"id": "1001", "created_date": iso(4), "budget": "100.00", "job_type": "fixed",
                 "proposals_tier": "15 to 20", "client": {"total_spent": "$13,490", "total_reviews": 5,
                                                         "verification_status": "VERIFIED"},
                 "job_activity": {"total_hired": 0}},
                {"id": "1002", "created_date": "2025-11-30T10:00:00Z", "budget": "50", "proposals_tier": "<5"},
                {"id": "1003", "created_date": iso(5), "budget": "123456", "proposals_tier": "Fewer than 5"}]}
            raw = Path(d) / "page.json"
            raw.write_text(json.dumps(page), encoding="utf-8")
            r = subprocess.run([sys.executable, str(SCRIPTS / "addpage.py"), str(run), "mcp", "--raw", str(raw),
                                "--cursor", "10"], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
            part = json.loads((run / "part_mcp.json").read_text(encoding="utf-8"))
            self.assertEqual(len(part["jobs"]), 2)  # the mistyped year is rejected
            self.assertEqual(part["jobs"][0]["tier"], "15-20")
            self.assertEqual(part["jobs"][0]["client"]["spent"], "10k+")
            self.assertEqual(part["jobs"][1]["budget"], "-")  # placeholder blanked
            self.assertEqual(part["velocity"], [[12, iso(5)]])
            self.assertNotIn("1001", json.dumps(part))  # no raw IDs

    def test_shortlist_groups(self):
        import shortlist
        today = SNAP
        good = {"id": "1", "title": "MCP server", "budget": "100.00", "job_type": "fixed",
                "client": {"total_posted_jobs": 100, "total_reviews": 60, "rating": 4.9, "total_spent": "$5,000",
                           "verification_status": "VERIFIED"},
                "published_date": iso(1), "proposals_tier": "10 to 15", "job_activity": {"total_hired": 0}}
        hired = dict(good, id="2", job_activity={"total_hired": 1})
        locked = dict(good, id="3", description_snippet="someone based in the United States or Canada")
        self.assertEqual(shortlist.evaluate(good, today, 300, 30, [])["group"], "best")
        self.assertEqual(shortlist.evaluate(hired, today, 300, 30, [])["group"], "skip")
        self.assertEqual(shortlist.evaluate(locked, today, 300, 30, [])["group"], "skip")

    def test_facts_pooled(self):
        data = analyze.expand_jobs(json.loads((SKILL / "references" / "example-snapshot-email.json")
                                              .read_text(encoding="utf-8")))
        f = analyze.facts(data, analyze.analyze(data))
        self.assertIn("all_on_topic", f)
        self.assertEqual(len(f["rows"]), len(data["niches"]))
