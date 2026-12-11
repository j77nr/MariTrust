"""Règle DESCRIPTION_INSUFFISANTE appliquée aux lignes d'un connaissement.

Une ligne déclenche le critère si son texte restant, après retrait des formules
standard, contient au plus le seuil configuré ou un terme du référentiel des
descriptions vagues. Le score est attribué une seule fois par connaissement,
même si plusieurs lignes sont concernées.
"""

import re
import unicodedata


POINTS_DESCRIPTION_INSUFFISANTE = 10


def evaluer_description_insuffisante(
    lignes_marchandise,
    mots_clefs_vagues,
    formules_standard,
    seuil_longueur,
    mots_precis_courts=(),
):
    """Évalue les descriptions, sans dépendre de l'ORM.

    ``lignes_marchandise`` accepte des objets exposant ``position`` et
    ``description``. Tous les paramètres de calibration viennent du
    référentiel versionné : aucune formule ni seuil n'est codé en dur.
    """
    lignes = list(lignes_marchandise)
    if not lignes:
        return {
            "actif": False,
            "points": 0,
            "details": "Non évaluable : aucune ligne de marchandise à contrôler.",
            "causes": {"longueur": False, "mot_vague": False, "absence_ligne": True},
        }

    expressions = _expressions(mots_clefs_vagues)
    formules = _formules(formules_standard)
    mots_precis = {_normaliser(mot) for mot in mots_precis_courts if _normaliser(mot)}
    insuffisances = []
    causes = {"longueur": False, "mot_vague": False, "absence_ligne": False}
    formule_seule = False

    for index, ligne in enumerate(lignes, start=1):
        position = getattr(ligne, "position", None) or index
        description_brute = _normaliser(getattr(ligne, "description", ""))
        description = _retirer_formules(description_brute, formules)
        motifs = []

        # Une formule seule (p. ex. STC) n'est pas une désignation de
        # marchandise et ne doit pas artificiellement produire une alerte de
        # longueur. Une description réellement vide, elle, reste insuffisante.
        if description_brute and not description:
            formule_seule = True
            continue

        if len(description) <= seuil_longueur and description not in mots_precis:
            motifs.append(f"description trop courte ({len(description)} caractères)")
            causes["longueur"] = True

        mots_detectes = [mot for mot, expression in expressions if expression.search(description)]
        if mots_detectes:
            motifs.append("mot-clé vague : " + ", ".join(mots_detectes))
            causes["mot_vague"] = True

        if motifs:
            insuffisances.append(f"ligne {position} — " + "; ".join(motifs))

    if insuffisances:
        return {
            "actif": True,
            "points": POINTS_DESCRIPTION_INSUFFISANTE,
            "details": "Description insuffisante : " + " | ".join(insuffisances),
            "causes": causes,
        }

    details = "Descriptions suffisamment détaillées ; aucun mot-clé vague détecté."
    if formule_seule:
        details += " Des formules standard seules ont été retirées avant l'analyse."
    return {
        "actif": False,
        "points": 0,
        "details": details,
        "causes": causes,
    }


def _expressions(mots_clefs_vagues):
    expressions = []
    for mot in mots_clefs_vagues:
        normalise = _normaliser(mot)
        if not normalise:
            continue
        # Les séparateurs d'une expression restent souples, mais ses extrémités
        # doivent correspondre à des limites de mot pour éviter les faux positifs.
        motif = r"(?<!\w)" + r"\s+".join(map(re.escape, normalise.split())) + r"(?!\w)"
        expressions.append((normalise, re.compile(motif)))
    return expressions


def _formules(formules_standard):
    return [re.compile(expression, flags=re.IGNORECASE) for expression in formules_standard]


def _retirer_formules(texte, formules):
    for formule in formules:
        texte = formule.sub(" ", texte)
    return " ".join(texte.split())


def _normaliser(texte):
    texte = "" if texte is None else str(texte)
    texte = unicodedata.normalize("NFKD", texte)
    texte = "".join(caractere for caractere in texte if not unicodedata.combining(caractere))
    return " ".join(texte.casefold().split())
