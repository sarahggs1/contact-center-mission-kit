"""To-do alimentée automatiquement : chaque action dit quoi faire, pour qui, et sur quel chiffre elle s'appuie."""

from __future__ import annotations

from datetime import date

import pandas as pd

from .config import Mission, load_grid
from .kpis import fmt, status


def build_todo(mission: Mission, kpis: dict, recon: pd.DataFrame, missing: dict, quality: pd.DataFrame,
               usage: pd.DataFrame, days: list[date], min_calls: int = 5) -> list[dict]:
    grid = load_grid(mission.grid)
    labels = {c["id"]: c["label"] for c in grid["criteria"]}
    todo = []
    for kpi, spec in mission.kpis.items():
        v = kpis.get(kpi)
        if status(mission, kpi, v) == "alerte":
            todo.append({"priorite": 1, "pour": mission.team_leader, "action": f"{spec['label']} hors objectif",
                         "preuve": f"{fmt(kpi, v)} pour un objectif de {fmt(kpi, spec['target'])}"})
    q = quality[quality["day"].isin(days)]
    for agent, g in q.groupby("agent"):
        if len(g) < min_calls:
            continue
        for cid in labels:
            rate = g[cid].mean()
            if rate < 0.5:
                todo.append({"priorite": 2, "pour": mission.team_leader, "action": f"Coaching de {agent} sur « {labels[cid]} »",
                             "preuve": f"critère respecté sur {100 * rate:.0f} % de ses {len(g)} appels évalués"})
    total = int(recon["appels_contractuels"].sum())
    for agent, n in sorted(missing.items(), key=lambda x: -x[1]):
        if n >= max(10, 0.01 * total):
            todo.append({"priorite": 2, "pour": mission.team_leader, "action": f"Rappeler à {agent} de saisir ses appels dans le CRM",
                         "preuve": f"{n} appels traités sans fiche CRM sur la période"})
    dups = -int(recon["doublons"].sum())
    if dups:
        todo.append({"priorite": 3, "pour": "équipe tech", "action": "Corriger la double synchronisation vers le CRM",
                     "preuve": f"{dups} fiche(s) en double sur la période"})
    opened = usage[usage["date"].isin([d.isoformat() for d in days])]
    rate = len(opened) / len(days) if days else 0
    if rate < 0.5:
        todo.append({"priorite": 1, "pour": "Responsable Produit & IA", "action": f"Comprendre pourquoi {mission.team_leader} n'utilise pas son rapport",
                     "preuve": f"rapport ouvert {len(opened)} jours sur {len(days)}"})
    return sorted(todo, key=lambda t: t["priorite"])
