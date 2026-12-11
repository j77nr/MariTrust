"""Règle INCOHERENCE_MASSES, indépendante de l'ORM."""

from decimal import Decimal


POINTS_INCOHERENCE_MASSES = 10
TOLERANCE_MASSES_KG = Decimal("500")


def evaluer_incoherence_masses(conteneurs, lignes_marchandise, tolerance_kg=TOLERANCE_MASSES_KG):
    """Compare, par conteneur, brut et tare + somme de tous les poids nets.

    La tolérance de 500 kg est inclusive : seul un écart strictement supérieur
    déclenche la règle. Si une masse indispensable manque, l'absence d'anomalie
    ne peut pas être interprétée comme un contrôle favorable.
    """
    lignes_par_conteneur = {}
    for ligne in lignes_marchandise:
        lignes_par_conteneur.setdefault(str(ligne.conteneur_id), []).append(ligne)

    anomalies = []
    incomplets = []
    for conteneur in conteneurs:
        identifiant = str(conteneur.pk)
        numero = conteneur.numero or identifiant
        lignes = lignes_par_conteneur.get(identifiant, [])
        if conteneur.poids_brut_kg is None or conteneur.tare_kg is None:
            incomplets.append(f"{numero} : masse brute ou tare absente")
            continue
        if not lignes:
            incomplets.append(f"{numero} : aucune ligne de marchandise rattachée")
            continue
        if any(ligne.poids_net_kg is None for ligne in lignes):
            incomplets.append(f"{numero} : poids net absent")
            continue

        poids_net_total = sum((ligne.poids_net_kg for ligne in lignes), Decimal("0"))
        ecart = abs(conteneur.poids_brut_kg - (conteneur.tare_kg + poids_net_total))
        if ecart > tolerance_kg:
            anomalies.append(f"{numero} : écart de {ecart} kg")

    if anomalies:
        suffixe = f" Données incomplètes : {'; '.join(incomplets)}." if incomplets else ""
        return {
            "actif": True,
            "points": POINTS_INCOHERENCE_MASSES,
            "details": f"Incohérence de masses détectée : {'; '.join(anomalies)}.{suffixe}",
        }
    if incomplets:
        return {
            "actif": False,
            "points": 0,
            "details": f"Non évaluable : {'; '.join(incomplets)}.",
        }
    return {
        "actif": False,
        "points": 0,
        "details": f"Masses cohérentes avec une tolérance de {tolerance_kg} kg.",
    }
