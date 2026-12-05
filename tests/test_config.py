import json

import pytest

from missionkit.config import load_grid, load_missions, validate_mission


def base():
    return json.loads(next(iter(sorted((__import__("missionkit.config").config.ROOT / "missions").glob("*vente*.json")))).read_text(encoding="utf-8"))


def test_missions_du_depot_valides():
    assert len(load_missions()) == 3


def test_champ_manquant():
    cfg = base()
    del cfg["team_leader"]
    assert "champ manquant : team_leader" in validate_mission(cfg)


def test_kpi_incoherent_avec_le_metier():
    cfg = base()
    cfg["kpis"]["taux_resolution"] = {"label": "x", "target": 0.8, "direction": "min"}
    assert any("vente" in p for p in validate_mission(cfg))


def test_mission_invalide_refusee(tmp_path):
    cfg = base()
    cfg["kpis"]["nps"] = {"label": "NPS", "target": 30, "direction": "min"}
    (tmp_path / "m.json").write_text(json.dumps(cfg), encoding="utf-8")
    with pytest.raises(ValueError, match="KPI inconnu"):
        load_missions(tmp_path)


def test_grille_doublon(tmp_path):
    (tmp_path / "g.json").write_text(json.dumps({"criteria": [{"id": "a"}, {"id": "a"}]}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_grid("g", tmp_path)
