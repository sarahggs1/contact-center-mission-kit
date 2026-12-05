"""Génère des données simulées réalistes pour chaque mission : export téléphonie (UTC), export CRM
(heure locale), transcriptions d'appels annotées selon la grille d'écoute, et journal d'usage des
rapports. Les anomalies classiques sont injectées volontairement et comptées dans truth.json, pour
vérifier que la réconciliation les retrouve toutes."""

from __future__ import annotations

import json
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .config import ROOT, Mission, load_grid, load_missions

START, DAYS = date(2026, 11, 16), 14
FIRST_NAMES = ["Inès", "Yanis", "Léa", "Mehdi", "Chloé", "Rayan", "Sarah", "Lucas", "Amira", "Hugo"]

PHRASES = {
    "service_client": {
        "accueil": (["Bonjour, {agent} du service client {brand}, que puis-je pour vous ?",
                     "{brand}, bonjour, vous êtes en ligne avec {agent}.",
                     "Bienvenue chez {brand}, c'est {agent} à l'appareil."],
                    ["Allô, oui ?", "Bonjour, je vous écoute."]),
        "identification": (["Pouvez-vous me donner votre numéro client ?",
                            "Je vais d'abord vérifier votre identité : quel est votre nom et votre e-mail ?",
                            "Vous me confirmez l'adresse mail rattachée à votre compte ?"], []),
        "decouverte": (["Qu'est-ce qui vous amène aujourd'hui ?",
                        "Pouvez-vous m'expliquer ce qui s'est passé ?",
                        "Racontez-moi, comment ça s'est passé avec votre commande ?"],
                       ["C'est pour une commande ?"]),
        "reformulation": (["Si je comprends bien, {issue_short}.",
                           "Donc, pour résumer, {issue_short}.",
                           "Autrement dit, {issue_short}."], []),
        "solution": (["Je vous renvoie le produit aujourd'hui, vous le recevrez sous 48 heures.",
                      "Le remboursement sera effectué sous 5 jours ouvrés.",
                      "C'est réglé : un nouveau colis part ce soir."],
                     ["Je ne sais pas trop, il faudra rappeler.", "Je transmets, on vous recontactera."]),
        "conclusion": (["Puis-je vous aider pour autre chose ? Excellente journée !",
                        "Y a-t-il autre chose ? Au revoir et merci de votre appel.",
                        "Autre chose pour vous ? Très bonne fin de journée."],
                       ["Voilà. Au revoir."]),
    },
    "vente": {
        "accueil": (["Bonjour, {agent} de {brand}, je vous appelle au sujet de votre contrat d'énergie.",
                     "{brand}, bonjour, vous êtes en ligne avec {agent}.",
                     "Bienvenue chez {brand}, c'est {agent} à l'appareil."],
                    ["Allô, oui ?", "Bonjour, je vous écoute."]),
        "decouverte": (["Vous êtes propriétaire ou locataire de votre logement ?",
                        "Quelle est votre consommation annuelle environ ?",
                        "Vous chauffez votre logement à l'électricité ?"], []),
        "argumentation": (["Avec votre consommation, l'offre Volta Fixe vous ferait économiser environ 120 euros par an.",
                           "Comme vous êtes chauffé à l'électricité, l'offre heures creuses est la plus adaptée.",
                           "Pour un foyer comme le vôtre, notre prix fixe protège des hausses."],
                          ["Nous avons plusieurs offres sur notre site."]),
        "objection": (["Je comprends, mais le prix est garanti deux ans, sans frais de résiliation.",
                       "Bien sûr, sachez que vous pouvez annuler sous 14 jours.",
                       "Justement, aucun engagement : vous partez quand vous voulez."],
                      ["D'accord, comme vous voulez."]),
        "closing": (["Je vous propose de souscrire maintenant, cela prend cinq minutes.",
                     "On lance la souscription ensemble ?",
                     "Je peux vous envoyer le contrat à signer par e-mail dès maintenant."], []),
        "conclusion": (["Pour récapituler : offre Volta Fixe, début le 1er du mois. Merci et bonne journée !",
                        "Donc on part sur l'offre fixe, vous recevez le mail ce soir. Bonne soirée !"],
                       ["Merci, au revoir."]),
    },
}
ISSUES = [("Bonjour, je n'ai toujours pas reçu ma commande.", "votre colis n'est pas arrivé",
           "Le suivi indique livré depuis lundi, mais je n'ai rien reçu."),
          ("J'ai été débitée deux fois pour la même commande.", "vous avez été débité deux fois",
           "Je vois deux prélèvements de 64 euros sur mon relevé."),
          ("Le flacon est arrivé cassé.", "votre produit est arrivé abîmé",
           "Le colis était mouillé et le flacon fendu en deux."),
          ("J'attends un remboursement depuis deux semaines.", "vous attendez toujours votre remboursement",
           "J'ai renvoyé l'article il y a quinze jours et toujours rien.")]
OBJECTIONS = ["C'est trop cher pour moi.", "Je dois réfléchir.", "Je suis déjà engagé ailleurs."]


def _rng(*keys) -> np.random.Generator:
    return np.random.default_rng(zlib.crc32("|".join(map(str, keys)).encode()))


def brand(mission: Mission) -> str:
    return mission.client.split(" (")[0]


def agent_profiles(mission: Mission, grid: dict) -> dict:
    """Probabilité de respecter chaque critère, par conseiller. Deux conseillers ont un point faible,
    un autre oublie souvent de saisir ses appels dans le CRM."""
    rng = _rng(mission.mission_id, "profiles")
    agents = [f"{mission.mission_id[:3].upper()}-{FIRST_NAMES[i]}" for i in range(mission.agents)]
    crit = [c["id"] for c in grid["criteria"]]
    prof = {a: {"criteria": {c: float(rng.uniform(0.82, 0.97)) for c in crit}, "missing_log": 0.02} for a in agents}
    weak = rng.choice(len(agents), size=2, replace=False)
    for i, c in zip(weak, rng.choice(crit[1:], size=2, replace=False)):
        prof[agents[i]]["criteria"][c] = 0.3
    prof[agents[int(rng.integers(len(agents)))]]["missing_log"] = 0.14
    return prof


def _transcript(rng, mission: Mission, grid: dict, agent: str, labels: dict) -> str:
    bank = PHRASES[mission.metier]
    first = agent.split("-", 1)[1]
    issue, issue_short, detail = ISSUES[int(rng.integers(len(ISSUES)))]
    def say(cid):
        good, bad = bank[cid]
        pool = good if labels[cid] else bad
        if not pool:
            return None
        return str(rng.choice(pool)).format(agent=first, brand=brand(mission), issue_short=issue_short)
    lines = []
    def add(who, text):
        if text:
            lines.append(f"{who} : {text}")
    add("Conseiller", say("accueil"))
    if mission.metier == "service_client":
        add("Client", issue)
        add("Conseiller", say("identification"))
        if labels["identification"]:
            add("Client", "Oui, c'est le 48213, Mme Durand.")
        add("Conseiller", say("decouverte"))
        add("Client", detail)
        add("Conseiller", say("reformulation"))
        add("Client", "Oui, c'est ça.")
        add("Conseiller", say("solution"))
        add("Client", "Très bien, merci.")
        add("Conseiller", say("conclusion"))
    else:
        add("Client", "Oui, bonjour.")
        add("Conseiller", say("decouverte"))
        add("Client", "Je suis propriétaire, une maison de 100 mètres carrés.")
        add("Conseiller", say("argumentation"))
        add("Client", str(rng.choice(OBJECTIONS)))
        add("Conseiller", say("objection"))
        add("Conseiller", say("closing"))
        add("Client", "D'accord.")
        add("Conseiller", say("conclusion"))
    return "\n".join(lines)


def simulate_mission(mission: Mission, out: Path) -> dict:
    grid = load_grid(mission.grid)
    prof = agent_profiles(mission, grid)
    agents = list(prof)
    tz, tz_tel = ZoneInfo(mission.timezone), ZoneInfo(mission.telephony_timezone)
    rng = _rng(mission.mission_id, "calls")
    tel, crm, transcripts = [], [], []
    truth = {"duplicates": 0, "manual": 0, "short_logged": 0, "missing": 0, "missing_by_agent": {},
             "shifted": 0, "days": {}}
    h0, h1 = mission.service_hours
    seq = 0
    for d in range(DAYS):
        day = START + timedelta(days=d)
        factor = 0.55 if day.weekday() >= 5 else 1.0
        n = int(rng.poisson(mission.calls_per_day * factor))
        abandon = 0.05 + 0.04 * rng.random()
        sampled = 0
        for _ in range(n):
            seq += 1
            cid = f"{mission.mission_id[:3].upper()}{seq:06d}"
            start = datetime.combine(day, datetime.min.time(), tz) + timedelta(seconds=float(rng.uniform(h0 * 3600, h1 * 3600 - 60)))
            agent = agents[int(rng.integers(len(agents)))]
            answered = rng.random() > abandon
            short = answered and rng.random() < 0.04
            talk = 0 if not answered else int(rng.integers(2, mission.contract_min_talk_sec)) if short else \
                int(rng.lognormal(np.log(300 if mission.metier == "service_client" else 420), 0.45))
            tel.append({"call_id": cid, "agent": agent if answered else "", "start_utc": start.astimezone(tz_tel).strftime("%Y-%m-%d %H:%M:%S"),
                        "wait_sec": int(rng.integers(5, 120)), "talk_sec": talk, "status": "answered" if answered else "abandoned"})
            if not answered:
                continue
            labels = {c["id"]: bool(rng.random() < prof[agent]["criteria"][c["id"]]) for c in grid["criteria"]}
            if short:
                if rng.random() < 0.5:   # l'appel coupé est quand même saisi
                    logged_at = start + timedelta(seconds=talk + 60)
                    crm.append({"ticket_id": f"T{len(crm) + 1:07d}", "call_id": cid, "agent": agent,
                                "created_local": logged_at.strftime("%Y-%m-%d %H:%M:%S"), "outcome": "appel_coupe"})
                    truth["short_logged"] += 1
                continue
            if rng.random() < prof[agent]["missing_log"]:
                truth["missing"] += 1
                truth["missing_by_agent"][agent] = truth["missing_by_agent"].get(agent, 0) + 1
                continue
            logged_at = start + timedelta(seconds=talk + float(rng.uniform(60, 25 * 60)))
            if logged_at.date() != start.date():
                truth["shifted"] += 1
            if mission.metier == "service_client":
                outcome = "resolu" if (labels["solution"] and rng.random() < 0.93) else str(rng.choice(["escalade", "rappel"]))
            else:
                outcome = "vente" if rng.random() < (0.08 + 0.17 * labels["closing"] * labels["argumentation"]) else "pas_de_vente"
            row = {"ticket_id": f"T{len(crm) + 1:07d}", "call_id": cid, "agent": agent,
                   "created_local": logged_at.strftime("%Y-%m-%d %H:%M:%S"), "outcome": outcome}
            crm.append(row)
            if rng.random() < 0.015:   # double synchronisation
                crm.append({**row, "ticket_id": f"T{len(crm) + 1:07d}"})
                truth["duplicates"] += 1
            if sampled < 8 and rng.random() < 0.08:
                sampled += 1
                transcripts.append({"call_id": cid, "agent": agent, "date": day.isoformat(), "labels": labels,
                                    "transcript": _transcript(rng, mission, grid, agent, labels)})
        for _ in range(int(rng.poisson(2))):   # e-mails ou relances saisis à la main, sans appel
            t = datetime.combine(day, datetime.min.time()) + timedelta(hours=float(rng.uniform(h0, min(h1, 23))))
            crm.append({"ticket_id": f"T{len(crm) + 1:07d}", "call_id": "", "agent": agents[int(rng.integers(len(agents)))],
                        "created_local": t.strftime("%Y-%m-%d %H:%M:%S"), "outcome": "saisie_manuelle"})
            truth["manual"] += 1
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(tel).to_csv(out / "telephony.csv", index=False)
    pd.DataFrame(crm).to_csv(out / "crm.csv", index=False)
    with open(out / "transcripts.jsonl", "w", encoding="utf-8") as f:
        for t in transcripts:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    # Journal d'usage : combien de fois le Team Leader ouvre son rapport quotidien.
    open_rate = {"maison-ilona-sav": 0.93, "volta-energie-vente": 0.8}.get(mission.mission_id, 0.25)
    urng = _rng(mission.mission_id, "usage")
    usage = [{"date": (START + timedelta(days=d)).isoformat(), "user": mission.team_leader, "event": "rapport_ouvert"}
             for d in range(DAYS) if urng.random() < open_rate]
    pd.DataFrame(usage, columns=["date", "user", "event"]).to_csv(out / "usage.csv", index=False)
    truth["profiles"] = prof
    (out / "truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8")
    return truth


def simulate_all(data: Path = ROOT / "data") -> dict:
    return {mid: simulate_mission(m, data / mid) for mid, m in load_missions().items()}


if __name__ == "__main__":
    for mid, t in simulate_all().items():
        print(mid, {k: v for k, v in t.items() if k not in ("profiles", "days", "missing_by_agent")})
