import json
from datetime import date

import pandas as pd
import pytest

from missionkit.config import load_missions
from missionkit.reconcile import Sources, load_sources, missing_by_agent, reconcile, utc_day_error, waterfall
from missionkit.simulate import simulate_mission

MISSIONS = load_missions()


@pytest.fixture(scope="module")
def simulated(tmp_path_factory):
    out = {}
    for mid, m in MISSIONS.items():
        folder = tmp_path_factory.mktemp(mid)
        simulate_mission(m, folder)
        out[mid] = (m, folder, json.loads((folder / "truth.json").read_text(encoding="utf-8")))
    return out


@pytest.mark.parametrize("mid", sorted(MISSIONS))
def test_cascade_retrouve_les_anomalies_injectees(simulated, mid):
    m, folder, truth = simulated[mid]
    src = load_sources(folder, m)
    r = reconcile(src)
    assert -r["doublons"].sum() == truth["duplicates"]
    assert -r["saisies_manuelles"].sum() == truth["manual"]
    assert -r["appels_courts"].sum() == truth["short_logged"]
    assert r["non_saisis"].sum() == truth["missing"]
    assert (r["ecart_non_explique"] == 0).all()
    assert missing_by_agent(src) == truth["missing_by_agent"]


@pytest.mark.parametrize("mid", sorted(MISSIONS))
def test_cascade_somme_exacte(simulated, mid):
    m, folder, _ = simulated[mid]
    w = waterfall(reconcile(load_sources(folder, m)))
    assert sum(x["valeur"] for x in w[:-1]) == w[-1]["valeur"]


def test_jour_local_et_non_utc():
    # 23h30 UTC le 16/11 = 00h30 le 17/11 à Paris : l'appel compte pour le 17.
    tel = pd.DataFrame({"call_id": ["a"], "agent": ["X"], "status": ["answered"], "talk_sec": [120],
                        "start_utc": ["2026-11-16 23:30:00"]})
    start = pd.to_datetime(tel["start_utc"]).dt.tz_localize("UTC")
    tel["day"] = start.dt.tz_convert("Europe/Paris").dt.date
    tel["day_utc"] = start.dt.date
    tel["contract"] = True
    src = Sources(tel, pd.DataFrame({"call_id": [], "day": []}))
    assert tel["day"].iloc[0] == date(2026, 11, 17)
    assert utc_day_error(src) == 1
