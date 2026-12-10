"""Helpers shared by analyze.py and premium.py: output safety, proposal tiers, dates, statistics.

Standard library only.
"""
import html
import math
import re
from datetime import datetime, timezone
from html.parser import HTMLParser

# Midpoints of Upwork proposal tiers (Basic plan shows only the tier).
TIER_MID = {"<5": 2.5, "5-10": 7.5, "10-15": 12.5, "15-20": 17.5, "20-50": 35.0, "50+": 60.0}
LOW_LIMIT = 15  # fewer than 15 proposals = a realistic chance to be noticed


def norm_tier(t):
    """Tier as the connector words it ("Fewer than 5", "15 to 20", "50+") -> the short form used in snapshots.

    Short forms and exact counts pass through unchanged, so snapshots in either format keep working.
    """
    t = str(t).strip().replace("\u2013", "-")
    if re.fullmatch(r"(?i)(fewer than|less than|under) *5", t):
        return "<5"
    m = re.fullmatch(r"(\d+) *(?:to|-) *(\d+)", t)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    if re.fullmatch(r"(?i)(50 *\+|more than 50|over 50)", t):
        return "50+"
    return t


# --- Output safety -------------------------------------------------------------------------
# Insights text is written by Claude after reading job posts, which are untrusted third-party
# content. Allow only simple formatting markup in the report so nothing copied from a post can
# run script when the HTML is opened.
ALLOWED_TAGS = {"b", "strong", "i", "em", "code", "br", "p", "ul", "ol", "li", "h2", "h3",
                "div", "span", "small", "table", "thead", "tbody", "tr", "th", "td"}
VOID_TAGS = {"br"}
SAFE_STYLE = re.compile(r"^[\w\s:;%.#,()-]*$")


class _Sanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.skip = 0  # depth inside <script>/<style>, whose content is dropped

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
            return
        if self.skip or tag not in ALLOWED_TAGS:
            return
        kept = []
        for k, v in attrs:
            if v is None:
                continue
            low = v.lower()
            if k == "class" or (k == "style" and SAFE_STYLE.match(v) and "url" not in low and "expression" not in low):
                kept.append(f' {k}="{html.escape(v, quote=True)}"')
        self.out.append(f"<{tag}{''.join(kept)}>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag not in ALLOWED_TAGS or tag in VOID_TAGS:
            return
        self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))


def safe_html(s):
    """Keep simple formatting tags (class/style attributes only); escape or drop everything else."""
    p = _Sanitizer()
    p.feed(str(s))
    p.close()
    return "".join(p.out)


def csv_safe(v):
    """Stop spreadsheet formula injection: text cells starting with = + - @ are prefixed with '."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def esc(s):
    return html.escape(str(s))


def md_text(s):
    """Insights may carry simple HTML (b, i, code); turn it into Markdown and drop the rest."""
    t = str(s)
    for tag, mark in (("b", "**"), ("strong", "**"), ("i", "*"), ("em", "*"), ("code", "`")):
        t = re.sub(rf"</?{tag}(\s[^>]*)?>", mark, t, flags=re.I)
    t = re.sub(r"<br\s*/?>", " ", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(t).replace("|", "\\|").strip()


# --- Proposal tiers and dates ---------------------------------------------------------------
def tier_value(t):
    """Tier string or exact count string -> estimated proposals."""
    t = norm_tier(t)
    if t in TIER_MID:
        return TIER_MID[t]
    return float(t)  # exact count from Freelancer Plus


def is_low(t):
    return tier_value(t) < LOW_LIMIT


def utc(iso):
    """ISO 8601 string (with or without Z / offset) -> aware UTC datetime."""
    dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


# --- Job rows (snapshot v2 and sample files) ------------------------------------------------
MATURE_MIN_DAYS = 3   # younger jobs have not collected their proposals yet
MATURE_MAX_DAYS = 14  # older jobs are mostly filled or dead; keep them out of competition numbers
TOKEN_HOURLY = 8      # an hourly midpoint below $8 is a token rate
TOKEN_FIXED = 100     # a fixed budget below $100 is a token amount (stub milestone or test task)
SPENT_BUCKETS = ("0", "<1k", "1k-10k", "10k+")


def parse_budget(b):
    """'8-15/h', '$8.00–15.00/hr', '15/h' -> hourly dict; '$400', '1,000.00' -> fixed dict; '-' -> None."""
    s = str(b if b is not None else "").replace(",", "").replace("–", "-").replace("$", "").strip().lower()
    if s in ("", "-", "none"):
        return None
    m = re.match(r"^([\d.]+)(?:\s*-\s*([\d.]+))?\s*/\s*h", s)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2) or m.group(1))
        lo, hi = min(lo, hi), max(lo, hi)
        return {"kind": "hourly", "lo": lo, "hi": hi, "mid": (lo + hi) / 2}
    m = re.match(r"^([\d.]+)$", s)
    if m:
        return {"kind": "fixed", "value": float(m.group(1))}
    return None


def is_token(budget):
    b = parse_budget(budget) if not isinstance(budget, dict) else budget
    if not b:
        return False
    return b["mid"] < TOKEN_HOURLY if b["kind"] == "hourly" else b["value"] < TOKEN_FIXED


def credible(job):
    """Rule-based "credible client": verified payment, some history, and a budget that is not a token.

    job["client"] holds {"verified": bool, "spent": one of SPENT_BUCKETS, "reviews": int}. Returns
    None when the row has no client block, so callers can tell "unknown" from "not credible".
    """
    c = job.get("client")
    if not isinstance(c, dict):
        return None
    history = str(c.get("spent", "0")) != "0" or (c.get("reviews") or 0) >= 1
    return bool(c.get("verified")) and history and not is_token(job.get("budget"))


def age_days(job, snapshot):
    return (snapshot - utc(job["created"])).total_seconds() / 86400


def is_mature(job, snapshot):
    return MATURE_MIN_DAYS <= age_days(job, snapshot) <= MATURE_MAX_DAYS


# --- Statistics ------------------------------------------------------------------------------
def wilson(k, n, z=1.645):
    """90% Wilson interval for k/n, in percent."""
    if n == 0:
        return None
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (round(max(0.0, c - h) * 100), round(min(1.0, c + h) * 100))
