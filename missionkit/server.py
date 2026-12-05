"""Serveur MCP en lecture seule : un assistant (Claude Desktop, Claude Code) peut interroger
les missions, les KPIs, la réconciliation, la qualité et la to-do sans accès en écriture."""

from __future__ import annotations

from datetime import date
from functools import lru_cache

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from .config import load_grid, load_missions
from .kpis import fmt, status
from .reconcile import missing_by_agent, waterfall
from .report import MissionData, daily_report

app = MCPServer("contact-center-mission-kit")
READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


@lru_cache(maxsize=None)
def _data(mission_id: str) -> MissionData:
    missions = load_missions()
    if mission_id not in missions:
        raise ValueError(f"mission inconnue : {mission_id}. Missions : {sorted(missions)}")
    return MissionData(missions[mission_id])


def _days(md: MissionData, start: str | None, end: str | None) -> list[date]:
    lo = date.fromisoformat(start) if start else md.days[0]
    hi = date.fromisoformat(end) if end else md.days[-1]
    return [d for d in md.days if lo <= d <= hi]


@app.tool(annotations=READ_ONLY)
def list_missions() -> list[dict]:
    """Liste les missions : identifiant, client, métier, Team Leader, période couverte."""
    out = []
    for mid, m in load_missions().items():
        md = _data(mid)
        out.append({"mission_id": mid, "client": m.client, "metier": m.metier, "team_leader": m.team_leader,
                    "du": md.days[0].isoformat(), "au": md.days[-1].isoformat()})
    return out


@app.tool(annotations=READ_ONLY)
def mission_kpis(mission_id: str, start: str | None = None, end: str | None = None) -> dict:
    """KPIs d'une mission sur une période (dates ISO, bornes incluses), avec objectif et statut."""
    md = _data(mission_id)
    k = md.period(_days(md, start, end))["kpis"]
    return {kpi: {"valeur": fmt(kpi, k.get(kpi)), "objectif": fmt(kpi, s["target"]), "statut": status(md.mission, kpi, k.get(kpi))}
            for kpi, s in md.mission.kpis.items()} | {"appels_contractuels": k["appels_contractuels"]}


@app.tool(annotations=READ_ONLY)
def reconcile_crm_telephony(mission_id: str, start: str | None = None, end: str | None = None) -> dict:
    """Explique l'écart entre fiches CRM et appels contractuels, étape par étape, et liste les agents qui saisissent mal."""
    md = _data(mission_id)
    days = _days(md, start, end)
    p = md.period(days)
    src = md.src.__class__(md.src.tel[md.src.tel["day"].isin(days)], md.src.crm)
    return {"cascade": waterfall(p["recon"]), "appels_non_saisis_par_agent": missing_by_agent(src)}


@app.tool(annotations=READ_ONLY)
def call_quality(mission_id: str, agent: str | None = None) -> dict:
    """Taux de respect de chaque critère de la grille d'écoute, pour la mission ou un agent."""
    md = _data(mission_id)
    q = md.quality if agent is None else md.quality[md.quality["agent"] == agent]
    grid = load_grid(md.mission.grid)
    return {"appels_evalues": len(q), "criteres": {c["label"]: round(float(q[c["id"]].mean()), 2) if len(q) else None
                                                    for c in grid["criteria"]}}


@app.tool(annotations=READ_ONLY)
def todo(mission_id: str, start: str | None = None, end: str | None = None) -> list[dict]:
    """Actions à mener, chacune avec son destinataire et le chiffre qui la justifie."""
    md = _data(mission_id)
    return md.period(_days(md, start, end))["todo"]


@app.tool(annotations=READ_ONLY)
def get_daily_report(mission_id: str, day: str | None = None) -> str:
    """Rapport quotidien en Markdown pour le Team Leader (dernier jour par défaut)."""
    md = _data(mission_id)
    return daily_report(md, date.fromisoformat(day) if day else md.days[-1])


def main():
    app.run()


if __name__ == "__main__":
    main()
