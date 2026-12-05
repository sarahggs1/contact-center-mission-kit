"""Analyse d'appels à partir d'une grille d'écoute.

Deux évaluateurs avec la même sortie : une règle par mots-clés (gratuite, transparente, mais qui rate
les formulations indirectes) et Claude avec une sortie JSON imposée par un schéma. Pour chaque
critère jugé respecté, Claude doit citer la phrase du conseiller qui le prouve ; une citation qui
n'existe pas dans la transcription fait passer le critère en « à réécouter » au lieu d'être crue."""

from __future__ import annotations

import json
import re
import unicodedata

MODEL = "claude-opus-5-5"

KEYWORDS = {
    "accueil": [r"\b(service client|bonjour,? \w+ de)\b.*{brand}|{brand},? bonjour"],
    "identification": [r"num[eé]ro client", r"v[eé]rifier votre identit[eé]"],
    "decouverte": [r"qu.est-ce qui vous am[eè]ne", r"pouvez-vous m.expliquer", r"propri[eé]taire ou locataire",
                   r"consommation annuelle"],
    "reformulation": [r"si je comprends bien", r"pour r[eé]sumer"],
    "solution": [r"sous \d+ (heures|jours)", r"rembours\w+ sera"],
    "conclusion": [r"autre chose", r"pour r[eé]capituler"],
    "argumentation": [r"[eé]conomiser", r"la plus adapt[eé]e"],
    "objection": [r"je comprends,? mais", r"sachez que"],
    "closing": [r"souscri(re|ption)"],
}


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.replace("’", "'")
    return re.sub(r"\s+", " ", t).strip()


def agent_lines(transcript: str) -> str:
    return "\n".join(l.split(":", 1)[1].strip() for l in transcript.splitlines() if l.startswith("Conseiller"))


def keyword_score(transcript: str, grid: dict, brand: str) -> dict:
    said = norm(agent_lines(transcript))
    b = re.escape(norm(brand))
    out = {}
    for c in grid["criteria"]:
        pats = [p.replace("{brand}", b) for p in KEYWORDS.get(c["id"], [])]
        out[c["id"]] = {"met": any(re.search(norm(p), said) for p in pats), "evidence": "", "status": "ok"}
    return out


def schema(grid: dict) -> dict:
    ids = [c["id"] for c in grid["criteria"]]
    item = {"type": "object", "additionalProperties": False, "required": ["criterion", "met", "evidence"],
            "properties": {"criterion": {"type": "string", "enum": ids}, "met": {"type": "boolean"},
                           "evidence": {"type": "string", "description": "Phrase exacte du conseiller, vide si le critère n'est pas respecté"}}}
    return {"type": "object", "additionalProperties": False, "required": ["criteria", "summary"],
            "properties": {"criteria": {"type": "array", "items": item},
                           "summary": {"type": "string", "description": "Une phrase de feedback pour le conseiller"}}}


def system_prompt(grid: dict, brand: str) -> str:
    crit = "\n".join(f"- {c['id']} : {c['description']}" for c in grid["criteria"])
    return (f"Tu évalues des appels d'un centre de contact pour la marque {brand}, avec la grille d'écoute suivante :\n{crit}\n\n"
            "Pour chaque critère, indique s'il est respecté. Juge l'intention, pas les mots exacts : une formulation "
            "indirecte compte si elle remplit le critère. Si le critère est respecté, recopie mot pour mot la phrase du "
            "conseiller qui le prouve ; sinon laisse la preuve vide. N'évalue que ce que dit le conseiller.")


def check(result: dict, transcript: str, grid: dict) -> dict:
    """Valide la sortie du modèle : tous les critères une fois, et chaque preuve présente dans la transcription."""
    ids = [c["id"] for c in grid["criteria"]]
    got = {}
    for item in result.get("criteria", []):
        if item["criterion"] in got:
            raise ValueError(f"critère évalué deux fois : {item['criterion']}")
        got[item["criterion"]] = item
    missing = set(ids) - got.keys()
    if missing:
        raise ValueError(f"critères manquants : {sorted(missing)}")
    said = norm(agent_lines(transcript))
    out = {}
    for cid in ids:
        it = got[cid]
        ev = norm(it["evidence"])
        status = "ok" if (not it["met"] or (ev and ev in said)) else "a_reecouter"
        out[cid] = {"met": bool(it["met"]), "evidence": it["evidence"], "status": status}
    return out


class ClaudeScorer:
    def __init__(self, client, grid: dict, brand: str, model: str = MODEL, effort: str = "low"):
        self.client, self.grid, self.brand, self.model, self.effort = client, grid, brand, model, effort
        self.usage = {"input_tokens": 0, "output_tokens": 0, "calls": 0}

    def score(self, transcript: str) -> dict:
        response = self.client.beta.messages.create(
            model=self.model, max_tokens=4000, system=system_prompt(self.grid, self.brand),
            messages=[{"role": "user", "content": f"Transcription :\n{transcript}"}],
            thinking={"type": "adaptive"},
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema(self.grid)}},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        if response.stop_reason == "refusal":
            raise RuntimeError("le modèle a refusé la requête")
        if response.stop_reason == "max_tokens":
            raise RuntimeError("réponse tronquée (max_tokens)")
        self.usage["calls"] += 1
        self.usage["input_tokens"] += response.usage.input_tokens
        self.usage["output_tokens"] += response.usage.output_tokens
        text = next(b.text for b in response.content if b.type == "text")
        return check(json.loads(text), transcript, self.grid)


def weighted_score(scores: dict, grid: dict) -> float:
    w = {c["id"]: c["weight"] for c in grid["criteria"]}
    return sum(w[k] * v["met"] for k, v in scores.items()) / sum(w.values())


def agreement(predictions: list[dict], labels: list[dict], grid: dict) -> dict:
    """Accord avec les annotations, par critère : exactitude, et rappel des critères respectés."""
    out = {}
    for c in grid["criteria"]:
        cid = c["id"]
        pairs = [(p[cid]["met"], l[cid]) for p, l in zip(predictions, labels)]
        tp = sum(p and l for p, l in pairs)
        pos = sum(l for _, l in pairs)
        out[cid] = {"exactitude": sum(p == l for p, l in pairs) / len(pairs), "rappel": tp / pos if pos else None, "n": len(pairs)}
    return out
