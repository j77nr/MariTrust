"""Indicateurs descriptifs issus des imports et des dernières évaluations."""

from datetime import datetime, time, timedelta

from collections import defaultdict

from django.db.models import Count, OuterRef, Subquery
from django.db.models.functions import TruncDate
from django.utils import timezone

from declarations.models import ImportManifest
from scoring.models import EvaluationBL


PERIODES_AUTORISEES = (7, 30, 90)
COULEURS = (
    EvaluationBL.Couleur.VERT,
    EvaluationBL.Couleur.JAUNE,
    EvaluationBL.Couleur.ORANGE,
    EvaluationBL.Couleur.ROUGE,
)


def couleur_du_score(score):
    """Retourne la couleur de présentation du score, sans créer de règle métier.

    Cette correspondance reprend uniquement les seuils déjà utilisés par le
    moteur pour que les indicateurs de supervision ne suggèrent pas un niveau
    de risque différent de celui d'un BL.
    """

    if score is None:
        return "neutre"
    if score <= 29:
        return EvaluationBL.Couleur.VERT
    if score <= 49:
        return EvaluationBL.Couleur.JAUNE
    if score <= 74:
        return EvaluationBL.Couleur.ORANGE
    return EvaluationBL.Couleur.ROUGE


def construire_statistiques_operationnelles(jours=30):
    """Retourne des tendances fiables, sans qualifier un port de dangereux.

    Seule la dernière évaluation de chaque BL est retenue. Les indicateurs de
    pavillon et de lieux décrivent des volumes et la part de BL prioritaires ;
    ils ne créent pas de règle supplémentaire dans le moteur de scoring.
    """

    if jours not in PERIODES_AUTORISEES:
        jours = 30

    today = timezone.localdate()
    first_day = today - timedelta(days=jours - 1)
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(first_day, time.min), tz)
    latest = EvaluationBL.objects.filter(bl_id=OuterRef("bl_id")).order_by(
        "-calculee_le", "-pk"
    )
    # Une seule lecture compacte remplace les nombreuses agrégations SQL avec
    # sous-requête corrélée. Avec SQLite, ces agrégations répétaient des tris
    # temporaires et pouvaient saturer TEMP sur les grands manifestes.
    evaluations = list(
        EvaluationBL.objects.filter(
            pk=Subquery(latest.values("pk")[:1]),
            calculee_le__gte=start,
        ).values(
            "calculee_le",
            "score",
            "couleur",
            "bl__avis_prealable__navire__pavillon_actuel",
            "bl__port_origine",
            "bl__port_destination",
        )
    )

    imports_by_day = {
        row["day"]: row["total"]
        for row in (
            ImportManifest.objects.filter(recu_le__gte=start)
            .annotate(day=TruncDate("recu_le", tzinfo=tz))
            .values("day")
            .annotate(total=Count("pk"))
        )
    }
    evaluations_by_day = defaultdict(int)
    priorities_by_day = defaultdict(int)
    scores_by_day = defaultdict(list)
    color_counts = defaultdict(int)
    for evaluation in evaluations:
        day = timezone.localtime(evaluation["calculee_le"], tz).date()
        evaluations_by_day[day] += 1
        couleur = evaluation["couleur"]
        if couleur in COULEURS:
            color_counts[couleur] += 1
        if couleur in {EvaluationBL.Couleur.ORANGE, EvaluationBL.Couleur.ROUGE}:
            priorities_by_day[day] += 1
        if evaluation["score"] is not None:
            scores_by_day[day].append(evaluation["score"])
    peak_imports = max([*imports_by_day.values(), 1])
    peak_evaluations = max([*evaluations_by_day.values(), 1])
    priority_peak = max([*priorities_by_day.values(), 1])
    trend = []
    for offset in range(jours):
        day = first_day + timedelta(days=offset)
        imports = imports_by_day.get(day, 0)
        evaluated = evaluations_by_day.get(day, 0)
        priorities = priorities_by_day.get(day, 0)
        scores = scores_by_day.get(day, [])
        score_moyen = sum(scores) / len(scores) if scores else None
        trend.append(
            {
                "day": day,
                "imports": imports,
                "evaluated": evaluated,
                "imports_height": max(1, round(imports * 100 / peak_imports))
                if imports
                else 0,
                "evaluated_height": max(1, round(evaluated * 100 / peak_evaluations))
                if evaluated
                else 0,
                "priorities_height": round(priorities * 100 / priority_peak),
                "score_moyen": round(float(score_moyen), 1) if score_moyen is not None else None,
                "score_height": round(float(score_moyen)) if score_moyen is not None else 0,
            }
        )

    total_evaluated = sum(color_counts.values())
    scores = [evaluation["score"] for evaluation in evaluations if evaluation["score"] is not None]
    score_moyen = round(sum(scores) / len(scores), 1) if scores else None
    distribution = [
        {
            "code": color,
            "total": color_counts.get(color, 0),
            "percentage": round(color_counts.get(color, 0) * 100 / total_evaluated, 1)
            if total_evaluated
            else 0,
        }
        for color in COULEURS
    ]

    return {
        "days": jours,
        "from_date": first_day,
        "to_date": today,
        "trend": trend,
        "distribution": distribution,
        "total_evaluated": total_evaluated,
        "priority_total": sum(priorities_by_day.values()),
        "score_moyen": score_moyen,
        "score_couleur": couleur_du_score(score_moyen),
        "score_angle": f"{(score_moyen or 0) * 3.6:.1f}",
        "flags": _top_values(evaluations, "bl__avis_prealable__navire__pavillon_actuel"),
        "origins": _top_values(evaluations, "bl__port_origine"),
        "destinations": _top_values(evaluations, "bl__port_destination"),
    }


def _top_values(evaluations, field):
    comptes = {}
    for evaluation in evaluations:
        valeur = evaluation[field]
        if not valeur:
            continue
        total, prioritaires = comptes.get(valeur, (0, 0))
        comptes[valeur] = (
            total + 1,
            prioritaires
            + int(
                evaluation["couleur"]
                in {EvaluationBL.Couleur.ORANGE, EvaluationBL.Couleur.ROUGE}
            ),
        )
    rows = sorted(
        (
            {"label": valeur, "total": total, "priority_total": prioritaires}
            for valeur, (total, prioritaires) in comptes.items()
        ),
        key=lambda row: (-row["priority_total"], -row["total"], row["label"]),
    )[:5]
    return [
        {
            "label": row["label"],
            "total": row["total"],
            "priority_total": row["priority_total"],
            "priority_percentage": round(row["priority_total"] * 100 / row["total"]),
        }
        for row in rows
    ]
