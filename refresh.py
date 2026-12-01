"""
Brazil Macro Monitor -- data refresh + dashboard build.

Question the dashboard answers:
  Has the Banco Central do Brasil's tightening cycle brought inflation back toward
  the 3% target, and at what cost to growth, jobs and the real?

Run:  python scripts/refresh.py
Outputs:
  data/<series>.csv           raw series as published (one file per source series)
  data/metadata.json          latest observation per series, last successful refresh
  data/checks.json            automated cross-source checks from this run
  logs/refresh_log.csv        one line per series per run (append-only)
  logs/last_run.txt           human-readable log of the latest run
  docs/index.html             the dashboard (served by GitHub Pages)

Sources (all primary / official, no API keys needed):
  BCB SGS   https://api.bcb.gov.br/dados/serie/bcdata.sgs.{code}/dados
  BCB PTAX  https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/
  IBGE SIDRA https://apisidra.ibge.gov.br/values/...
"""

from __future__ import annotations

import html
import json
import re
import sys
import time
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import requests

ROOT = Path(__file__).resolve().parents[1]
DATA, DOCS, LOGS = ROOT / "data", ROOT / "docs", ROOT / "logs"
for d in (DATA, DOCS, LOGS):
    d.mkdir(exist_ok=True)

BRT = ZoneInfo("America/Sao_Paulo")
SAMPLE_START = date(2015, 1, 1)  # covers 2015-16 recession, COVID, 2021-22 and 2024-25 hiking cycles
TODAY = datetime.now(BRT).date()
HEADERS = {"User-Agent": "brazil-macro-dashboard (course project; github actions)", "Accept": "application/json"}

LOG_LINES: list[str] = []


def log(msg: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    line = f"[{stamp}] {msg}"
    print(line, flush=True)
    LOG_LINES.append(line)


# --------------------------------------------------------------------------------------
# HTTP helpers
# --------------------------------------------------------------------------------------
def get_json(url: str, params: dict | None = None, tries: int = 4) -> object:
    last_err = None
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=60)
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"GET failed after {tries} tries: {url} params={params} -> {last_err}")


def fetch_sgs(code: int, start: date = SAMPLE_START, end: date = TODAY) -> pd.DataFrame:
    """BCB SGS series. Daily series are limited to 10-year windows, so fetch in 5-year chunks."""
    frames = []
    chunk_start = start
    while chunk_start <= end:
        chunk_end = min(date(chunk_start.year + 5, chunk_start.month, chunk_start.day) - timedelta(days=1), end)
        js = get_json(
            f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{code}/dados",
            {"formato": "json", "dataInicial": chunk_start.strftime("%d/%m/%Y"), "dataFinal": chunk_end.strftime("%d/%m/%Y")},
        )
        if isinstance(js, list) and js:
            frames.append(pd.DataFrame(js))
        chunk_start = chunk_end + timedelta(days=1)
    if not frames:
        raise RuntimeError(f"SGS {code}: no data returned")
    df = pd.concat(frames, ignore_index=True)
    df["date"] = pd.to_datetime(df["data"], format="%d/%m/%Y")
    df["value"] = pd.to_numeric(df["valor"], errors="coerce")
    df = df.dropna(subset=["value"]).drop_duplicates("date").sort_values("date")
    # SGS 432 (Selic target) is filled forward to future dates until the next Copom meeting.
    df = df[df["date"].dt.date <= TODAY]
    return df[["date", "value"]].reset_index(drop=True)


def fetch_sidra(path: str) -> pd.DataFrame:
    """IBGE SIDRA API. Returns columns: period_code, variable_code, value."""
    js = get_json(f"https://apisidra.ibge.gov.br/values{path}")
    if not isinstance(js, list) or len(js) < 2:
        raise RuntimeError(f"SIDRA {path}: empty response")
    header, rows = js[0], js[1:]
    var_key = next(k for k, v in header.items() if k.endswith("C") and str(v).startswith("Variável"))
    per_key = next(k for k, v in header.items() if k.endswith("C") and re.match(r"^(Mês|Trimestre)", str(v)))
    df = pd.DataFrame(rows)
    out = pd.DataFrame({
        "period_code": df[per_key].astype(str),
        "variable_code": df[var_key].astype(str),
        "value": pd.to_numeric(df["V"], errors="coerce"),
    })
    return out.dropna(subset=["value"])


def monthly_from_code(code: str) -> pd.Timestamp:
    return pd.Timestamp(int(code[:4]), int(code[4:6]), 1)


def quarter_from_code(code: str) -> pd.Timestamp:  # '202602' = 2026 Q2 -> first day of quarter
    return pd.Timestamp(int(code[:4]), 3 * (int(code[4:6]) - 1) + 1, 1)


# --------------------------------------------------------------------------------------
# Series definitions
# --------------------------------------------------------------------------------------
def get_ipca() -> pd.DataFrame:
    s = fetch_sidra(f"/t/1737/n1/all/v/63,2265/p/201401-{TODAY:%Y%m}")
    s["date"] = s["period_code"].map(monthly_from_code)
    wide = s.pivot_table(index="date", columns="variable_code", values="value").rename(
        columns={"63": "mom", "2265": "yoy12m"})
    return wide.reset_index()[["date", "mom", "yoy12m"]]


def get_unemployment() -> pd.DataFrame:
    s = fetch_sidra(f"/t/6381/n1/all/v/4099/p/201401-{TODAY:%Y%m}")
    s["date"] = s["period_code"].map(monthly_from_code)
    return s[["date", "value"]].sort_values("date").reset_index(drop=True)


def get_gdp() -> pd.DataFrame:
    s = fetch_sidra("/t/5932/n1/all/v/6561,6564/p/all/c11255/90707")
    s["date"] = s["period_code"].map(quarter_from_code)
    wide = s.pivot_table(index="date", columns="variable_code", values="value").rename(
        columns={"6561": "yoy", "6564": "qoq_sa"})
    return wide.reset_index()[["date", "yoy", "qoq_sa"]]


SERIES = {
    # key: (fetch function, source label, source url)
    "ipca": (get_ipca, "IBGE – IPCA, SIDRA table 1737 (vars 63, 2265)",
             "https://sidra.ibge.gov.br/tabela/1737"),
    "selic": (lambda: fetch_sgs(432), "Banco Central do Brasil – SGS 432 (Copom Selic target)",
              "https://www3.bcb.gov.br/sgspub/consultarvalores/telaCvsSelecionarSeries.paint?codigoSerie=432"),
    "ptax": (lambda: fetch_sgs(1), "Banco Central do Brasil – SGS 1 (PTAX USD, sell)",
             "https://www.bcb.gov.br/estabilidadefinanceira/historicocotacoes"),
    "ibcbr": (lambda: fetch_sgs(24364, start=date(2018, 1, 1)), "Banco Central do Brasil – SGS 24364 (IBC-Br, seasonally adjusted)",
              "https://www3.bcb.gov.br/sgspub/consultarvalores/telaCvsSelecionarSeries.paint?codigoSerie=24364"),
    "gdp": (get_gdp, "IBGE – Quarterly National Accounts, SIDRA table 5932 (vars 6561, 6564)",
            "https://sidra.ibge.gov.br/tabela/5932"),
    "unemployment": (get_unemployment, "IBGE – PNAD Contínua, SIDRA table 6381 (var 4099)",
                     "https://sidra.ibge.gov.br/tabela/6381"),
    "reserves": (lambda: fetch_sgs(13621), "Banco Central do Brasil – SGS 13621 (international reserves, total, daily)",
                 "https://www.bcb.gov.br/estatisticas/reservasinternacionais"),
}


# --------------------------------------------------------------------------------------
# Refresh
# --------------------------------------------------------------------------------------
def refresh_all() -> dict[str, dict]:
    status = {}
    for key, (fn, _, _) in SERIES.items():
        path = DATA / f"{key}.csv"
        try:
            df = fn()
            if df.empty:
                raise RuntimeError("empty dataframe")
            df.to_csv(path, index=False, date_format="%Y-%m-%d")
            last = df["date"].max()
            status[key] = {"ok": True, "rows": len(df), "latest_obs": last.strftime("%Y-%m-%d"), "error": ""}
            log(f"OK    {key:13s} rows={len(df):5d} latest_obs={last:%Y-%m-%d}")
        except Exception as e:  # noqa: BLE001
            status[key] = {"ok": False, "rows": 0, "latest_obs": "", "error": str(e)[:300]}
            log(f"FAIL  {key:13s} {e}")
            log(traceback.format_exc(limit=2).strip().replace("\n", " | "))
            if path.exists():
                log(f"      {key}: keeping previously saved data ({path.name})")
    return status


def load(key: str) -> pd.DataFrame | None:
    p = DATA / f"{key}.csv"
    if not p.exists():
        return None
    return pd.read_csv(p, parse_dates=["date"])


# --------------------------------------------------------------------------------------
# Automated cross-source checks (run every refresh; warnings do not block the refresh)
# --------------------------------------------------------------------------------------
def cross_checks() -> list[dict]:
    checks = []

    def add(name, dashboard_value, reference_value, reference_source, tol, obs):
        ok = (dashboard_value is not None and reference_value is not None
              and abs(float(dashboard_value) - float(reference_value)) <= tol)
        checks.append({"check": name, "observation": obs, "dashboard_value": dashboard_value,
                       "reference_value": reference_value, "reference_source": reference_source,
                       "tolerance": tol, "result": "PASS" if ok else "WARN"})
        log(f"CHECK {'PASS' if ok else 'WARN'}  {name} [{obs}] dashboard={dashboard_value} reference={reference_value}")

    def guard(name, f):
        try:
            f()
        except Exception as e:  # noqa: BLE001
            checks.append({"check": name, "observation": "", "dashboard_value": None, "reference_value": None,
                           "reference_source": "", "tolerance": None, "result": f"ERROR: {str(e)[:150]}"})
            log(f"CHECK ERROR {name}: {e}")

    ipca, unemp, ptax, selic = load("ipca"), load("unemployment"), load("ptax"), load("selic")

    def c1():  # IPCA 12m: IBGE vs BCB's copy (SGS 13522)
        last = ipca.dropna(subset=["yoy12m"]).iloc[-1]
        bcb = fetch_sgs(13522, start=(last["date"] - pd.DateOffset(months=2)).date())
        ref = bcb.loc[bcb["date"] == last["date"], "value"]
        add("IPCA 12m (IBGE) vs BCB SGS 13522", float(last["yoy12m"]), float(ref.iloc[0]) if len(ref) else None,
            "BCB SGS 13522", 0.005, f"{last['date']:%Y-%m}")

    def c2():  # IPCA 12m recomputed by compounding IBGE monthly rates
        x = ipca.dropna(subset=["mom"]).tail(12)
        comp = round(((1 + x["mom"] / 100).prod() - 1) * 100, 2)
        add("IPCA 12m recomputed from 12 monthly rates", comp, float(ipca.iloc[-1]["yoy12m"]),
            "IBGE SIDRA 1737 v2265", 0.02, f"{ipca.iloc[-1]['date']:%Y-%m}")

    def c3():  # Unemployment: IBGE vs BCB's copy (SGS 24369), latest common month
        bcb = fetch_sgs(24369, start=date(TODAY.year - 1, 1, 1))
        m = unemp.merge(bcb, on="date", suffixes=("_ibge", "_bcb")).iloc[-1]
        add("Unemployment (IBGE) vs BCB SGS 24369", float(m["value_ibge"]), float(m["value_bcb"]),
            "BCB SGS 24369", 0.0001, f"{m['date']:%Y-%m}")

    def c4():  # PTAX: SGS 1 vs BCB PTAX OData service
        last = ptax.iloc[-1]
        d = last["date"]
        js = get_json("https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
                      "CotacaoDolarDia(dataCotacao=@dataCotacao)",
                      {"@dataCotacao": f"'{d:%m-%d-%Y}'", "$format": "json"})
        ref = js["value"][0]["cotacaoVenda"] if js.get("value") else None
        add("PTAX sell (SGS 1) vs BCB PTAX service", float(last["value"]), ref, "BCB Olinda PTAX API", 0.00005,
            f"{d:%Y-%m-%d}")

    def c5():  # Selic: SGS 432 vs latest Copom statement title
        js = get_json("https://www.bcb.gov.br/api/servico/sitebcb/copom/comunicados", {"quantidade": 1})
        items = js.get("conteudo", js) if isinstance(js, dict) else js
        title = items[0].get("titulo", "")
        m = re.search(r"(\d+,\d+)\s*%", title)
        ref = float(m.group(1).replace(",", ".")) if m else None
        add("Selic target (SGS 432) vs latest Copom statement", float(selic.iloc[-1]["value"]), ref,
            f"Copom statement: {title}", 0.0001, f"{selic.iloc[-1]['date']:%Y-%m-%d}")

    for name, f in [("IPCA vs SGS 13522", c1), ("IPCA recompute", c2), ("Unemployment vs SGS 24369", c3),
                    ("PTAX vs Olinda", c4), ("Selic vs Copom", c5)]:
        guard(name, f)
    return checks


# --------------------------------------------------------------------------------------
# Dashboard
# --------------------------------------------------------------------------------------
# CMN inflation targets by calendar year: (centre, tolerance in pp). Source: BCB "Histórico das metas para a inflação".
INFLATION_TARGETS = {2015: (4.5, 2.0), 2016: (4.5, 2.0), 2017: (4.5, 1.5), 2018: (4.5, 1.5), 2019: (4.25, 1.5),
                     2020: (4.0, 1.5), 2021: (3.75, 1.5), 2022: (3.5, 1.5), 2023: (3.25, 1.5), 2024: (3.0, 1.5),
                     2025: (3.0, 1.5)}  # 2025 onward: continuous 3.0% target

COLORS = {"main": "#1f5fa8", "second": "#c0392b", "band": "rgba(31,95,168,0.10)", "grid": "#e6e6e6", "muted": "#888"}


def base_layout(fig: go.Figure, ytitle: str) -> go.Figure:
    fig.update_layout(
        height=340, margin=dict(l=55, r=20, t=10, b=40), template="plotly_white",
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0), hovermode="x unified",
        font=dict(family="Inter, -apple-system, Segoe UI, Arial, sans-serif", size=12),
    )
    fig.update_yaxes(title_text=ytitle, gridcolor=COLORS["grid"], zeroline=False)
    fig.update_xaxes(gridcolor=COLORS["grid"], rangeslider_visible=False)
    return fig


def fmt_date(ts: pd.Timestamp, freq: str) -> str:
    if freq == "Daily":
        return ts.strftime("%d %b %Y")
    if freq == "Quarterly":
        return f"{ts.year} Q{(ts.month - 1) // 3 + 1}"
    return ts.strftime("%b %Y")


def build_panels() -> list[dict]:
    panels = []
    ipca, selic, ptax = load("ipca"), load("selic"), load("ptax")
    ibc, gdp, unemp, res = load("ibcbr"), load("gdp"), load("unemployment"), load("reserves")
    start = pd.Timestamp(SAMPLE_START)

    # 1. Inflation vs target ------------------------------------------------------------
    if ipca is not None:
        d = ipca[ipca["date"] >= start].dropna(subset=["yoy12m"]).copy()
        tgt = d["date"].dt.year.map(lambda y: INFLATION_TARGETS.get(y, INFLATION_TARGETS[max(INFLATION_TARGETS)]))
        d["target"], d["tol"] = tgt.map(lambda t: t[0]), tgt.map(lambda t: t[1])
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=d["date"], y=d["target"] + d["tol"], line=dict(width=0, shape="hv"),
                                 showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=d["date"], y=d["target"] - d["tol"], fill="tonexty", fillcolor=COLORS["band"],
                                 line=dict(width=0, shape="hv"), name="Tolerance band", hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=d["date"], y=d["target"], line=dict(color=COLORS["muted"], dash="dash", width=1, shape="hv"),
                                 name="CMN inflation target"))
        fig.add_trace(go.Scatter(x=d["date"], y=d["yoy12m"], line=dict(color=COLORS["main"], width=2),
                                 name="IPCA, 12-month %"))
        last = d.iloc[-1]
        panels.append(dict(
            key="ipca", title="1. Consumer price inflation (IPCA) vs. target", fig=base_layout(fig, "% (12-month)"),
            latest=f"{last['yoy12m']:.2f}% (12m); {ipca.dropna(subset=['mom']).iloc[-1]['mom']:.2f}% m/m",
            latest_date=fmt_date(last["date"], "Monthly"),
            units="Percent change over previous 12 months", freq="Monthly",
            transform="None – 12-month rate as published by IBGE. Target and band are the National Monetary Council (CMN) "
                      "targets for each calendar year (4.5% ±2.0 pp in 2015–16, ±1.5 pp from 2017; 3.0% ±1.5 pp since 2024, "
                      "a continuous target since 2025).",
        ))

    # 2. Policy rate and real rate ------------------------------------------------------
    if selic is not None and ipca is not None:
        s = selic[selic["date"] >= start].copy()
        sm = s.set_index("date")["value"].resample("MS").last()  # value in force at month-end, labelled by month
        real = pd.merge(sm.rename("selic").reset_index(), ipca[["date", "yoy12m"]], on="date", how="inner")
        real["real"] = ((1 + real["selic"] / 100) / (1 + real["yoy12m"] / 100) - 1) * 100
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=s["date"], y=s["value"], line=dict(color=COLORS["main"], width=2, shape="hv"),
                                 name="Selic target, % p.a."))
        fig.add_trace(go.Scatter(x=real["date"], y=real["real"], line=dict(color=COLORS["second"], width=1.6),
                                 name="Ex-post real Selic, %"))
        last = s.iloc[-1]
        lr = real.iloc[-1]
        panels.append(dict(
            key="selic", title="2. Policy rate: Selic target and ex-post real rate", fig=base_layout(fig, "% per year"),
            latest=f"Selic {last['value']:.2f}% p.a.; real {lr['real']:.2f}% ({lr['date']:%b %Y})",
            latest_date=fmt_date(last["date"], "Daily"),
            units="Percent per year", freq="Daily (changes only at Copom meetings, ~every 6–7 weeks)",
            transform="Real rate (calculated) = (1 + Selic at month-end) / (1 + IPCA 12-month inflation) − 1. "
                      "It is ex-post: it deflates by past inflation, not expected inflation.",
        ))

    # 3. Exchange rate --------------------------------------------------------------------
    if ptax is not None:
        d = ptax[ptax["date"] >= start]
        fig = go.Figure(go.Scatter(x=d["date"], y=d["value"], line=dict(color=COLORS["main"], width=1.4), name="BRL per USD"))
        last = d.iloc[-1]
        panels.append(dict(
            key="ptax", title="3. Exchange rate: Brazilian real per US dollar (PTAX)", fig=base_layout(fig, "BRL per 1 USD"),
            latest=f"R$ {last['value']:.4f} per US$", latest_date=fmt_date(last["date"], "Daily"),
            units="Brazilian reais per 1 US dollar", freq="Daily (business days)",
            transform="None. Quotation convention: BRL per USD (direct quote from Brazil's view) — a RISE means the real "
                      "DEPRECIATED. PTAX is the BCB's official reference rate (average of four intraday windows), sell side.",
        ))

    # 4. Economic activity --------------------------------------------------------------
    if ibc is not None:
        d = ibc.copy()
        base = d.loc[d["date"].dt.year == 2019, "value"].mean()
        d["rebased"] = d["value"] / base * 100
        fig = go.Figure(go.Scatter(x=d["date"], y=d["rebased"], line=dict(color=COLORS["main"], width=2), name="IBC-Br (2019 = 100)"))
        fig.add_hline(y=100, line=dict(color=COLORS["muted"], dash="dot", width=1))
        last = d.iloc[-1]
        prev = d.iloc[-2]
        panels.append(dict(
            key="ibcbr", title="4. Monthly economic activity (IBC-Br, GDP proxy)", fig=base_layout(fig, "Index, 2019 average = 100"),
            latest=f"{last['rebased']:.1f} ({(last['value'] / prev['value'] - 1) * 100:+.2f}% m/m)",
            latest_date=fmt_date(last["date"], "Monthly"),
            units="Index, seasonally adjusted (rebased, 2019 average = 100)", freq="Monthly",
            transform="Rebased: published index (2022 = 100) divided by its 2019 average × 100, so the line reads as "
                      "% of pre-pandemic activity. m/m change uses the unrebased index. Chart starts 2018.",
        ))

    # 5. GDP --------------------------------------------------------------------------
    if gdp is not None:
        d = gdp[gdp["date"] >= start]
        fig = go.Figure()
        fig.add_trace(go.Bar(x=d["date"], y=d["yoy"], marker_color=COLORS["main"], name="Real GDP, % y/y"))
        fig.add_trace(go.Scatter(x=d["date"], y=d["qoq_sa"], mode="lines+markers", marker=dict(size=4),
                                 line=dict(color=COLORS["second"], width=1.4), name="% q/q, seasonally adjusted"))
        last = d.iloc[-1]
        panels.append(dict(
            key="gdp", title="5. Real GDP growth", fig=base_layout(fig, "% change"),
            latest=f"{last['yoy']:.1f}% y/y; {last['qoq_sa']:.1f}% q/q SA", latest_date=fmt_date(last["date"], "Quarterly"),
            units="Percent change in real (volume) GDP", freq="Quarterly",
            transform="None – growth rates as published by IBGE (y/y vs same quarter a year earlier; q/q on the seasonally "
                      "adjusted series). Not annualized.",
        ))

    # 6. Unemployment -----------------------------------------------------------------
    if unemp is not None:
        d = unemp[unemp["date"] >= start]
        fig = go.Figure(go.Scatter(x=d["date"], y=d["value"], line=dict(color=COLORS["main"], width=2), name="Unemployment rate"))
        last = d.iloc[-1]
        q_end = last["date"]
        q_start = q_end - pd.DateOffset(months=2)
        panels.append(dict(
            key="unemployment", title="6. Unemployment rate (PNAD Contínua)", fig=base_layout(fig, "% of labor force"),
            latest=f"{last['value']:.1f}% ({q_start:%b}–{q_end:%b %Y})", latest_date=fmt_date(last["date"], "Monthly"),
            units="Percent of the labor force (persons aged 14+)", freq="Monthly release of a rolling 3-month average",
            transform="None. Each point is the rolling quarter ending in that month (e.g. Aug–Sep–Oct is dated Oct). "
                      "Not seasonally adjusted, so compare with the same period a year earlier.",
        ))

    # 7. Reserves ---------------------------------------------------------------------
    if res is not None:
        d = res[res["date"] >= start].copy()
        d["bn"] = d["value"] / 1000
        fig = go.Figure(go.Scatter(x=d["date"], y=d["bn"], line=dict(color=COLORS["main"], width=1.6), name="Reserves, US$ bn"))
        last = d.iloc[-1]
        panels.append(dict(
            key="reserves", title="7. International reserves", fig=base_layout(fig, "US$ billion"),
            latest=f"US$ {last['bn']:.1f} bn", latest_date=fmt_date(last["date"], "Daily"),
            units="US$ billion (published in US$ million)", freq="Daily (business days)",
            transform="Unit conversion only: US$ million ÷ 1,000. Total reserves, international liquidity concept.",
        ))
    return panels


def build_html(panels, status, checks, meta) -> str:
    sources = {k: (v[1], v[2]) for k, v in SERIES.items()}
    cards = []
    for i, p in enumerate(panels):
        src_label, src_url = sources[p["key"]]
        p["fig"].update_layout(autosize=True, width=None)
        div = p["fig"].to_html(full_html=False, include_plotlyjs=False, div_id=f"chart_{p['key']}",
                               default_width="100%", default_height="340px",
                               config={"displaylogo": False, "responsive": True})
        st = status.get(p["key"], {})
        stale = "" if st.get("ok", True) else '<span class="stale">⚠ latest fetch failed – showing previously saved data</span>'
        cards.append(f"""
<section class="card">
  <h2>{html.escape(p['title'])}</h2>
  <div class="latest"><span class="big">{html.escape(p['latest'])}</span>
       <span class="obs">Latest observation: <b>{html.escape(p['latest_date'])}</b></span> {stale}</div>
  {div}
  <table class="meta">
    <tr><th>Units</th><td>{html.escape(p['units'])}</td></tr>
    <tr><th>Frequency</th><td>{html.escape(p['freq'])}</td></tr>
    <tr><th>Source</th><td><a href="{src_url}" target="_blank" rel="noopener">{html.escape(src_label)}</a></td></tr>
    <tr><th>Latest observation</th><td>{html.escape(p['latest_date'])}</td></tr>
    <tr><th>Transformation</th><td>{html.escape(p['transform'])}</td></tr>
  </table>
</section>""")

    check_rows = "".join(
        f"<tr><td>{html.escape(c['check'])}</td><td>{html.escape(str(c['observation']))}</td>"
        f"<td>{c['dashboard_value']}</td><td>{c['reference_value']}</td>"
        f"<td>{html.escape(str(c['reference_source']))}</td>"
        f"<td class=\"{'pass' if c['result'] == 'PASS' else 'warn'}\">{html.escape(c['result'])}</td></tr>"
        for c in checks)

    log_tail = ""
    lp = LOGS / "refresh_log.csv"
    if lp.exists():
        lg = pd.read_csv(lp).tail(21).iloc[::-1]
        log_tail = "".join(
            f"<tr><td>{html.escape(str(r.run_utc))}</td><td>{html.escape(str(r.series))}</td>"
            f"<td class=\"{'pass' if r.status == 'OK' else 'warn'}\">{r.status}</td>"
            f"<td>{html.escape(str(r.latest_obs))}</td><td>{r.rows}</td></tr>" for r in lg.itertuples())

    ok_all = all(s["ok"] for s in status.values())
    run_status = ("All series refreshed successfully" if ok_all
                  else f"Partial refresh – failed: {', '.join(k for k, s in status.items() if not s['ok'])}")

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Brazil Macro Monitor</title>
<script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
<style>
 body {{ font-family: Inter, -apple-system, "Segoe UI", Arial, sans-serif; margin: 0; background: #f6f7f9; color: #1d1d1f; }}
 header {{ background: #fff; border-bottom: 1px solid #e3e3e3; padding: 22px 32px; }}
 h1 {{ margin: 0 0 6px; font-size: 24px; }}
 .question {{ font-size: 15px; color: #444; max-width: 900px; }}
 .stamps {{ display: flex; gap: 14px; flex-wrap: wrap; margin-top: 14px; }}
 .stamp {{ background: #f0f4fa; border: 1px solid #d6e1f0; border-radius: 6px; padding: 8px 12px; font-size: 13px; }}
 .stamp b {{ display: block; font-size: 14px; }}
 main {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(min(560px, 100%), 1fr)); gap: 18px; padding: 22px 32px; }}
 .card {{ background: #fff; border: 1px solid #e3e3e3; border-radius: 8px; padding: 16px 18px; min-width: 0; overflow: hidden; }}
 .card h2 {{ font-size: 16px; margin: 0 0 6px; }}
 .latest {{ font-size: 13px; color: #555; margin-bottom: 4px; display: flex; gap: 14px; flex-wrap: wrap; align-items: baseline; }}
 .latest .big {{ font-size: 18px; color: #1f5fa8; font-weight: 600; }}
 .stale {{ color: #b9770e; font-weight: 600; }}
 table {{ border-collapse: collapse; width: 100%; font-size: 12.5px; }}
 .meta th {{ text-align: left; width: 140px; color: #666; font-weight: 500; vertical-align: top; padding: 3px 8px 3px 0; }}
 .meta td {{ padding: 3px 0; }}
 .wide {{ grid-column: 1 / -1; }}
 .grid th, .grid td {{ border-bottom: 1px solid #eee; padding: 5px 8px; text-align: left; }}
 .grid th {{ background: #fafafa; }}
 .pass {{ color: #1e8449; font-weight: 600; }} .warn {{ color: #b9770e; font-weight: 600; }}
 footer {{ padding: 0 32px 30px; font-size: 12px; color: #777; }}
 a {{ color: #1f5fa8; }}
</style></head>
<body>
<header>
  <h1>Brazil Macro Monitor</h1>
  <div class="question"><b>Question:</b> Has the Banco Central do Brasil's tightening cycle brought inflation back
  toward its 3% target, and at what cost to growth, jobs and the real? Charts start in January 2015 (IBC-Br in 2018)
  to show the 2015–16 recession, the pandemic, and the 2021–22 and 2024–25 hiking cycles.</div>
  <div class="stamps">
    <div class="stamp">Last successful refresh<b>{meta['last_success_brt']}</b>{meta['last_success_utc']}</div>
    <div class="stamp">This run<b>{meta['this_run_brt']}</b>{html.escape(run_status)}</div>
    <div class="stamp">Schedule<b>Twice daily, every day</b>10:17 and 14:17 Brasília time (GitHub Actions)</div>
  </div>
  <div class="question" style="margin-top:10px;font-size:13px">The refresh time is when this page last pulled data.
  Each chart's <i>latest observation</i> date is the last period the agency has published – the two differ because
  agencies release with a lag (IPCA ~10 days after month-end, GDP ~2 months after quarter-end).</div>
</header>
<main>
{''.join(cards)}
<section class="card wide">
  <h2>Automated cross-source checks (this run)</h2>
  <table class="grid"><tr><th>Check</th><th>Observation</th><th>Dashboard value</th><th>Reference value</th><th>Reference source</th><th>Result</th></tr>
  {check_rows}</table>
</section>
<section class="card wide">
  <h2>Refresh log (most recent entries)</h2>
  <table class="grid"><tr><th>Run (UTC)</th><th>Series</th><th>Status</th><th>Latest observation</th><th>Rows</th></tr>
  {log_tail}</table>
  <p style="font-size:12px;color:#777">Full log: <code>logs/refresh_log.csv</code> and <code>logs/last_run.txt</code> in the repository.</p>
</section>
</main>
<footer>Data: Instituto Brasileiro de Geografia e Estatística (IBGE) and Banco Central do Brasil (BCB), retrieved via their
public APIs. Built with Python, pandas and Plotly; refreshed by GitHub Actions.</footer>
<script>window.addEventListener('load', () =>
  document.querySelectorAll('.plotly-graph-div').forEach(d => Plotly.Plots.resize(d)));</script>
</body></html>"""


def main() -> int:
    run_utc = datetime.now(timezone.utc)
    log(f"Refresh started (Brasília {run_utc.astimezone(BRT):%Y-%m-%d %H:%M})")
    status = refresh_all()
    checks = cross_checks()

    meta_path = DATA / "metadata.json"
    old = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    ok_all = all(s["ok"] for s in status.values())
    utc_s = run_utc.strftime("%Y-%m-%d %H:%M UTC")
    brt_s = run_utc.astimezone(BRT).strftime("%d %b %Y, %H:%M Brasília")
    meta = {
        "this_run_utc": utc_s, "this_run_brt": brt_s, "this_run_all_ok": ok_all,
        "last_success_utc": utc_s if ok_all else old.get("last_success_utc", "never"),
        "last_success_brt": brt_s if ok_all else old.get("last_success_brt", "never"),
        "series": {k: {**status[k], "source": SERIES[k][1],
                       "latest_obs": status[k]["latest_obs"] or old.get("series", {}).get(k, {}).get("latest_obs", "")}
                   for k in SERIES},
    }
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    (DATA / "checks.json").write_text(json.dumps(checks, indent=2, ensure_ascii=False, default=str))

    lp = LOGS / "refresh_log.csv"
    rows = pd.DataFrame([{"run_utc": utc_s, "series": k, "status": "OK" if s["ok"] else "FAIL",
                          "latest_obs": meta["series"][k]["latest_obs"], "rows": s["rows"], "error": s["error"]}
                         for k, s in status.items()])
    rows.to_csv(lp, mode="a", header=not lp.exists(), index=False)

    panels = build_panels()
    (DOCS / "index.html").write_text(build_html(panels, status, checks, meta), encoding="utf-8")
    log(f"Dashboard written: docs/index.html ({len(panels)} charts)")
    log("Refresh finished: " + ("SUCCESS" if ok_all else "PARTIAL FAILURE"))
    (LOGS / "last_run.txt").write_text("\n".join(LOG_LINES) + "\n")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
