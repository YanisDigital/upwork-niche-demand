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
    t = str(t).strip()
    if t in TIER_MID:
        return TIER_MID[t]
    return float(t)  # exact count from Freelancer Plus


def is_low(t):
    return tier_value(t) < LOW_LIMIT


def utc(iso):
    """ISO 8601 string (with or without Z / offset) -> aware UTC datetime."""
    dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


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
