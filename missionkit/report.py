"""Rapports automatiques : rapport quotidien et comité de production hebdomadaire en Markdown,
tableau de bord HTML autonome par mission. Le même gabarit sert à toutes les missions ; seuls la
configuration et la grille changent."""

from __future__ import annotations

import base64
import io
from datetime import date, timedelta
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from .config import ROOT, Mission, load_grid, load_missions
from .kpis import compute, fmt, quality_records, status
from .reconcile import STEPS, load_sources, missing_by_agent, reconcile, waterfall
from .todo import build_todo


class MissionData:
    """Toutes les données d'une mission, chargées une fois."""

    def __init__(self, mission: Mission, data: Path = ROOT / "data"):
        self.mission = mission
        folder = data / mission.mission_id
        self.src = load_sources(folder, mission)
        self.quality = quality_records(folder, mission)
        self.usage = pd.read_csv(folder / "usage.csv")
        self.days = sorted(set(self.src.tel["day"]))
        self.recon = reconcile(self.src, self.days)

    def period(self, days: list[date]) -> dict:
        recon = self.recon[self.recon["day"].isin(days)]
        k = compute(self.src, self.quality, self.mission, days)
        todo = build_todo(self.mission, k, recon, missing_by_agent(self.src.__class__(
            self.src.tel[self.src.tel["day"].isin(days)], self.src.crm)), self.quality, self.usage, days)
        return {"kpis": k, "recon": recon, "todo": todo}


def _kpi_table(md: MissionData, k: dict) -> list[str]:
    m = md.mission
    lines = ["| Indicateur | Valeur | Objectif | Statut |", "|---|---|---|---|"]
    for kpi, spec in m.kpis.items():
        s = status(m, kpi, k.get(kpi))
        lines.append(f"| {spec['label']} | {fmt(kpi, k.get(kpi))} | {fmt(kpi, spec['target'])} | {'OK' if s == 'ok' else 'À surveiller' if s == 'alerte' else s} |")
    lines.append(f"| Appels présentés / contractuels | {k['appels_presentes']} / {k['appels_contractuels']} | | |")
    return lines


def daily_report(md: MissionData, day: date) -> str:
    p = md.period([day])
    r = p["recon"].iloc[0]
    m = md.mission
    out = [f"# Rapport quotidien – {m.client}", f"*{day.strftime('%d/%m/%Y')} · pour {m.team_leader}*", ""]
    out += _kpi_table(md, p["kpis"])
    out += ["", "## CRM et téléphonie", f"{int(r['fiches_crm'])} fiches CRM pour {int(r['appels_contractuels'])} appels contractuels."]
    for key, label in STEPS:
        if r[key]:
            out.append(f"- {label} : {int(r[key]):+d}")
    if r["ecart_non_explique"]:
        out.append(f"- **Écart non expliqué : {int(r['ecart_non_explique']):+d}, à analyser**")
    out += ["", "## À faire"] + ([f"- **{t['action']}** ({t['pour']}) – {t['preuve']}" for t in p["todo"]] or ["- Rien à signaler."])
    return "\n".join(out) + "\n"


def weekly_report(md: MissionData, week_start: date) -> str:
    days = [d for d in (week_start + timedelta(i) for i in range(7)) if d in md.days]
    p = md.period(days)
    prev = md.period([d - timedelta(7) for d in days if d - timedelta(7) in md.days]) if days[0] - timedelta(7) in md.days else None
    m = md.mission
    out = [f"# Comité de production – {m.client}", f"*Semaine du {days[0].strftime('%d/%m')} au {days[-1].strftime('%d/%m/%Y')}*", ""]
    out += _kpi_table(md, p["kpis"])
    if prev:
        out += ["", "Évolution par rapport à la semaine précédente :"]
        for kpi, spec in m.kpis.items():
            a, b = prev["kpis"].get(kpi), p["kpis"].get(kpi)
            if a is not None and b is not None:
                out.append(f"- {spec['label']} : {fmt(kpi, a)} → {fmt(kpi, b)}")
    out += ["", "## Réconciliation CRM / téléphonie", "| Étape | Appels |", "|---|---|"]
    out += [f"| {w['etape']} | {w['valeur']:+d} |" if i not in (0,) and "contractuels" not in w["etape"] else f"| **{w['etape']}** | **{w['valeur']}** |"
            for i, w in enumerate(waterfall(p["recon"]))]
    q = md.quality[md.quality["day"].isin(days)]
    if len(q):
        grid = load_grid(m.grid)
        out += ["", f"## Qualité ({len(q)} appels évalués)", "| Critère | Respecté |", "|---|---|"]
        out += [f"| {c['label']} | {100 * q[c['id']].mean():.0f} % |" for c in grid["criteria"]]
    out += ["", "## Plan d'action"] + ([f"{i}. **{t['action']}** ({t['pour']}) – {t['preuve']}" for i, t in enumerate(p["todo"], 1)] or ["Rien à signaler."])
    return "\n".join(out) + "\n"


def _png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def dashboard_html(md: MissionData) -> str:
    m = md.mission
    p = md.period(md.days)
    r = md.recon
    fig, ax = plt.subplots(figsize=(7, 2.8))
    ax.plot(r["day"], r["fiches_crm"], label="Fiches CRM", color="#c2410c")
    ax.plot(r["day"], r["appels_contractuels"], label="Appels contractuels (téléphonie)", color="#1d4ed8")
    ax.set_title("Appels par jour : CRM et téléphonie")
    ax.legend(fontsize=8)
    fig.autofmt_xdate()
    calls = _png(fig)
    w = waterfall(r)
    fig, ax = plt.subplots(figsize=(7, 2.8))
    labels = [x["etape"].split(" (")[0] for x in w]
    vals = [x["valeur"] for x in w]
    ax.barh(labels[::-1], vals[::-1], color=["#1d4ed8" if i in (0, len(w) - 1) else "#c2410c" for i in range(len(w))][::-1])
    ax.set_title("Du CRM à la téléphonie : explication de l'écart (période)")
    ax.tick_params(labelsize=8)
    wf = _png(fig)
    grid = load_grid(m.grid)
    q = md.quality
    fig, ax = plt.subplots(figsize=(7, 2.6))
    ax.bar([c["label"] for c in grid["criteria"]], [q[c["id"]].mean() for c in grid["criteria"]], color="#1d4ed8")
    ax.set_ylim(0, 1)
    ax.set_title(f"Qualité par critère ({len(q)} appels évalués)")
    ax.tick_params(axis="x", labelsize=8, rotation=15)
    qual = _png(fig)
    cards = "".join(
        f"<div class='card {status(m, k, p['kpis'].get(k))}'><div class='lab'>{s['label']}</div><div class='val'>{fmt(k, p['kpis'].get(k))}</div>"
        f"<div class='tgt'>objectif {fmt(k, s['target'])}</div></div>" for k, s in m.kpis.items())
    todo = "".join(f"<li><b>{t['action']}</b> <span class='who'>({t['pour']})</span><br><span class='ev'>{t['preuve']}</span></li>" for t in p["todo"])
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{m.client} – tableau de bord</title><style>
body{{font:14px/1.5 system-ui,sans-serif;margin:0;padding:20px 16px;background:#f7f7f5;color:#1f2328}}main{{max-width:900px;margin:auto}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}}.card{{background:#fff;border-radius:8px;padding:10px 12px;border-left:4px solid #16a34a}}
.card.alerte{{border-left-color:#dc2626}}.lab{{color:#5b6169;font-size:12px}}.val{{font-size:22px;font-weight:600}}.tgt{{color:#5b6169;font-size:12px}}
img{{max-width:100%;background:#fff;border-radius:8px;margin-top:12px}}li{{margin:6px 0}}.who,.ev{{color:#5b6169;font-size:13px}}
</style></head><body><main><h1>{m.client}</h1><p>{m.metier.replace('_', ' ')} · {len(md.days)} jours · Team Leader : {m.team_leader}</p>
<div class="cards">{cards}</div><img src="data:image/png;base64,{calls}" alt="appels par jour"><img src="data:image/png;base64,{wf}" alt="réconciliation">
<img src="data:image/png;base64,{qual}" alt="qualité"><h2>À faire</h2><ol>{todo}</ol></main></body></html>"""


def build_all(data: Path = ROOT / "data", out: Path = ROOT / "reports") -> list[Path]:
    written = []
    for mid, m in load_missions().items():
        md = MissionData(m, data)
        folder = out / mid
        folder.mkdir(parents=True, exist_ok=True)
        last = md.days[-1]
        for path, text in [(folder / f"quotidien_{last}.md", daily_report(md, last)),
                           (folder / f"comite_{md.days[-7]}.md", weekly_report(md, md.days[-7])),
                           (folder / "tableau_de_bord.html", dashboard_html(md))]:
            path.write_text(text, encoding="utf-8")
            written.append(path)
    return written


if __name__ == "__main__":
    for p in build_all():
        print(p.relative_to(ROOT))
