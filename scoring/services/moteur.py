"""Moteur extensible d'évaluation des connaissements importés."""

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from declarations.models import (
    Connaissement,
    MarchandiseDangereuse,
    PartieManifeste,
)
from scoring.services.agregation import (
    calculer_synergie_description_dgx,
    orienter_score,
    plafonner_score,
)
from scoring.services.alertes import creer_alerte_si_necessaire
from scoring.models import (
    Critere,
    EvaluationBL,
    ReferentielMotsClefsVagues,
    ReferentielDelaisDouaniers,
    ReferentielPavillonsMou,
    ReferentielPoidsIso,
    ReferentielReglesDescription,
    ResultatCritere,
)
from scoring.services.description_insuffisante import evaluer_description_insuffisante
from scoring.services.declaration_tardive import evaluer_declaration_tardive
from scoring.services.marchandise_sensible import evaluer_marchandise_sensible
from scoring.services.acteur_opaque import evaluer_acteur_opaque
from scoring.services.incoherence_masses import evaluer_incoherence_masses
from scoring.services.pavillon_a_risque import evaluer_pavillon_a_risque
from scoring.services.poids_excessif import evaluer_poids_excessif

logger = logging.getLogger(__name__)

VERSION_MOTEUR = "1.1"


class EtatRegle:
    DECLENCHE = ResultatCritere.Etat.DECLENCHE
    NON_DECLENCHE = ResultatCritere.Etat.NON_DECLENCHE
    NON_EVALUABLE = ResultatCritere.Etat.NON_EVALUABLE
    NON_APPLICABLE = ResultatCritere.Etat.NON_APPLICABLE


@dataclass(frozen=True)
class ResultatRegle:
    etat: str
    motif: str = ""
    variables: dict[str, Any] = field(default_factory=dict)
    objets_concernes: tuple[dict[str, Any], ...] = ()
    reference_nom: str = ""
    reference_version: str = ""

    def __post_init__(self):
        if self.etat not in (
            EtatRegle.DECLENCHE,
            EtatRegle.NON_DECLENCHE,
            EtatRegle.NON_EVALUABLE,
            EtatRegle.NON_APPLICABLE,
        ):
            raise ValueError(f"État de règle inconnu : {self.etat}")
        if self.etat in (EtatRegle.NON_EVALUABLE, EtatRegle.NON_APPLICABLE) and not self.motif:
            raise ValueError(f"Un motif est obligatoire pour l'état {self.etat}.")


@dataclass(frozen=True)
class ContexteRegle:
    bl: Connaissement
    conteneurs: tuple[Any, ...]
    lignes_marchandise: tuple[Any, ...]
    limites_iso: dict[str, int]
    versions_iso: dict[str, str]
    mots_clefs_vagues: tuple[str, ...]
    versions_mots_clefs: tuple[str, ...]
    formules_standard: tuple[str, ...]
    seuil_longueur_description: int | None
    mots_precis_courts: tuple[str, ...]
    version_regles_description: str
    date_transmission: Any
    eta: Any
    delais_douaniers: dict[str, int]
    versions_delais: dict[str, str]
    code_pavillon: str
    statuts_pavillons: dict[str, str]
    versions_pavillons: dict[str, str]
    declarations_dgx: tuple[Any, ...]
    parties: tuple[Any, ...]
    date_reference: date


def _evaluer_poids_excessif(contexte: ContexteRegle) -> ResultatRegle:
    if not contexte.conteneurs:
        return ResultatRegle(
            etat=EtatRegle.NON_APPLICABLE,
            motif="aucun conteneur associé",
        )

    resultat = evaluer_poids_excessif(contexte.conteneurs, contexte.limites_iso)
    details = resultat["details"]
    objets = tuple(
        {
            "type": "conteneur",
            "identifiant": conteneur.numero,
            "id": str(conteneur.pk),
            "valeur_observee": (
                str(conteneur.poids_brut_kg)
                if conteneur.poids_brut_kg is not None
                else None
            ),
            "champ_xml": "equipement-mani@poids",
        }
        for conteneur in contexte.conteneurs
    )
    versions = sorted(
        {
            contexte.versions_iso[conteneur.code_iso.strip().upper()]
            for conteneur in contexte.conteneurs
            if conteneur.code_iso.strip().upper() in contexte.versions_iso
        }
    )
    reference_version = ", ".join(versions)

    if resultat["actif"]:
        etat = EtatRegle.DECLENCHE
        motif = ""
    elif details.startswith("Non évaluable :"):
        etat = EtatRegle.NON_EVALUABLE
        motif = details.removeprefix("Non évaluable : ").rstrip(".")
    else:
        etat = EtatRegle.NON_DECLENCHE
        motif = ""

    return ResultatRegle(
        etat=etat,
        motif=motif,
        variables={"details": details, "nombre_conteneurs": len(contexte.conteneurs)},
        objets_concernes=objets,
        reference_nom="ReferentielPoidsIso" if versions else "",
        reference_version=reference_version,
    )


def _evaluer_description_insuffisante(contexte: ContexteRegle) -> ResultatRegle:
    """Adapte la règle pure au format persistant du moteur."""
    if contexte.seuil_longueur_description is None:
        return ResultatRegle(
            etat=EtatRegle.NON_EVALUABLE,
            motif="référentiel de calibration des descriptions absent",
        )
    if not contexte.versions_mots_clefs:
        return ResultatRegle(
            etat=EtatRegle.NON_EVALUABLE,
            motif="référentiel des mots clefs vagues absent",
        )
    resultat = evaluer_description_insuffisante(
        contexte.lignes_marchandise,
        contexte.mots_clefs_vagues,
        contexte.formules_standard,
        contexte.seuil_longueur_description,
        contexte.mots_precis_courts,
    )
    details = resultat["details"]
    objets = tuple(
        {
            "type": "ligne_marchandise",
            "identifiant": str(ligne.position),
            "id": str(ligne.pk),
            "valeur_observee": ligne.description,
            "champ_xml": "lmarchandise-mani/description",
        }
        for ligne in contexte.lignes_marchandise
    )

    if resultat["actif"]:
        etat = EtatRegle.DECLENCHE
        motif = ""
    elif details.startswith("Non évaluable :"):
        etat = EtatRegle.NON_EVALUABLE
        motif = details.removeprefix("Non évaluable : ").rstrip(".")
    else:
        etat = EtatRegle.NON_DECLENCHE
        motif = ""

    return ResultatRegle(
        etat=etat,
        motif=motif,
        variables={
            "details": details,
            "nombre_lignes": len(contexte.lignes_marchandise),
            "causes": resultat["causes"],
        },
        objets_concernes=objets,
        reference_nom="ReferentielMotsClefsVagues + ReferentielReglesDescription",
        reference_version=", ".join(
            (*contexte.versions_mots_clefs, contexte.version_regles_description)
        ),
    )


def _conteneurs_description_insuffisante(contexte: ContexteRegle):
    """Identifie les conteneurs dont une ligne a réellement déclenché la règle."""
    conteneurs = set()
    for ligne in contexte.lignes_marchandise:
        if ligne.conteneur_id is None:
            continue
        resultat = evaluer_description_insuffisante(
            (ligne,),
            contexte.mots_clefs_vagues,
            contexte.formules_standard,
            contexte.seuil_longueur_description,
            contexte.mots_precis_courts,
        )
        if resultat["actif"]:
            conteneurs.add(str(ligne.conteneur_id))
    return conteneurs


def _conteneurs_dgx(contexte: ContexteRegle):
    """Identifie les conteneurs portant une déclaration DGX."""
    conteneurs = set()
    for dgx in contexte.declarations_dgx:
        conteneur_id = dgx.conteneur_id
        if conteneur_id is None and dgx.ligne_marchandise is not None:
            conteneur_id = dgx.ligne_marchandise.conteneur_id
        if conteneur_id is not None:
            conteneurs.add(str(conteneur_id))
    return conteneurs


def _evaluer_declaration_tardive(contexte: ContexteRegle) -> ResultatRegle:
    if contexte.conteneurs:
        code_transport = "MARITIME_CONTAINER"
    elif contexte.lignes_marchandise:
        code_transport = "MARITIME_BREAKBULK"
    else:
        return ResultatRegle(
            etat=EtatRegle.NON_APPLICABLE,
            motif="type de transport indéterminable",
        )

    resultat = evaluer_declaration_tardive(
        contexte.date_transmission,
        contexte.eta,
        contexte.delais_douaniers.get(code_transport),
    )
    details = resultat["details"]
    if resultat["actif"]:
        etat = EtatRegle.DECLENCHE
        motif = ""
    elif details.startswith("Non évaluable :"):
        etat = EtatRegle.NON_EVALUABLE
        motif = details.removeprefix("Non évaluable : ").rstrip(".")
    else:
        etat = EtatRegle.NON_DECLENCHE
        motif = ""

    return ResultatRegle(
        etat=etat,
        motif=motif,
        variables={"details": details, "code_transport": code_transport},
        reference_nom="ReferentielDelaisDouaniers" if code_transport in contexte.versions_delais else "",
        reference_version=contexte.versions_delais.get(code_transport, ""),
    )


def _evaluer_pavillon_a_risque(contexte: ContexteRegle) -> ResultatRegle:
    resultat = evaluer_pavillon_a_risque(
        contexte.code_pavillon,
        contexte.statuts_pavillons,
    )
    details = resultat["details"]
    code = (contexte.code_pavillon or "").strip().upper()
    if resultat["actif"]:
        etat = EtatRegle.DECLENCHE
        motif = ""
    elif details.startswith("Non évaluable :"):
        etat = EtatRegle.NON_EVALUABLE
        motif = details.removeprefix("Non évaluable : ").rstrip(".")
    else:
        etat = EtatRegle.NON_DECLENCHE
        motif = ""

    navire = contexte.bl.avis_prealable.navire
    objets = ()
    if navire is not None:
        objets = (
            {
                "type": "navire",
                "identifiant": str(navire.pk),
                "id": str(navire.pk),
                "valeur_observee": code or None,
                "champ_xml": "moyen-transport-mani@pav",
            },
        )

    return ResultatRegle(
        etat=etat,
        motif=motif,
        variables={"details": details, "code_pavillon": code or None},
        objets_concernes=objets,
        reference_nom="ReferentielPavillonsMou" if code in contexte.versions_pavillons else "",
        reference_version=contexte.versions_pavillons.get(code, ""),
    )


def _evaluer_marchandise_sensible(contexte: ContexteRegle) -> ResultatRegle:
    if not contexte.conteneurs and not contexte.lignes_marchandise:
        return ResultatRegle(
            etat=EtatRegle.NON_APPLICABLE,
            motif="aucune marchandise exploitable",
        )

    resultat = evaluer_marchandise_sensible(contexte.declarations_dgx)
    details = resultat["details"]
    if resultat["actif"]:
        etat = EtatRegle.DECLENCHE
        motif = ""
    elif details.startswith("Non évaluable :"):
        etat = EtatRegle.NON_EVALUABLE
        motif = details.removeprefix("Non évaluable : ").rstrip(".")
    else:
        etat = EtatRegle.NON_DECLENCHE
        motif = ""

    objets = tuple(
        {
            "type": "declaration_dgx",
            "identifiant": str(dgx.pk),
            "id": str(dgx.pk),
            "valeur_observee": {
                "classe": dgx.classe or None,
                "numero_onu": dgx.numero_onu or None,
            },
            "champ_xml": "equipement-mani/dgx-mani",
        }
        for dgx in contexte.declarations_dgx
    )
    return ResultatRegle(
        etat=etat,
        motif=motif,
        variables={"details": details, "nombre_declarations_dgx": len(contexte.declarations_dgx)},
        objets_concernes=objets,
    )


def _evaluer_acteur_opaque(contexte: ContexteRegle) -> ResultatRegle:
    consignataire = next(
        (
            partie
            for partie in contexte.parties
            if partie.role == PartieManifeste.Role.CONSIGNATAIRE
        ),
        None,
    )
    notify_parties = tuple(
        partie
        for partie in contexte.parties
        if partie.role in (PartieManifeste.Role.NOTIFY_1, PartieManifeste.Role.NOTIFY_2)
    )
    resultat = evaluer_acteur_opaque(consignataire, notify_parties)
    details = resultat["details"]
    if resultat["actif"]:
        etat = EtatRegle.DECLENCHE
        motif = ""
    elif details.startswith("Non évaluable :"):
        etat = EtatRegle.NON_EVALUABLE
        motif = details.removeprefix("Non évaluable : ").rstrip(".")
    else:
        etat = EtatRegle.NON_DECLENCHE
        motif = ""

    objets = tuple(
        {
            "type": "partie_manifeste",
            "identifiant": partie.role,
            "id": str(partie.pk),
            "champ_xml": "consignee-mani" if partie == consignataire else "notify-mani",
        }
        for partie in (consignataire, *notify_parties)
        if partie is not None
    )
    return ResultatRegle(
        etat=etat,
        motif=motif,
        variables={
            "details": details,
            "nombre_notify_exploitables": sum(
                1
                for partie in notify_parties
                if partie.nom.strip() or partie.identifiant_source.strip() or partie.adresse
            ),
        },
        objets_concernes=objets,
    )


def _evaluer_incoherence_masses(contexte: ContexteRegle) -> ResultatRegle:
    if not contexte.conteneurs:
        return ResultatRegle(
            etat=EtatRegle.NON_APPLICABLE,
            motif="aucun conteneur associé",
        )

    resultat = evaluer_incoherence_masses(
        contexte.conteneurs,
        contexte.lignes_marchandise,
    )
    details = resultat["details"]
    if resultat["actif"]:
        etat = EtatRegle.DECLENCHE
        motif = ""
    elif details.startswith("Non évaluable :"):
        etat = EtatRegle.NON_EVALUABLE
        motif = details.removeprefix("Non évaluable : ").rstrip(".")
    else:
        etat = EtatRegle.NON_DECLENCHE
        motif = ""

    objets = tuple(
        {
            "type": "conteneur",
            "identifiant": conteneur.numero,
            "id": str(conteneur.pk),
            "valeur_observee": {
                "poids_brut_kg": str(conteneur.poids_brut_kg) if conteneur.poids_brut_kg is not None else None,
                "tare_kg": str(conteneur.tare_kg) if conteneur.tare_kg is not None else None,
            },
            "champ_xml": "equipement-mani@poids,tare + lmarchandise-mani@poidsnet",
        }
        for conteneur in contexte.conteneurs
    )
    return ResultatRegle(
        etat=etat,
        motif=motif,
        variables={"details": details, "nombre_conteneurs": len(contexte.conteneurs)},
        objets_concernes=objets,
    )


REGISTRE_REGLES = {
    "poids_conteneur": _evaluer_poids_excessif,
    "description_insuffisante": _evaluer_description_insuffisante,
    "declaration_tardive": _evaluer_declaration_tardive,
    "pavillon_a_risque": _evaluer_pavillon_a_risque,
    "marchandise_sensible": _evaluer_marchandise_sensible,
    "acteur_opaque": _evaluer_acteur_opaque,
    "incoherence_masses": _evaluer_incoherence_masses,
}


def evaluer_bl(bl: Connaissement, *, emettre_alerte=True) -> EvaluationBL:
    """Évalue un BL et, pour un flux courant, signale ses nouvelles priorités.

    Les recalculs historiques peuvent désactiver ``emettre_alerte`` afin de ne
    pas transformer une maintenance technique en vague d'alertes Agent.
    """
    conteneurs = tuple(bl.conteneurs.all().order_by("pk"))
    lignes_marchandise = tuple(bl.lignes_marchandise.all().order_by("position", "pk"))
    declarations_dgx = tuple(
        MarchandiseDangereuse.objects.filter(
            Q(conteneur__connaissement=bl) | Q(ligne_marchandise__connaissement=bl)
        )
        .select_related("ligne_marchandise__conteneur")
        .distinct()
        .order_by("pk")
    )
    parties = tuple(bl.parties.all().order_by("role", "pk"))
    date_reference = timezone.localdate()
    lignes_iso = ReferentielPoidsIso.objects.filter(
        valid_from__lte=date_reference
    ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=date_reference)).order_by(
        "code_iso", "-valid_from", "source_version"
    )
    limites_iso = {}
    versions_iso = {}
    for ligne in lignes_iso:
        code = ligne.code_iso.strip().upper()
        if code not in limites_iso:
            limites_iso[code] = ligne.poids_max_kg
            versions_iso[code] = ligne.source_version

    lignes_mots_clefs = ReferentielMotsClefsVagues.objects.filter(
        valid_from__lte=date_reference
    ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=date_reference)).order_by(
        "mot_clef", "langue", "-valid_from", "source_version"
    )
    mots_clefs_vagues = []
    versions_mots_clefs = []
    mots_deja_vus = set()
    for ligne in lignes_mots_clefs:
        cle = (ligne.mot_clef.strip().upper(), ligne.langue)
        if cle in mots_deja_vus:
            continue
        mots_deja_vus.add(cle)
        mots_clefs_vagues.append(ligne.mot_clef)
        versions_mots_clefs.append(ligne.source_version)

    regles_description = ReferentielReglesDescription.objects.filter(
        valid_from__lte=date_reference
    ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=date_reference)).order_by(
        "-valid_from", "source_version"
    ).first()

    lignes_delais = ReferentielDelaisDouaniers.objects.filter(
        valid_from__lte=date_reference
    ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=date_reference)).order_by(
        "code_transport", "-valid_from", "source_version"
    )
    delais_douaniers = {}
    versions_delais = {}
    for ligne in lignes_delais:
        if ligne.code_transport not in delais_douaniers:
            delais_douaniers[ligne.code_transport] = ligne.delai_heures
            versions_delais[ligne.code_transport] = ligne.source_version

    lignes_pavillons = ReferentielPavillonsMou.objects.filter(
        valid_from__lte=date_reference
    ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=date_reference)).order_by(
        "code_pavillon", "-valid_from", "-source_version"
    )
    statuts_pavillons = {}
    versions_pavillons = {}
    for ligne in lignes_pavillons:
        code = ligne.code_pavillon.strip().upper()
        if code not in statuts_pavillons:
            statuts_pavillons[code] = ligne.statut_wgb
            versions_pavillons[code] = ligne.source_version

    navire = bl.avis_prealable.navire

    contexte = ContexteRegle(
        bl=bl,
        conteneurs=conteneurs,
        lignes_marchandise=lignes_marchandise,
        limites_iso=limites_iso,
        versions_iso=versions_iso,
        mots_clefs_vagues=tuple(mots_clefs_vagues),
        versions_mots_clefs=tuple(sorted(set(versions_mots_clefs))),
        formules_standard=tuple(regles_description.formules_standard) if regles_description else (),
        seuil_longueur_description=regles_description.seuil_longueur if regles_description else None,
        mots_precis_courts=tuple(regles_description.mots_precis_courts) if regles_description else (),
        version_regles_description=regles_description.source_version if regles_description else "",
        date_transmission=bl.avis_prealable.import_manifest.date_transmission,
        eta=bl.avis_prealable.eta,
        delais_douaniers=delais_douaniers,
        versions_delais=versions_delais,
        code_pavillon=navire.pavillon_actuel if navire is not None else "",
        statuts_pavillons=statuts_pavillons,
        versions_pavillons=versions_pavillons,
        declarations_dgx=declarations_dgx,
        parties=parties,
        date_reference=date_reference,
    )
    criteres = list(Critere.objects.all().order_by("pk"))
    resultat_a_enregistrer = []
    total_points = 0
    nb_evalues = 0
    nb_total = 0
    resultats_par_code = {}

    for critere in criteres:
        if not critere.actif:
            resultat = ResultatRegle(
                etat=EtatRegle.NON_EVALUABLE,
                motif=critere.motif_inactif or "critère inactif",
            )
        else:
            regle = REGISTRE_REGLES.get(critere.code)
            if regle is None:
                resultat = ResultatRegle(
                    etat=EtatRegle.NON_EVALUABLE,
                    motif="règle non implémentée",
                )
            else:
                try:
                    resultat = regle(contexte)
                except Exception:
                    logger.exception(
                        "Erreur lors de l'évaluation du critère %s pour le BL %s",
                        critere.code,
                        bl.pk,
                    )
                    resultat = ResultatRegle(
                        etat=EtatRegle.NON_EVALUABLE,
                        motif="erreur technique",
                    )

        variables_template = dict(resultat.variables)
        # Les règles non applicables peuvent ne pas produire de détail structuré.
        # Un modèle ``{details}`` doit alors afficher leur motif, sans transformer
        # ce cas métier normal en erreur technique.
        variables_template.setdefault("details", resultat.motif)
        try:
            observation = critere.description_template.format_map(variables_template)
        except (KeyError, ValueError, IndexError):
            logger.exception(
                "Template invalide pour le critère %s et le BL %s",
                critere.code,
                bl.pk,
            )
            if resultat.etat in (EtatRegle.DECLENCHE, EtatRegle.NON_DECLENCHE):
                resultat = ResultatRegle(
                    etat=EtatRegle.NON_EVALUABLE,
                    motif="erreur technique",
                    objets_concernes=resultat.objets_concernes,
                    reference_nom=resultat.reference_nom,
                    reference_version=resultat.reference_version,
                )
            observation = ""

        if critere.decisionnel:
            if resultat.etat != EtatRegle.NON_APPLICABLE:
                nb_total += 1
            if resultat.etat in (EtatRegle.DECLENCHE, EtatRegle.NON_DECLENCHE):
                nb_evalues += 1
        points = (
            critere.poids
            if critere.decisionnel and resultat.etat == EtatRegle.DECLENCHE
            else 0
        )
        total_points += points
        resultats_par_code[critere.code] = resultat

        resultat_a_enregistrer.append(
            ResultatCritere(
                critere=critere,
                etat=resultat.etat,
                points=points,
                decisionnel=critere.decisionnel,
                observation=observation,
                motif=resultat.motif,
                details={
                    "variables": resultat.variables,
                    "objets_concernes": list(resultat.objets_concernes),
                },
                reference_nom=resultat.reference_nom,
                reference_version=resultat.reference_version,
            )
        )

    synergies = []
    if (
        resultats_par_code.get("description_insuffisante", ResultatRegle(EtatRegle.NON_EVALUABLE, "absent")).etat
        == EtatRegle.DECLENCHE
        and resultats_par_code.get("marchandise_sensible", ResultatRegle(EtatRegle.NON_EVALUABLE, "absent")).etat
        == EtatRegle.DECLENCHE
    ):
        synergies = calculer_synergie_description_dgx(
            _conteneurs_description_insuffisante(contexte),
            _conteneurs_dgx(contexte),
        )
    total_points += sum(synergie["points"] for synergie in synergies)

    score, plafonne = plafonner_score(total_points) if nb_evalues else (None, False)
    orientation = orienter_score(score)

    with transaction.atomic():
        precedente = (
            EvaluationBL.objects.select_for_update()
            .filter(bl=bl)
            .order_by("-calculee_le", "-pk")
            .first()
        )
        evaluation = EvaluationBL.objects.create(
            bl=bl,
            score=score,
            niveau=orientation["niveau"],
            couleur=orientation["couleur"],
            voie=orientation["voie"],
            actions_recommandees=orientation["actions_recommandees"],
            synergies=synergies,
            nb_evalues=nb_evalues,
            nb_total=nb_total,
            plafonne=plafonne,
            version_moteur=VERSION_MOTEUR,
        )
        for resultat in resultat_a_enregistrer:
            resultat.evaluation = evaluation
        ResultatCritere.objects.bulk_create(resultat_a_enregistrer)
        if emettre_alerte:
            creer_alerte_si_necessaire(evaluation, precedente)
    return evaluation
