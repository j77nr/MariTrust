"""Règle ACTEUR_OPAQUE, indépendante de l'ORM."""

import re


POINTS_ACTEUR_OPAQUE = 10
_TO_ORDER = re.compile(r"^TO\s+(?:THE\s+)?ORDER(?:\s+OF\b.*)?$", flags=re.IGNORECASE)


def _texte_normalise(value):
    return " ".join((value or "").split())


def _notify_exploitable(partie):
    """Retourne vrai si une partie contient un élément d'identification utile."""
    return bool(
        _texte_normalise(getattr(partie, "nom", ""))
        or _texte_normalise(getattr(partie, "identifiant_source", ""))
        or any(_texte_normalise(element) for element in (getattr(partie, "adresse", None) or []))
    )


def evaluer_acteur_opaque(consignataire, notify_parties):
    """Évalue un consignataire « TO ORDER » sans Notify Party exploitable.

    ``TO ORDER`` est une modalité commerciale légitime : elle ne devient un
    signal que lorsqu'aucun Notify Party ne permet d'identifier un acteur.
    """
    if consignataire is None:
        return {
            "actif": False,
            "points": 0,
            "details": "Non évaluable : consignataire absent.",
        }

    nom_consignataire = _texte_normalise(getattr(consignataire, "nom", ""))
    if not _TO_ORDER.fullmatch(nom_consignataire):
        return {
            "actif": False,
            "points": 0,
            "details": "Consignataire identifié ou sans modalité TO ORDER.",
        }

    if any(_notify_exploitable(partie) for partie in notify_parties):
        return {
            "actif": False,
            "points": 0,
            "details": "Modalité TO ORDER compensée par un Notify Party exploitable.",
        }

    return {
        "actif": True,
        "points": POINTS_ACTEUR_OPAQUE,
        "details": "Consignataire TO ORDER sans Notify Party exploitable.",
    }
