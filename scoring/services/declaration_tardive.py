"""Règle DECLARATION_TARDIVE, indépendante de l'ORM."""

from datetime import timedelta


POINTS_DECLARATION_TARDIVE = 10


def evaluer_declaration_tardive(date_transmission, eta, delai_heures):
    """Compare la date de transmission disponible à l'échéance réglementaire.

    ``date_transmission`` est l'horodatage porté par ``MessageSet@date``. Il
    est décrit comme date de transmission, et non comme preuve d'un dépôt
    initial lorsqu'un manifeste a été corrigé ultérieurement.
    """
    if date_transmission is None:
        return {
            "actif": False,
            "points": 0,
            "details": "Non évaluable : date de transmission absente.",
        }
    if eta is None:
        return {
            "actif": False,
            "points": 0,
            "details": "Non évaluable : ETA absente.",
        }
    if delai_heures is None:
        return {
            "actif": False,
            "points": 0,
            "details": "Non évaluable : délai réglementaire absent.",
        }

    echeance = eta - timedelta(hours=delai_heures)
    if date_transmission > echeance:
        return {
            "actif": True,
            "points": POINTS_DECLARATION_TARDIVE,
            "details": (
                "Transmission postérieure à l'échéance : "
                f"{date_transmission.isoformat()} > {echeance.isoformat()} "
                f"(ETA - {delai_heures} h)."
            ),
        }
    return {
        "actif": False,
        "points": 0,
        "details": (
            "Transmission dans le délai : "
            f"{date_transmission.isoformat()} ≤ {echeance.isoformat()} "
            f"(ETA - {delai_heures} h)."
        ),
    }
