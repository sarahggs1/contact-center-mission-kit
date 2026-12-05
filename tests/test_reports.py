from missionkit.config import load_grid, load_missions
from missionkit.report import MissionData, daily_report, dashboard_html, weekly_report
from missionkit.simulate import agent_profiles, simulate_mission

MISSIONS = load_missions()


def data(tmp_path, mid):
    m = MISSIONS[mid]
    simulate_mission(m, tmp_path / mid)
    return MissionData(m, tmp_path)


def test_coaching_retrouve_les_points_faibles(tmp_path):
    md = data(tmp_path, "mutuelle-horizon-sav")
    grid = load_grid(md.mission.grid)
    labels = {c["id"]: c["label"] for c in grid["criteria"]}
    weak = {(a, labels[c]) for a, p in agent_profiles(md.mission, grid).items() for c, v in p["criteria"].items() if v == 0.3}
    actions = " ".join(t["action"] for t in md.period(md.days)["todo"])
    for agent, label in weak:
        assert f"{agent} sur « {label} »" in actions


def test_adoption_faible_signalee(tmp_path):
    md = data(tmp_path, "mutuelle-horizon-sav")
    assert any("n'utilise pas son rapport" in t["action"] for t in md.period(md.days)["todo"])
    md = data(tmp_path, "maison-ilona-sav")
    assert not any("n'utilise pas son rapport" in t["action"] for t in md.period(md.days)["todo"])


def test_rapports_generes(tmp_path):
    md = data(tmp_path, "volta-energie-vente")
    assert "Taux de conversion" in daily_report(md, md.days[-1])
    assert "Résolution" not in weekly_report(md, md.days[-7])
    assert dashboard_html(md).count("data:image/png;base64,") == 3
