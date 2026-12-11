"""Règle POIDS_EXCESSIF appliquée à l'échelle d'un connaissement.

Un seul conteneur qui dépasse sa masse brute maximale ISO active le critère et
attribue 20 points au connaissement. Les points ne se cumulent donc pas par
conteneur. Les conteneurs sans masse, code ISO ou limite connue restent
explicitement non évaluables dans le détail ; ils ne constituent jamais un
contrôle favorable.
"""

from decimal import Decimal, InvalidOperation


POINTS_POIDS_EXCESSIF = 20


def evaluer_poids_excessif(conteneurs, limites_iso):
    """Évalue les masses brutes déclarées par rapport aux limites ISO.

    Cette fonction est volontairement pure : ``conteneurs`` peut contenir des
    objets Django ou tout objet exposant ``numero``, ``code_iso`` et
    ``poids_brut_kg``. ``limites_iso`` associe un code ISO à son poids brut
    maximal, en kilogrammes.
    """
    depassements = []
    non_evaluables = []
    controles_valides = 0

    for conteneur in conteneurs:
        numero = getattr(conteneur, "numero", "sans numéro") or "sans numéro"
        code_iso = (getattr(conteneur, "code_iso", "") or "").strip().upper()
        poids_brut = _decimal(getattr(conteneur, "poids_brut_kg", None))
        poids_max = _decimal(limites_iso.get(code_iso)) if code_iso else None

        if not code_iso:
            non_evaluables.append(f"{numero} : code ISO absent")
            continue
        if poids_brut is None:
            non_evaluables.append(f"{numero} ({code_iso}) : poids brut absent")
            continue
        if poids_max is None:
            non_evaluables.append(f"{numero} ({code_iso}) : limite ISO absente")
            continue

        controles_valides += 1
        if poids_brut > poids_max:
            depassements.append(
                f"{numero} ({code_iso}) : {poids_brut} kg > {poids_max} kg"
            )

    if depassements:
        details = "Poids brut supérieur à la limite ISO : " + "; ".join(depassements)
        if non_evaluables:
            details += ". Non évaluables : " + "; ".join(non_evaluables)
        return {"actif": True, "points": POINTS_POIDS_EXCESSIF, "details": details}

    if not controles_valides:
        motif = "; ".join(non_evaluables) or "aucun conteneur à évaluer"
        return {"actif": False, "points": 0, "details": f"Non évaluable : {motif}."}

    details = "Aucun dépassement de poids brut ISO détecté."
    if non_evaluables:
        details += " Évaluation partielle ; non évaluables : " + "; ".join(non_evaluables)
    return {"actif": False, "points": 0, "details": details}


def _decimal(value):
    """Convertit une valeur numérique sans transformer une donnée invalide en zéro."""
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
