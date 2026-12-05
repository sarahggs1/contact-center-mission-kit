"""KPIs d'une mission, calculés sur les sources réconciliées (jour local, seuil contractuel, sans doublons)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd

from .call_analysis import weighted_score
from .config import Mission, load_grid
from .reconcile import Sources


def quality_records(folder: Path, mission: Mission) -> pd.DataFrame:
    """Grilles d'écoute remplies par les superviseurs (double écoute), une ligne par appel évalué."""
    grid = load_grid(mission.grid)
    rows = []
    for line in (folder / "transcripts.jsonl").read_text(encoding="utf-8").splitlines():
        t = json.loads(line)
        rows.append({"call_id": t["call_id"], "agent": t["agent"], "day": date.fromisoformat(t["date"]),
                     "score": weighted_score({k: {"met": v} for k, v in t["labels"].items()}, grid), **t["labels"]})
    return pd.DataFrame(rows)


def compute(src: Sources, quality: pd.DataFrame, mission: Mission, days: list[date]) -> dict:
    tel = src.tel[src.tel["day"].isin(days)]
    contract = tel[tel["contract"]]
    crm = src.crm[src.crm["call_id"] != ""].drop_duplicates("call_id")
    logged = crm[crm["call_id"].isin(contract["call_id"])]
    out = {"appels_presentes": len(tel), "appels_contractuels": len(contract)}
    out["taux_decroche"] = float((tel["status"] == "answered").mean()) if len(tel) else None
    out["dmt_sec"] = float(contract["talk_sec"].mean()) if len(contract) else None
    if "taux_resolution" in mission.kpis:
        out["taux_resolution"] = float((logged["outcome"] == "resolu").mean()) if len(logged) else None
    if "taux_conversion" in mission.kpis:
        out["taux_conversion"] = float((logged["outcome"] == "vente").mean()) if len(logged) else None
    q = quality[quality["day"].isin(days)]
    out["qualite"] = float(q["score"].mean()) if len(q) else None
    out["appels_evalues"] = len(q)
    return out


def status(mission: Mission, kpi: str, value) -> str:
    if value is None:
        return "n/a"
    spec = mission.kpis[kpi]
    ok = value >= spec["target"] if spec["direction"] == "min" else value <= spec["target"]
    return "ok" if ok else "alerte"


def fmt(kpi: str, value) -> str:
    if value is None:
        return "–"
    if kpi == "dmt_sec":
        return f"{int(value // 60)} min {int(value % 60):02d} s"
    return f"{100 * value:.1f} %"
