"""Chargement des configurations de mission et des grilles d'écoute."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {"mission_id", "client", "metier", "team_leader", "timezone", "telephony_timezone",
            "contract_min_talk_sec", "service_hours", "agents", "calls_per_day", "grid", "kpis"}
KNOWN_KPIS = {"taux_decroche", "dmt_sec", "taux_resolution", "taux_conversion", "qualite"}


@dataclass(frozen=True)
class Mission:
    raw: dict

    def __getattr__(self, name):
        try:
            return self.raw[name]
        except KeyError as exc:
            raise AttributeError(name) from exc


def validate_mission(cfg: dict) -> list[str]:
    problems = [f"champ manquant : {k}" for k in sorted(REQUIRED - cfg.keys())]
    for k in cfg.get("kpis", {}):
        if k not in KNOWN_KPIS:
            problems.append(f"KPI inconnu : {k}")
    if cfg.get("metier") == "vente" and "taux_resolution" in cfg.get("kpis", {}):
        problems.append("taux_resolution n'a pas de sens pour une mission de vente")
    if cfg.get("metier") == "service_client" and "taux_conversion" in cfg.get("kpis", {}):
        problems.append("taux_conversion n'a pas de sens pour une mission de service client")
    return problems


def load_missions(folder: Path = ROOT / "missions") -> dict[str, Mission]:
    out = {}
    for path in sorted(folder.glob("*.json")):
        cfg = json.loads(path.read_text(encoding="utf-8"))
        problems = validate_mission(cfg)
        if problems:
            raise ValueError(f"{path.name} : " + " ; ".join(problems))
        out[cfg["mission_id"]] = Mission(cfg)
    return out


def load_grid(name: str, folder: Path = ROOT / "grids") -> dict:
    grid = json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
    ids = [c["id"] for c in grid["criteria"]]
    if len(ids) != len(set(ids)):
        raise ValueError(f"grille {name} : identifiants de critères en double")
    return grid
