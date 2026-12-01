"""Find sub-niches that pay above the Upwork market rate, from a pay-snapshot JSON.

Usage:
    python premium.py data/premium_YYYY-MM-DD.json [--insights data/premium_insights_YYYY-MM-DD.json]
                      [--lang en|ru|uk] [--out report]

Writes <out>/upwork_premium_niches_<date>.csv and .html and prints the table.
Standard library only. See references/premium-mode.md for the method and the input format.
"""
import argparse
import csv
import html
import json
import re
import statistics
from pathlib import Path

from analyze import csv_safe, is_low, safe_html, wilson  # same folder

PREMIUM_X = 3.0   # median at least 3x the market median -> premium
ABOVE_X = 2.0     # 2-3x -> above market (paid more, but not exceptional)
MIN_RATES = 3     # fewer posted rates than this -> "thin data", no verdict
HIGH_CEIL = 50    # "ceiling >= $50/h" share
HIGH_FLOOR = 40   # "floor >= $40/h" share

LABELS = {
    "en": {
        "title": "Upwork niches that pay above market", "snapshot": "Snapshot",
        "findings": "Key findings", "chart": "Median hourly rate by sub-niche, $/h",
        "premium": "Premium sub-niches (3x the market or more)", "above": "Above market (2-3x), not exceptional", "market": "Popular sub-niches that pay at market",
        "thin": "Not enough posted rates to judge", "actions": "What to do", "caveats": "Data limitations",
        "method": "Method", "col_niche": "Sub-niche", "col_median": "Median $/h", "col_range": "Typical range",
        "col_x": "vs market", "col_ceil": "Ceiling ≥$50", "col_floor": "Floor ≥$40", "col_low": "Share <15 prop.",
        "col_vol": "Volume", "col_why": "Why", "market_line": "market median",
        "legend": ("Median of the midpoints of client-posted hourly ranges. The vertical line is the market median. "
                   "Premium = median at least {x}x the market, above market = {a}x, with at least {n} posted rates. "
                   "Share <15 proposals is measured on fresh jobs and understates competition."),
        "card_base": "Market baseline", "card_base_v": "{share}% of hourly jobs reach ${rate}/h",
        "card_base_m": "≈{all} hourly jobs a week in the category; market median ≈${med}/h",
        "card_top": "Highest-paying sub-niche", "card_top_m": "median ≈${med}/h, {x}x the market",
    },
    "ru": {
        "title": "Ниши Upwork, где платят выше рынка", "snapshot": "Снимок",
        "findings": "Главные выводы", "chart": "Медиана почасовой ставки по нишам, $/ч",
        "premium": "Премиальные ниши (от 3× рынка)", "above": "Выше рынка (2–3×), но не премия", "market": "Модные ниши, где платят по рынку",
        "thin": "Мало данных о ставках для вывода", "actions": "Что делать", "caveats": "Ограничения данных",
        "method": "Методика", "col_niche": "Ниша", "col_median": "Медиана $/ч", "col_range": "Типичный диапазон",
        "col_x": "к рынку", "col_ceil": "Потолок ≥$50", "col_floor": "Нижняя граница ≥$40", "col_low": "Доля <15 откл.",
        "col_vol": "Объём", "col_why": "Почему", "market_line": "медиана рынка",
        "legend": ("Медиана середин почасовых диапазонов, указанных клиентами. Вертикальная черта — медиана рынка. "
                   "Премиальная ниша — медиана от {x}× рынка, «выше рынка» — от {a}×, при хотя бы {n} указанных ставках. "
                   "Доля <15 откликов измерена на свежих вакансиях и занижает конкуренцию."),
        "card_base": "База рынка", "card_base_v": "{share}% почасовых вакансий от ${rate}/ч",
        "card_base_m": "≈{all} почасовых вакансий в неделю в категории; медиана рынка ≈${med}/ч",
        "card_top": "Самая дорогая ниша", "card_top_m": "медиана ≈${med}/ч, в {x}× выше рынка",
    },
    "uk": {
        "title": "Ніші Upwork, де платять вище ринку", "snapshot": "Знімок",
        "findings": "Головні висновки", "chart": "Медіана погодинної ставки за нішами, $/год",
        "premium": "Преміальні ніші (від 3× ринку)", "above": "Вище ринку (2–3×), але не премія", "market": "Модні ніші, де платять за ринком",
        "thin": "Замало даних про ставки для висновку", "actions": "Що робити", "caveats": "Обмеження даних",
        "method": "Методика", "col_niche": "Ніша", "col_median": "Медіана $/год", "col_range": "Типовий діапазон",
        "col_x": "до ринку", "col_ceil": "Стеля ≥$50", "col_floor": "Нижня межа ≥$40", "col_low": "Частка <15 відг.",
        "col_vol": "Обсяг", "col_why": "Чому", "market_line": "медіана ринку",
        "legend": ("Медіана середин погодинних діапазонів, указаних клієнтами. Вертикальна риска — медіана ринку. "
                   "Преміальна ніша — медіана від {x}× ринку, «вище ринку» — від {a}×, щонайменше за {n} указаних ставок. "
                   "Частку <15 відгуків виміряно на свіжих вакансіях, вона занижує конкуренцію."),
        "card_base": "База ринку", "card_base_v": "{share}% погодинних вакансій від ${rate}/год",
        "card_base_m": "≈{all} погодинних вакансій на тиждень у категорії; медіана ринку ≈${med}/год",
        "card_top": "Найдорожча ніша", "card_top_m": "медіана ≈${med}/год, у {x}× вища за ринок",
    },
}


def parse_rate(s):
    """'40-75/h', '$40.00–75.00/hr', '30/h' -> (lo, hi); anything else -> None."""
    s = str(s).replace(",", "").replace("$", "").replace("–", "-").strip()
    m = re.match(r"^([\d.]+)(?:\s*-\s*([\d.]+))?\s*/\s*h", s)
    if not m:
        return None
    lo = float(m.group(1))
    hi = float(m.group(2) or lo)
    return (lo, hi) if hi >= lo else (hi, lo)


def analyze(data):
    base = data.get("baseline", {})
    market = float(base.get("median_rate") or 20)
    rows = []
    for n in data["niches"]:
        rates = [r for r in (parse_rate(x) for x in n.get("rates", [])) if r]
        mids = [(lo + hi) / 2 for lo, hi in rates]
        med = statistics.median(mids) if mids else None
        tiers = n.get("tiers", [])
        k = sum(is_low(t) for t in tiers)
        if len(rates) < MIN_RATES:
            verdict = "thin"
        elif med >= PREMIUM_X * market:
            verdict = "premium"
        elif med >= ABOVE_X * market:
            verdict = "above"
        else:
            verdict = "market"
        verdict = n.get("verdict") or verdict  # an explicit override wins (explain it in "why")
        if len(mids) >= 4:
            q = statistics.quantiles(mids, n=4)
            typical = (round(q[0]), round(q[2]))
        elif rates:
            typical = (round(min(lo for lo, _ in rates)), round(max(hi for _, hi in rates)))
        else:
            typical = None
        rows.append({
            "name": n["name"], "group": n.get("group", ""), "title": n.get("title", ""),
            "rates_n": len(rates), "median": round(med) if med is not None else None,
            "x_market": round(med / market, 1) if med is not None else None,
            "typical": typical,
            "ceil50": round(sum(hi >= HIGH_CEIL for _, hi in rates) / len(rates), 2) if rates else None,
            "floor40": round(sum(lo >= HIGH_FLOOR for lo, _ in rates) / len(rates), 2) if rates else None,
            "low_share": round(k / len(tiers), 2) if tiers else None,
            "low_ci": wilson(k, len(tiers)) if tiers else None, "tiers_n": len(tiers),
            "volume": n.get("volume", ""), "why": n.get("why", ""), "note": n.get("note", ""),
            "verdict": verdict,
        })
    order = {"premium": 0, "above": 1, "market": 2, "thin": 3}
    rows.sort(key=lambda r: (order.get(r["verdict"], 3), -(r["median"] or 0)))
    return rows, market


CSV_KEYS = ["verdict", "name", "group", "title", "median", "x_market", "typical", "rates_n", "ceil50",
            "floor40", "low_share", "low_ci", "tiers_n", "volume", "why", "note"]


def write_csv(rows, path):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(CSV_KEYS)
        for r in rows:
            vals = []
            for k in CSV_KEYS:
                v = r.get(k)
                if k in ("typical", "low_ci") and v:
                    v = f"{v[0]}-{v[1]}"
                vals.append("" if v is None else v)
            w.writerow([csv_safe(v) for v in vals])


def pct(v):
    return "—" if v is None else f"{round(v * 100)}%"


def esc(s):
    return html.escape(str(s))


def render_html(rows, market, data, ins, lang, path):
    L = LABELS[lang]
    base = data.get("baseline", {})
    scale = max([100] + [r["median"] or 0 for r in rows])
    mark = market / scale * 100

    bars = []
    for r in rows:
        if r["median"] is None:
            continue
        cls = {"premium": "fill", "above": "fill mid"}.get(r["verdict"], "fill low")
        bars.append(f'<div class="row"><div>{esc(r["name"])}</div><div class="track"><div class="{cls}" '
                    f'style="width:{r["median"] / scale * 100:.0f}%"></div><div class="mark" style="left:{mark:.0f}%">'
                    f'</div></div><div class="num">${r["median"]}</div></div>')

    def table(verdict):
        sel = [r for r in rows if r["verdict"] == verdict]
        if not sel:
            return ""
        trs = []
        for r in sel:
            pill = {"premium": "good", "above": "mid"}.get(verdict, "")
            typ = f'${r["typical"][0]}–{r["typical"][1]}' if r["typical"] else "—"
            ci = f'<div class="sub">{r["low_ci"][0]}–{r["low_ci"][1]}% · n={r["tiers_n"]}</div>' if r["low_ci"] else ""
            sub = esc(r["group"]) + (f' · title: «{esc(r["title"])}»' if r["title"] else "")
            if r["note"]:
                sub += " · " + esc(r["note"])
            trs.append(
                f'<tr><td><div class="nm">{esc(r["name"])}</div><div class="sub">{sub}</div></td>'
                f'<td class="num"><span class="pill {pill}">{"—" if r["median"] is None else "$" + str(r["median"])}</span>'
                f'<div class="sub">n={r["rates_n"]}</div></td>'
                f'<td class="num">{typ}</td><td class="num">{"—" if r["x_market"] is None else str(r["x_market"]) + "×"}</td>'
                f'<td class="num">{pct(r["ceil50"])}</td><td class="num">{pct(r["floor40"])}</td>'
                f'<td class="num">{pct(r["low_share"])}{ci}</td><td>{esc(r["volume"])}</td><td>{safe_html(r["why"])}</td></tr>')
        title = {"premium": L["premium"], "above": L["above"], "market": L["market"], "thin": L["thin"]}[verdict]
        return (f'<h2>{title}</h2><div class="tbl"><table><thead><tr><th>{L["col_niche"]}</th>'
                f'<th class="num">{L["col_median"]}</th><th class="num">{L["col_range"]}</th><th class="num">{L["col_x"]}</th>'
                f'<th class="num">{L["col_ceil"]}</th><th class="num">{L["col_floor"]}</th><th class="num">{L["col_low"]}</th>'
                f'<th>{L["col_vol"]}</th><th>{L["col_why"]}</th></tr></thead><tbody>{"".join(trs)}</tbody></table></div>')

    def lst(key):
        return "".join(f"<li>{safe_html(x)}</li>" for x in ins.get(key) or [])

    def section(key, title):
        return f"<h2>{title}</h2><ul>{lst(key)}</ul>" if ins.get(key) else ""

    cards = []
    if base.get("all_wk") and base.get("premium_wk"):
        share = round(base["premium_wk"] / base["all_wk"] * 100)
        cards.append({"k": L["card_base"], "v": L["card_base_v"].format(share=share, rate=base.get("rate_min", 50)),
                      "meta": L["card_base_m"].format(all=round(base["all_wk"]), med=round(market))})
    top = next((r for r in rows if r["verdict"] == "premium"), None)
    if top:
        cards.append({"k": L["card_top"], "v": top["name"], "meta": L["card_top_m"].format(med=top["median"], x=top["x_market"])})
    cards += ins.get("cards", [])
    cards_html = "".join(f'<div class="card"><div class="k">{safe_html(c.get("k", ""))}</div><div class="v">'
                         f'{safe_html(c.get("v", ""))}</div><div class="meta">{safe_html(c.get("meta", ""))}</div></div>'
                         for c in cards)
    side = "".join(x for x in (section("actions", L["actions"]), section("caveats", L["caveats"])) if x)
    title = safe_html(ins.get("title") or (L["title"] + (f': {data["niche"]}' if data.get("niche") else "")))

    doc = f"""<!doctype html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(L['title'])}</title>
<style>
:root{{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1b;--mute:#6b6b66;--line:#e4e3de;--acc:#2f6f4f;--accs:#d9ebe1;--mid:#f3e6c4;--base:#a9a8a1}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151614;--card:#1e201d;--ink:#ecebe6;--mute:#9b9a94;--line:#33352f;--acc:#7cc29b;--accs:#23402f;--mid:#4a3f22;--base:#6b6a64}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}}
.wrap{{max-width:1180px;margin:0 auto;padding:28px 16px 60px}}h1{{font-size:28px;margin:0 0 4px;overflow-wrap:anywhere}}h2{{font-size:19px;margin:34px 0 10px}}
.meta{{color:var(--mute);font-size:13px}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin-top:20px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}}
.card .k{{font-size:12px;color:var(--mute);text-transform:uppercase;letter-spacing:.04em}}.card .v{{font-size:20px;font-weight:650;margin:4px 0}}
.tbl{{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:12px}}
table{{border-collapse:collapse;width:100%;min-width:960px}}th,td{{padding:10px 12px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}
th{{font-size:12px;color:var(--mute);font-weight:600}}td.num,th.num{{text-align:right;white-space:nowrap}}
.nm{{font-weight:600}}.sub{{font-size:12px;color:var(--mute)}}.pill{{padding:2px 8px;border-radius:10px}}.good{{background:var(--accs)}}.mid{{background:var(--mid)}}
ul{{padding-left:20px}}li{{margin:6px 0}}code{{background:var(--line);padding:1px 5px;border-radius:4px;font-size:13px}}
.two{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}@media(max-width:760px){{.two{{grid-template-columns:1fr}}}}
.chart{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}}
.row{{display:grid;grid-template-columns:minmax(140px,260px) 1fr 64px;gap:10px;align-items:center;margin:7px 0;font-size:13px}}
.track{{position:relative;height:14px;background:var(--line);border-radius:7px}}.fill{{position:absolute;left:0;top:0;bottom:0;border-radius:7px;background:var(--acc)}}
.fill.low{{background:var(--base)}}.fill.mid{{background:#c9a94a}}.mark{{position:absolute;top:-4px;bottom:-4px;width:2px;background:var(--ink);opacity:.55}}
</style></head><body><div class="wrap">
<h1>{title}</h1>
<div class="meta">{L['snapshot']} {esc(data['snapshot_date'][:10])} · {esc(data.get('source', ''))}</div>
{f'<div class="cards">{cards_html}</div>' if cards_html else ''}
{section('findings', L['findings'])}
<h2>{L['chart']}</h2><div class="chart">{''.join(bars)}</div>
<p class="meta">{L['legend'].format(x=PREMIUM_X, a=ABOVE_X, n=MIN_RATES)}</p>
{table('premium')}{table('above')}{table('market')}{table('thin')}
{f'<div class="two">{side}</div>' if side else ''}
{section('method', L['method'])}
</div></body></html>"""
    Path(path).write_text(doc, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("snapshot")
    ap.add_argument("--insights")
    ap.add_argument("--lang", default="en", choices=sorted(LABELS))
    ap.add_argument("--out", default="report")
    a = ap.parse_args()

    data = json.loads(Path(a.snapshot).read_text(encoding="utf-8"))
    rows, market = analyze(data)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = "upwork_premium_niches_" + data["snapshot_date"][:10]
    write_csv(rows, out / f"{stem}.csv")
    ins = json.loads(Path(a.insights).read_text(encoding="utf-8")) if a.insights else {}
    render_html(rows, market, data, ins, a.lang, out / f"{stem}.html")

    print(f"market median ${market:.0f}/h; premium >= {PREMIUM_X}x, above >= {ABOVE_X}x, with >= {MIN_RATES} rates\n")
    print(f"{'verdict':>8} {'med':>5} {'x':>5} {'n':>3} {'>=50':>5} {'>=40':>5} {'<15':>5}  name")
    for r in rows:
        print(f"{r['verdict']:>8} {('-' if r['median'] is None else r['median']):>5} "
              f"{('-' if r['x_market'] is None else r['x_market']):>5} {r['rates_n']:>3} {pct(r['ceil50']):>5} "
              f"{pct(r['floor40']):>5} {pct(r['low_share']):>5}  {r['name']}")
    print(f"\nWrote {out / (stem + '.html')} and {out / (stem + '.csv')}")


if __name__ == "__main__":
    main()
