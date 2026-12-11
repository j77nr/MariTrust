"""Règle MARCHANDISE_SENSIBLE, indépendante de l'ORM."""


POINTS_MARCHANDISE_SENSIBLE = 20


def evaluer_marchandise_sensible(declarations_dgx):
    """Déclenche uniquement sur la présence d'une déclaration DGX.

    Aucun mot-clé de description n'est interprété : le projet ne dispose pas
    encore d'un référentiel versionné de marchandises sensibles. Ainsi, des
    termes comme ``FRIPERIE`` ou ``USED CLOTHES`` ne suffisent jamais à
    attribuer des points.
    """
    if declarations_dgx is None:
        return {
            "actif": False,
            "points": 0,
            "details": "Non évaluable : données DGX indisponibles.",
        }
    if not declarations_dgx:
        return {
            "actif": False,
            "points": 0,
            "details": "Aucune déclaration DGX détectée.",
        }

    return {
        "actif": True,
        "points": POINTS_MARCHANDISE_SENSIBLE,
        "details": f"{len(declarations_dgx)} déclaration(s) DGX détectée(s).",
    }
