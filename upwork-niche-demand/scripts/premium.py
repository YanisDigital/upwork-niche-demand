"""Find sub-niches that pay above the Upwork market rate, from a pay-snapshot JSON.

Usage:
    python premium.py data/premium_YYYY-MM-DD.json [--insights data/premium_insights_YYYY-MM-DD.json]
                      [--lang en|ru|uk] [--out report]

Writes <out>/upwork_premium_niches_<date>.csv, .html and .md and prints the table.
Hourly rates and fixed budgets are both used. Standard library only. See references/premium-mode.md for the method and the input format.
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
MIN_FIXED = 4     # fewer fixed budgets than this -> no fixed verdict
MIN_PEER = 3      # fewer peer budgets than this -> compare with the category median (weak)
TOKEN_BUDGET = 50 # fixed budgets below $50 are milestone stubs, not prices
ORDER = {"premium": 0, "above": 1, "market": 2, "thin": 3}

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
        "col_fixed": "Median fixed", "col_basis": "Basis", "chart_fixed": "Median fixed budget vs its reference (1x = peer or category)",
        "ref_peer": "vs peer", "ref_cat": "vs category (weak)", "b_hourly": "hourly", "b_fixed": "fixed", "b_both": "both",
        "legend_fixed": ("Fixed budgets have no hours, so each niche is compared with a peer (the same deliverable done generically) "
                         "when at least {p} peer budgets exist, otherwise with the category median, which is weaker. Budgets under ${t} are dropped. "
                         "The verdict takes the stronger of the hourly and fixed signals; at least {f} fixed budgets are required."),
        "card_fixed": "Fixed-price baseline", "card_fixed_m": "category median ≈${med}",
        "card_fixed_v": "{share}% of fixed jobs reach ${bmin}",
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
        "col_fixed": "Медиана fixed", "col_basis": "Основа", "chart_fixed": "Медиана фиксированного бюджета к эталону (1× = аналог или категория)",
        "ref_peer": "к аналогу", "ref_cat": "к категории (слабо)", "b_hourly": "почасовая", "b_fixed": "fixed", "b_both": "обе",
        "legend_fixed": ("У фиксированных бюджетов нет часов, поэтому ниша сравнивается с аналогом (та же работа в обычном исполнении), "
                         "если есть хотя бы {p} его бюджетов, иначе с медианой категории — это слабее. Бюджеты до ${t} отбрасываются. "
                         "Вердикт берётся по более сильному из почасового и фиксированного сигналов; нужно хотя бы {f} фиксированных бюджетов."),
        "card_fixed": "База fixed-вакансий", "card_fixed_m": "медиана категории ≈${med}",
        "card_fixed_v": "{share}% fixed-вакансий от ${bmin}",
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
        "col_fixed": "Медіана fixed", "col_basis": "Основа", "chart_fixed": "Медіана фіксованого бюджету до еталона (1× = аналог або категорія)",
        "ref_peer": "до аналога", "ref_cat": "до категорії (слабко)", "b_hourly": "погодинна", "b_fixed": "fixed", "b_both": "обидві",
        "legend_fixed": ("У фіксованих бюджетів немає годин, тому ніша порівнюється з аналогом (та сама робота у звичайному виконанні), "
                         "якщо є щонайменше {p} його бюджетів, інакше з медіаною категорії — це слабше. Бюджети до ${t} відкидаються. "
                         "Вердикт беремо за сильнішим із погодинного й фіксованого сигналів; потрібно щонайменше {f} фіксованих бюджетів."),
        "card_fixed": "База fixed-вакансій", "card_fixed_m": "медіана категорії ≈${med}",
        "card_fixed_v": "{share}% fixed-вакансій від ${bmin}",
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


def parse_fixed(s):
    """'$1500', '1,000.00', 1500 -> float; hourly strings and token budgets -> None."""
    t = str(s).replace(",", "").replace("$", "").strip()
    if not re.match(r"^\d+(?:\.\d+)?$", t):
        return None
    v = float(t)
    return v if v >= TOKEN_BUDGET else None


def clean_fixed(items):
    vals = [v for v in (parse_fixed(x) for x in items or []) if v is not None]
    if vals:
        m = statistics.median(vals)
        vals = [v for v in vals if v <= 100 * m]  # absurd outliers
    return vals


def classify(med, ref, n, min_n):
    """Verdict from a median and its reference level; thin when the sample is too small."""
    if med is None or not ref or n < min_n:
        return "thin"
    if med >= PREMIUM_X * ref:
        return "premium"
    if med >= ABOVE_X * ref:
        return "above"
    return "market"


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
        v_h = classify(med, market, len(rates), MIN_RATES)
        fixed = clean_fixed(n.get("fixed"))
        peer = clean_fixed(n.get("peer_fixed"))
        fmed = statistics.median(fixed) if fixed else None
        if len(peer) >= MIN_PEER:
            fref, fref_kind = statistics.median(peer), "peer"
        elif base.get("fixed_median"):
            fref, fref_kind = float(base["fixed_median"]), "category"
        else:
            fref, fref_kind = None, None
        v_f = classify(fmed, fref, len(fixed), MIN_FIXED)
        # the stronger signal wins; thin never beats a real verdict
        verdict = min(v_h, v_f, key=lambda v: ORDER[v])
        if verdict == "thin":
            basis = None
        elif v_h == v_f:
            basis = "both"
        else:
            basis = "hourly" if ORDER[v_h] < ORDER[v_f] else "fixed"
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
            "fixed_median": round(fmed) if fmed is not None else None, "fixed_n": len(fixed),
            "x_fixed": round(fmed / fref, 1) if fmed is not None and fref and len(fixed) >= MIN_FIXED else None,
            "fixed_ref": fref_kind, "fixed_ref_name": n.get("peer", "") if fref_kind == "peer" else "",
            "basis": basis,
            "verdict": verdict,
        })
    rows.sort(key=lambda r: (ORDER.get(r["verdict"], 3), -max((r["median"] or 0) / market, r["x_fixed"] or 0)))
    return rows, market


CSV_KEYS = ["verdict", "name", "group", "title", "median", "x_market", "typical", "rates_n", "ceil50",
            "floor40", "low_share", "low_ci", "tiers_n", "fixed_median", "fixed_n", "x_fixed", "fixed_ref", "basis",
            "volume", "why", "note"]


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

    fx_rows = [r for r in rows if r["x_fixed"] is not None]
    fscale = max([3.5] + [r["x_fixed"] for r in fx_rows])
    fbars = []
    for r in fx_rows:
        cls = "fill" if r["x_fixed"] >= PREMIUM_X else ("fill mid" if r["x_fixed"] >= ABOVE_X else "fill low")
        fbars.append(f'<div class="row"><div>{esc(r["name"])}</div><div class="track"><div class="{cls}" '
                     f'style="width:{r["x_fixed"] / fscale * 100:.0f}%"></div><div class="mark" style="left:{1 / fscale * 100:.0f}%">'
                     f'</div></div><div class="num">{r["x_fixed"]}×</div></div>')
    fixed_html = (f'<h2>{L["chart_fixed"]}</h2><div class="chart">{"".join(fbars)}</div>'
                  f'<p class="meta">{L["legend_fixed"].format(p=MIN_PEER, t=TOKEN_BUDGET, f=MIN_FIXED)}</p>') if fbars else ""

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
            if r["fixed_median"] is not None:
                refl = L["ref_peer"] if r["fixed_ref"] == "peer" else L["ref_cat"]
                fx = (f'<span class="pill">${r["fixed_median"]}</span><div class="sub">n={r["fixed_n"]}'
                      + (f' · {r["x_fixed"]}× {refl}' if r["x_fixed"] is not None else "") + '</div>')
            else:
                fx = "—"
            bs = L["b_" + r["basis"]] if r["basis"] else "—"
            trs.append(
                f'<tr><td><div class="nm">{esc(r["name"])}</div><div class="sub">{sub}</div></td>'
                f'<td class="num"><span class="pill {pill}">{"—" if r["median"] is None else "$" + str(r["median"])}</span>'
                f'<div class="sub">n={r["rates_n"]}</div></td>'
                f'<td class="num">{typ}</td><td class="num">{"—" if r["x_market"] is None else str(r["x_market"]) + "×"}</td>'
                f'<td class="num">{pct(r["ceil50"])}</td><td class="num">{pct(r["floor40"])}</td>'
                f'<td class="num">{fx}</td><td>{bs}</td><td class="num">{pct(r["low_share"])}{ci}</td><td>{esc(r["volume"])}</td><td>{safe_html(r["why"])}</td></tr>')
        title = {"premium": L["premium"], "above": L["above"], "market": L["market"], "thin": L["thin"]}[verdict]
        return (f'<h2>{title}</h2><div class="tbl"><table><thead><tr><th>{L["col_niche"]}</th>'
                f'<th class="num">{L["col_median"]}</th><th class="num">{L["col_range"]}</th><th class="num">{L["col_x"]}</th>'
                f'<th class="num">{L["col_ceil"]}</th><th class="num">{L["col_floor"]}</th><th class="num">{L["col_fixed"]}</th><th>{L["col_basis"]}</th><th class="num">{L["col_low"]}</th>'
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
    if base.get("fixed_median"):
        meta = L["card_fixed_m"].format(med=round(base["fixed_median"]))
        if base.get("fixed_wk") and base.get("fixed_premium_wk") and base.get("budget_min"):
            fshare = round(base["fixed_premium_wk"] / base["fixed_wk"] * 100)
            v = L["card_fixed_v"].format(share=fshare, bmin=round(base["budget_min"]))
        else:
            v = f'${round(base["fixed_median"])}'
        cards.append({"k": L["card_fixed"], "v": v, "meta": meta})
    top = next((r for r in rows if r["verdict"] == "premium"), None)
    if top and top["median"] is not None:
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
table{{border-collapse:collapse;width:100%;min-width:1080px}}th,td{{padding:10px 12px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}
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
{fixed_html}
{table('premium')}{table('above')}{table('market')}{table('thin')}
{f'<div class="two">{side}</div>' if side else ''}
{section('method', L['method'])}
</div></body></html>"""
    Path(path).write_text(doc, encoding="utf-8")


def md_text(s):
    """Insights may carry simple HTML (b, i, code); turn it into Markdown and drop the rest."""
    t = str(s)
    for tag, mark in (("b", "**"), ("strong", "**"), ("i", "*"), ("em", "*"), ("code", "`")):
        t = re.sub(rf"</?{tag}(\s[^>]*)?>", mark, t, flags=re.I)
    t = re.sub(r"<br\s*/?>", " ", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(t).replace("|", "\\|").strip()


def render_md(rows, market, data, ins, lang, path):
    L = LABELS[lang]
    title = md_text(ins.get("title") or (L["title"] + (f': {data["niche"]}' if data.get("niche") else "")))
    out = [f"# {title}", "", f"{L['snapshot']} {data['snapshot_date'][:10]} · {md_text(data.get('source', ''))}", ""]
    for c in ins.get("cards", []):
        out.append(f"- **{md_text(c.get('k', ''))}:** {md_text(c.get('v', ''))} — {md_text(c.get('meta', ''))}")
    if ins.get("cards"):
        out.append("")

    def bullets(key, head):
        if ins.get(key):
            out.extend([f"## {head}", ""] + [f"- {md_text(x)}" for x in ins[key]] + [""])

    bullets("findings", L["findings"])
    for verdict in ("premium", "above", "market", "thin"):
        sel = [r for r in rows if r["verdict"] == verdict]
        if not sel:
            continue
        out.extend([f"## {L[verdict]}", "",
                    f"| {L['col_niche']} | {L['col_median']} | {L['col_range']} | {L['col_x']} | {L['col_ceil']} | "
                    f"{L['col_floor']} | {L['col_fixed']} | {L['col_basis']} | {L['col_low']} | {L['col_vol']} | {L['col_why']} |",
                    "|" + "---|" * 11])
        for r in sel:
            typ = f"${r['typical'][0]}–{r['typical'][1]}" if r["typical"] else "—"
            med = "—" if r["median"] is None else f"${r['median']} (n={r['rates_n']})"
            x = "—" if r["x_market"] is None else f"{r['x_market']}×"
            fx = "—" if r["fixed_median"] is None else (f"${r['fixed_median']} (n={r['fixed_n']})"
                 + (f", {r['x_fixed']}×" if r["x_fixed"] is not None else ""))
            bs = L["b_" + r["basis"]] if r["basis"] else "—"
            low = pct(r["low_share"]) + (f" ({r['low_ci'][0]}–{r['low_ci'][1]}%, n={r['tiers_n']})" if r["low_ci"] else "")
            name = md_text(r["name"]) + (f" ({md_text(r['group'])})" if r["group"] else "")
            out.append(f"| {name} | {med} | {typ} | {x} | {pct(r['ceil50'])} | {pct(r['floor40'])} | {fx} | {bs} | "
                       f"{low} | {md_text(r['volume'])} | {md_text(r['why'])} |")
        out.append("")
    out.append(f"*{L['legend'].format(x=PREMIUM_X, a=ABOVE_X, n=MIN_RATES)}*")
    out.append("")
    bullets("actions", L["actions"])
    bullets("caveats", L["caveats"])
    bullets("method", L["method"])
    Path(path).write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")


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
    render_md(rows, market, data, ins, a.lang, out / f"{stem}.md")

    print(f"market median ${market:.0f}/h; premium >= {PREMIUM_X}x, above >= {ABOVE_X}x, with >= {MIN_RATES} rates\n")
    print(f"{'verdict':>8} {'med':>5} {'x':>5} {'n':>3} {'>=50':>5} {'>=40':>5} {'<15':>5} {'fixed':>6} {'xf':>5} {'basis':>6}  name")
    for r in rows:
        print(f"{r['verdict']:>8} {('-' if r['median'] is None else r['median']):>5} "
              f"{('-' if r['x_market'] is None else r['x_market']):>5} {r['rates_n']:>3} {pct(r['ceil50']):>5} "
              f"{pct(r['floor40']):>5} {pct(r['low_share']):>5} {('-' if r['fixed_median'] is None else r['fixed_median']):>6} "
              f"{('-' if r['x_fixed'] is None else r['x_fixed']):>5} {(r['basis'] or '-'):>6}  {r['name']}")
    print(f"\nWrote {out / (stem + '.html')}, {out / (stem + '.md')} and {out / (stem + '.csv')}")


if __name__ == "__main__":
    main()
