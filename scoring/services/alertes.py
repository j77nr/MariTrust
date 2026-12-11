"""Création et diffusion des alertes de priorité destinées aux Agents."""

import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

from scoring.models import AlertePrioritaire, EvaluationBL


logger = logging.getLogger(__name__)
COULEURS_PRIORITAIRES = {
    EvaluationBL.Couleur.ORANGE,
    EvaluationBL.Couleur.ROUGE,
}


def doit_creer_alerte(evaluation, precedente):
    """Détermine si une nouvelle évaluation mérite une alerte Agent.

    Une première entrée dans la priorité est signalée. Une aggravation orange
    vers rouge l'est aussi. Les recalculs inchangés et les régressions ne
    génèrent pas de bruit supplémentaire.
    """

    if evaluation.couleur not in COULEURS_PRIORITAIRES:
        return False
    if precedente is None or precedente.couleur not in COULEURS_PRIORITAIRES:
        return True
    return (
        precedente.couleur == EvaluationBL.Couleur.ORANGE
        and evaluation.couleur == EvaluationBL.Couleur.ROUGE
    )


def creer_alerte_si_necessaire(evaluation, precedente):
    """Persiste puis programme la diffusion après validation SQL."""

    if not doit_creer_alerte(evaluation, precedente):
        return None

    alerte = AlertePrioritaire.objects.create(
        evaluation=evaluation,
        couleur=evaluation.couleur,
    )
    transaction.on_commit(lambda alerte_id=alerte.pk: diffuser_alerte(alerte_id))
    return alerte


def serialiser_alerte(alerte):
    """Construit le strict nécessaire pour l'interface Agent autorisée."""

    evaluation = alerte.evaluation
    return {
        "id": str(alerte.pk),
        "evaluation_id": str(evaluation.pk),
        "bl_id": str(evaluation.bl_id),
        "numero_bl": evaluation.bl.numero_bl,
        "score": evaluation.score,
        "couleur": alerte.couleur,
        "cree_le": alerte.cree_le.isoformat(),
    }


def diffuser_alerte(alerte_id):
    """Diffuse une alerte aux sessions WebSocket des Agents connectés."""

    alerte = (
        AlertePrioritaire.objects.select_related("evaluation__bl")
        .filter(pk=alerte_id)
        .first()
    )
    if alerte is None:
        return

    channel_layer = get_channel_layer()
    if channel_layer is None:
        logger.warning("Aucun canal temps réel disponible pour l'alerte %s", alerte_id)
        return
    async_to_sync(channel_layer.group_send)(
        "alertes_agents",
        {
            "type": "alerte.prioritaire",
            "alerte": serialiser_alerte(alerte),
        },
    )
