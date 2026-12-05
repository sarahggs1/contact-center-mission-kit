# contact-center-mission-kit

Un kit réutilisable pour piloter des missions de centre de contact externalisé : une seule base de code, une configuration par mission.

Pour chaque mission, il produit :
- les KPIs ;
- une réconciliation CRM / téléphonie qui explique chaque écart ;
- une analyse qualité des appels ;
- une to-do générée automatiquement ;
- des rapports pour le Team Leader et le comité de production.

Un serveur MCP en lecture seule permet aussi d'interroger tout cela depuis Claude.

> **Données simulées.** Les trois clients (Maison Ilona, Volta Énergie, Mutuelle Horizon) sont fictifs. Les données sont générées par `missionkit/simulate.py`, avec des anomalies injectées volontairement. Le but est de montrer la méthode et l'outillage, pas des résultats réels.

## Le problème

Sur une mission, le CRM du client, la téléphonie et les grilles d'écoute ne donnent jamais le même chiffre. Le Team Leader passe du temps à refaire des exports Excel, et personne ne sait vraiment d'où vient l'écart avec le volume facturé. À chaque nouvelle mission, on recommence tout depuis zéro.

## Ce que fait le kit

| Brique | Fichier | Rôle |
|---|---|---|
| Configuration | `missions/*.json`, `grids/*.json` | Ce qui change d'une mission à l'autre : métier, objectifs KPI, seuil contractuel, horaires, fuseau, grille d'écoute. La configuration est validée au chargement : par exemple, un taux de résolution est refusé sur une mission de vente. |
| Réconciliation | `missionkit/reconcile.py` | Une cascade qui part des fiches CRM pour arriver aux appels contractuels. L'écart non expliqué est affiché, jamais masqué. |
| KPIs | `missionkit/kpis.py` | Taux de décroché, durée moyenne de traitement (DMT), résolution ou conversion, note qualité. Les KPIs sont calculés sur le jour local, après déduplication. |
| Qualité des appels | `missionkit/call_analysis.py` | Une baseline par mots-clés, et un évaluateur Claude à sortie structurée. Chaque preuve citée par Claude est vérifiée dans la transcription. |
| To-do | `missionkit/todo.py` | Chaque action indique son destinataire et le chiffre qui la justifie. |
| Rapports | `missionkit/report.py` | Rapport quotidien, comité de production hebdomadaire (Markdown) et tableau de bord HTML autonome. Le gabarit est le même pour toutes les missions. |
| MCP | `missionkit/server.py` | Six outils en lecture seule : `list_missions`, `mission_kpis`, `reconcile_crm_telephony`, `call_quality`, `todo`, `get_daily_report`. |

Ajouter une mission revient à écrire un fichier JSON. Le code ne change pas.

## Résultats sur les données simulées (14 jours, 3 missions)

### Réconciliation

La cascade retrouve exactement les anomalies injectées sur les trois missions, sans aucun écart non expliqué. C'est vérifié par les tests. Exemple pour Volta Énergie :

| Étape | Appels |
|---|---|
| Fiches dans le CRM | 2 368 |
| Doublons CRM | −34 |
| Saisies manuelles sans appel | −19 |
| Appels coupés sous le seuil contractuel mais saisis | −48 |
| Fiches datées d'un autre jour (saisie après minuit) | +2 |
| Appels traités mais jamais saisis | +74 |
| **Appels contractuels (téléphonie)** | **2 343** |

Les appels non saisis ne sont pas répartis au hasard : un conseiller par mission concentre l'essentiel (40 sur 64 chez Mutuelle Horizon). Cela devient une action de la to-do, pas seulement un chiffre.

La téléphonie horodate en UTC, alors que le contrat se compte en jour local. Un rapport groupé par jour UTC attribuerait à la veille les appels passés entre minuit et 1 h (heure d'hiver). Sur ces données, aucun appel ne tombe dans ce créneau. Le cas est quand même couvert par un test.

### To-do générée (Mutuelle Horizon, extrait)

- **Comprendre pourquoi TL-Sophie n'utilise pas son rapport** : il a été ouvert 3 jours sur 14. Un outil qui n'est pas utilisé ne sert à rien. C'est la première question à se poser avant d'en ajouter d'autres.
- **Coaching de MUT-Inès sur la reformulation** : critère respecté sur 29 % de ses 24 appels évalués.
- **Rappeler à MUT-Chloé de saisir ses appels dans le CRM** : 40 appels traités sans fiche.

Le coaching n'est proposé qu'à partir de 5 appels évalués. Sur moins d'appels, le chiffre n'est pas assez solide.

### Analyse qualité : baseline par mots-clés

Accord avec les grilles remplies par les superviseurs, sur 93 à 111 appels évalués par mission :

| Mission | Exactitude par critère | Rappel |
|---|---|---|
| Maison Ilona (SAV) | 0,67 à 1,00 | 0,65 à 1,00 |
| Mutuelle Horizon (SAV) | 0,66 à 1,00 | 0,60 à 1,00 |
| Volta Énergie (vente) | 0,60 à 0,71 | 0,55 à 0,65 |

Les mots-clés ratent les formulations implicites : un conseiller peut reformuler sans jamais dire « si je comprends bien ». C'est pour ces cas que l'évaluateur Claude est prévu.

## L'évaluateur Claude

`ClaudeScorer` appelle `claude-opus-5-5` avec :
- une sortie JSON imposée par un schéma strict (un enum des critères de la grille) ;
- la réflexion adaptative ;
- un effort `low` par défaut.

Les garde-fous sont dans le code, pas seulement dans le prompt :
- chaque critère doit apparaître exactement une fois, sinon une erreur est levée ;
- une preuve citée qui n'apparaît pas mot pour mot dans les phrases du conseiller marque l'appel « à réécouter », au lieu de le compter comme respecté ;
- un refus ou une réponse tronquée lève une erreur explicite ;
- la consommation de tokens est suivie par appel, pour pouvoir chiffrer le coût par mission.

**Ce qui n'est pas mesuré ici :** je n'ai pas fait tourner l'évaluateur sur le jeu complet, faute de clé API dans cet environnement. Il est testé avec un faux client, qui vérifie les paramètres de la requête, la vérification des preuves, les critères manquants et les refus. La mesure de son accord avec les superviseurs, à comparer à la baseline ci-dessus, reste à faire. Il faudrait aussi la refaire sur de vraies transcriptions, plus bruitées que des données simulées.

## Lancer

```bash
pip install -r requirements.txt
python -m missionkit            # simule les données, écrit les rapports, mesure la baseline
python -m pytest -q             # 23 tests
python -m missionkit.server     # serveur MCP (stdio)
```

Configuration MCP pour Claude Desktop ou Claude Code :

```json
{"mcpServers": {"mission-kit": {"command": "python", "args": ["-m", "missionkit.server"], "cwd": "/chemin/vers/contact-center-mission-kit"}}}
```

Les rapports générés sont dans `reports/<mission>/` : rapport quotidien, comité hebdomadaire et `tableau_de_bord.html`.

## Limites

- Les données sont simulées. Les vrais exports CRM ont des colonnes, des statuts et des identifiants d'appel propres à chaque outil. Il faudra un adaptateur par source.
- La note qualité vient des grilles des superviseurs. Seule une petite partie des appels est évaluée, donc les taux par conseiller restent indicatifs.
- Les seuils de la to-do (5 appels, 50 %, 10 appels non saisis) sont des choix raisonnables, mais ils devraient être validés avec les Team Leaders.
