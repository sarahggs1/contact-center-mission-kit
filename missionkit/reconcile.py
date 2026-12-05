"""Connexion des sources et réconciliation des KPIs.

Le Team Leader compte ses appels dans le CRM, le client facture sur l'export téléphonie. Les deux
chiffres ne sont jamais égaux : on part du nombre de fiches CRM et on retire ou ajoute chaque cause
d'écart, jusqu'à retomber exactement sur le nombre d'appels contractuels de la téléphonie.
S'il reste une différence, elle est affichée comme « écart non expliqué » au lieu d'être masquée."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from .config import Mission

STEPS = [("doublons", "Doublons CRM (même appel saisi deux fois)"),
         ("saisies_manuelles", "Saisies manuelles sans appel (e-mails, relances)"),
         ("appels_courts", "Appels coupés sous le seuil contractuel mais saisis"),
         ("decalage_date", "Fiches datées d'un autre jour que l'appel (saisie après minuit)"),
         ("non_saisis", "Appels traités mais jamais saisis dans le CRM")]


@dataclass
class Sources:
    tel: pd.DataFrame
    crm: pd.DataFrame


def load_sources(folder: Path, mission: Mission) -> Sources:
    tel = pd.read_csv(folder / "telephony.csv", dtype={"agent": str}).fillna({"agent": ""})
    start = pd.to_datetime(tel["start_utc"]).dt.tz_localize(ZoneInfo(mission.telephony_timezone))
    tel["start_local"] = start.dt.tz_convert(ZoneInfo(mission.timezone))
    tel["day"] = tel["start_local"].dt.date      # jour contractuel = jour local, pas le jour UTC
    tel["day_utc"] = start.dt.date
    tel["contract"] = (tel["status"] == "answered") & (tel["talk_sec"] >= mission.contract_min_talk_sec)
    crm = pd.read_csv(folder / "crm.csv", dtype={"call_id": str}).fillna({"call_id": ""})
    crm["day"] = pd.to_datetime(crm["created_local"]).dt.date
    return Sources(tel, crm)


def reconcile(src: Sources, days: list | None = None) -> pd.DataFrame:
    """Une ligne par jour : fiches CRM, chaque étape de la cascade, appels contractuels, écart non expliqué."""
    tel, crm = src.tel, src.crm
    call_day = tel.set_index("call_id")["day"]
    contract_ids = set(tel.loc[tel["contract"], "call_id"])
    short_ids = set(tel.loc[(tel["status"] == "answered") & ~tel["contract"], "call_id"])
    with_call = crm[crm["call_id"] != ""]
    dup_mask = with_call.duplicated("call_id", keep="first")
    first = with_call[~dup_mask]
    rows = []
    days = days or sorted(set(tel["day"]) | set(crm["day"]))
    for d in days:
        crm_d = crm[crm["day"] == d]
        r = {"day": d, "fiches_crm": len(crm_d)}
        r["doublons"] = -int(dup_mask[with_call["day"] == d].sum())
        r["saisies_manuelles"] = -int((crm_d["call_id"] == "").sum())
        firsts_d = first[first["day"] == d]
        r["appels_courts"] = -int(firsts_d["call_id"].isin(short_ids).sum())
        valid = first[first["call_id"].isin(contract_ids)]
        moved_out = int(((valid["day"] == d) & (valid["call_id"].map(call_day) != d)).sum())
        moved_in = int(((valid["day"] != d) & (valid["call_id"].map(call_day) == d)).sum())
        r["decalage_date"] = moved_in - moved_out
        tel_d = tel[(tel["day"] == d) & tel["contract"]]
        r["non_saisis"] = int((~tel_d["call_id"].isin(first["call_id"])).sum())
        r["appels_contractuels"] = len(tel_d)
        r["ecart_non_explique"] = r["appels_contractuels"] - (r["fiches_crm"] + sum(r[k] for k, _ in STEPS))
        rows.append(r)
    return pd.DataFrame(rows)


def waterfall(table: pd.DataFrame) -> list[dict]:
    """Cascade agrégée sur la période, prête à afficher ou à renvoyer par le serveur MCP."""
    out = [{"etape": "Fiches dans le CRM", "valeur": int(table["fiches_crm"].sum())}]
    for key, label in STEPS:
        out.append({"etape": label, "valeur": int(table[key].sum())})
    if int(table["ecart_non_explique"].sum()):
        out.append({"etape": "Écart non expliqué", "valeur": int(table["ecart_non_explique"].sum())})
    out.append({"etape": "Appels contractuels (téléphonie)", "valeur": int(table["appels_contractuels"].sum())})
    return out


def missing_by_agent(src: Sources) -> dict[str, int]:
    logged = set(src.crm["call_id"])
    miss = src.tel[src.tel["contract"] & ~src.tel["call_id"].isin(logged)]
    return miss["agent"].value_counts().to_dict()


def utc_day_error(src: Sources) -> int:
    """Nombre d'appels qu'un rapport groupé par jour UTC (erreur fréquente) attribuerait au mauvais jour."""
    return int((src.tel["day"] != src.tel["day_utc"]).sum())
