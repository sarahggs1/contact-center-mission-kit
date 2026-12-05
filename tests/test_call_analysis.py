import json
from types import SimpleNamespace

import pytest

from missionkit.call_analysis import ClaudeScorer, check, schema
from missionkit.config import load_grid

GRID = load_grid("service_client")
IDS = [c["id"] for c in GRID["criteria"]]
TRANSCRIPT = "Conseiller : Maison Ilona bonjour, Inès à votre écoute.\nClient : Ma commande n'est pas arrivée.\nConseiller : Je vous renvoie le colis aujourd'hui."


def answer(**over):
    items = [{"criterion": c, "met": False, "evidence": ""} for c in IDS]
    items[0] = {"criterion": "accueil", "met": True, "evidence": "Maison Ilona bonjour, Inès à votre écoute."}
    for it in items:
        it.update(over.get(it["criterion"], {}))
    return {"criteria": items, "summary": "ok"}


class FakeClient:
    def __init__(self, payload, stop_reason="end_turn"):
        self.calls = []
        msg = SimpleNamespace(stop_reason=stop_reason, usage=SimpleNamespace(input_tokens=500, output_tokens=120),
                              content=[SimpleNamespace(type="thinking"), SimpleNamespace(type="text", text=json.dumps(payload))])
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: self.calls.append(kw) or msg))


def test_requete_envoyee_au_modele():
    client = FakeClient(answer())
    out = ClaudeScorer(client, GRID, "Maison Ilona").score(TRANSCRIPT)
    kw = client.calls[0]
    assert kw["model"] == "claude-opus-5-5"
    assert kw["thinking"] == {"type": "adaptive"}
    assert kw["output_config"]["format"]["schema"] == schema(GRID)
    assert out["accueil"] == {"met": True, "evidence": "Maison Ilona bonjour, Inès à votre écoute.", "status": "ok"}


def test_preuve_inventee_a_reecouter():
    res = check(answer(solution={"met": True, "evidence": "je vous rembourse intégralement"}), TRANSCRIPT, GRID)
    assert res["solution"]["status"] == "a_reecouter"


def test_preuve_dite_par_le_client_refusee():
    res = check(answer(solution={"met": True, "evidence": "Ma commande n'est pas arrivée."}), TRANSCRIPT, GRID)
    assert res["solution"]["status"] == "a_reecouter"


def test_critere_manquant():
    a = answer()
    a["criteria"] = a["criteria"][1:]
    with pytest.raises(ValueError, match="manquants"):
        check(a, TRANSCRIPT, GRID)


def test_critere_en_double():
    a = answer()
    a["criteria"].append(a["criteria"][0])
    with pytest.raises(ValueError, match="deux fois"):
        check(a, TRANSCRIPT, GRID)


@pytest.mark.parametrize("reason", ["refusal", "max_tokens"])
def test_arret_anormal(reason):
    with pytest.raises(RuntimeError):
        ClaudeScorer(FakeClient(answer(), stop_reason=reason), GRID, "Maison Ilona").score(TRANSCRIPT)


def test_schema_strict():
    s = schema(GRID)
    assert s["properties"]["criteria"]["items"]["properties"]["criterion"]["enum"] == IDS
