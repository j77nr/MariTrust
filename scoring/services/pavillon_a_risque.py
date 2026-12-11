"""Règle PAVILLON_A_RISQUE, indépendante de l'ORM."""


POINTS_PAR_STATUT = {
    "WHITE": 0,
    "GREY": 10,
    "BLACK": 20,
}
LIBELLES_STATUT = {
    "WHITE": "liste blanche",
    "GREY": "liste grise",
    "BLACK": "liste noire",
}


def evaluer_pavillon_a_risque(code_pavillon, statuts_pavillons):
    """Évalue un code Alpha-2 au regard de la liste Paris MoU en vigueur.

    La liste blanche ne produit pas de point. Les listes grise et noire
    déclenchent respectivement 10 et 20 points. Un code absent ou non présent
    dans le référentiel ne conclut jamais à une situation favorable.
    """
    code = (code_pavillon or "").strip().upper()
    if not code:
        return {
            "actif": False,
            "points": 0,
            "details": "Non évaluable : code pavillon absent.",
        }

    statut = statuts_pavillons.get(code)
    if statut is None:
        return {
            "actif": False,
            "points": 0,
            "details": f"Non évaluable : pavillon {code} absent du référentiel Paris MoU.",
        }

    statut = statut.strip().upper()
    if statut not in POINTS_PAR_STATUT:
        return {
            "actif": False,
            "points": 0,
            "details": f"Non évaluable : statut Paris MoU inconnu pour le pavillon {code}.",
        }

    libelle = LIBELLES_STATUT[statut]
    points = POINTS_PAR_STATUT[statut]
    return {
        "actif": points > 0,
        "points": points,
        "details": f"Pavillon {code} classé en {libelle} Paris MoU.",
    }
