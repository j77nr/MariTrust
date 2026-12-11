"""Catalogue métier des critères MariTrust.

Les paramètres définis ici ne servent qu'à initialiser un critère absent. Une
configuration déjà présente en base conserve toujours son poids et son libellé.
"""

from scoring.models import Critere


CATALOGUE_CRITERES_EFFECTIFS = (
    {
        "code": "poids_conteneur",
        "nom": "Poids excessif",
        "categorie": Critere.Categorie.CARGAISON,
        "poids": 20,
        "description": "Poids brut du conteneur supérieur à la limite ISO applicable.",
        "description_template": "{details}",
        "source_reference": "Référentiel des poids ISO versionné",
    },
    {
        "code": "marchandise_sensible",
        "nom": "Marchandise sensible",
        "categorie": Critere.Categorie.CARGAISON,
        "poids": 20,
        "description": "Marchandise identifiée comme sensible par le référentiel applicable.",
    },
    {
        "code": "pavillon_a_risque",
        "nom": "Pavillon à risque",
        "categorie": Critere.Categorie.NAVIRE,
        "poids": 20,
        "description": "Pavillon évalué selon la liste Paris MoU valide.",
    },
    {
        "code": "acteur_opaque",
        "nom": "Acteur opaque",
        "categorie": Critere.Categorie.OPERATEUR,
        "poids": 15,
        "description": "Consignataire opaque sans Notify Party exploitable.",
    },
    {
        "code": "incoherence_masses",
        "nom": "Incohérence des masses",
        "categorie": Critere.Categorie.CARGAISON,
        "poids": 15,
        "description": "Écart anormal entre brut, tare et masse nette.",
    },
    {
        "code": "declaration_tardive",
        "nom": "Délai de transmission avant ETA (provisoire)",
        "categorie": Critere.Categorie.OPERATEUR,
        "poids": 10,
        "actif": True,
        "decisionnel": False,
        "description": (
            "Signal informatif uniquement : la date de transmission ANTASER n'est pas "
            "confirmée comme date de dépôt par le GUCE."
        ),
        "source_reference": "Règle provisoire interne — validation GUCE en attente",
    },
    {
        "code": "description_insuffisante",
        "nom": "Description insuffisante",
        "categorie": Critere.Categorie.CARGAISON,
        "poids": 10,
        "description": "Description courte ou contenant un mot-clé vague du référentiel.",
        "description_template": "{details}",
        "source_reference": "Référentiels des mots clefs et règles de description versionnés",
    },
)

CODES_CRITERES_EFFECTIFS = frozenset(item["code"] for item in CATALOGUE_CRITERES_EFFECTIFS)
