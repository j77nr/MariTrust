"""Agrégation des critères, synergie et orientation du score."""

from scoring.constants import (
    SCORE_MAXIMUM,
    SEUIL_NIVEAU_ELEVE_MAX,
    SEUIL_NIVEAU_FAIBLE_MAX,
    SEUIL_NIVEAU_MODERE_MAX,
)


POINTS_SYNERGIE_DESCRIPTION_DGX = 10


def calculer_synergie_description_dgx(conteneurs_description, conteneurs_dgx):
    """Retourne S1 uniquement pour des anomalies sur le même conteneur."""
    communs = sorted(set(conteneurs_description) & set(conteneurs_dgx))
    if not communs:
        return []
    return [
        {
            "code": "S1_DESCRIPTION_DGX_MEME_CONTENEUR",
            "points": POINTS_SYNERGIE_DESCRIPTION_DGX,
            "details": "Description insuffisante et déclaration DGX sur le même conteneur.",
            "conteneurs": communs,
        }
    ]


def plafonner_score(total_brut):
    """Plafonne le score, y compris lorsqu'une synergie porte le total à 110."""
    return min(total_brut, SCORE_MAXIMUM), total_brut > SCORE_MAXIMUM


def orienter_score(score):
    """Transforme un score en orientation non décisionnelle à quatre voies."""
    if score is None:
        return {
            "niveau": "non_calculable",
            "couleur": None,
            "voie": None,
            "actions_recommandees": [],
        }
    if score <= SEUIL_NIVEAU_FAIBLE_MAX:
        return {
            "niveau": "faible",
            "couleur": "vert",
            "voie": "verte",
            "actions_recommandees": [
                "Traitement normal recommandé ; aucune mesure renforcée déduite du score."
            ],
        }
    if score <= SEUIL_NIVEAU_MODERE_MAX:
        return {
            "niveau": "modere",
            "couleur": "jaune",
            "voie": "jaune",
            "actions_recommandees": ["Contrôle documentaire ciblé recommandé."],
        }
    if score <= SEUIL_NIVEAU_ELEVE_MAX:
        return {
            "niveau": "eleve",
            "couleur": "orange",
            "voie": "orange",
            "actions_recommandees": [
                "Examen renforcé recommandé avant la poursuite du traitement."
            ],
        }
    return {
        "niveau": "critique",
        "couleur": "rouge",
        "voie": "rouge",
        "actions_recommandees": [
            "Priorisation d'un examen approfondi recommandée."
        ],
    }
