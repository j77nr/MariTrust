"""Rapport agrégé, sans données de manifeste identifiantes."""

from collections import Counter

from django.core.management.base import BaseCommand, CommandError
from django.db.models import OuterRef, Subquery

from declarations.models import Connaissement, ImportManifest
from scoring.models import Critere, EvaluationBL, ResultatCritere


ETATS = (
    ResultatCritere.Etat.DECLENCHE,
    ResultatCritere.Etat.NON_DECLENCHE,
    ResultatCritere.Etat.NON_EVALUABLE,
    ResultatCritere.Etat.NON_APPLICABLE,
)
CAUSES_DESCRIPTION = ("longueur", "mot_vague", "absence_ligne")


class Command(BaseCommand):
    help = "Affiche un rapport agrégé des états des règles, sans données identifiantes."

    def add_arguments(self, parser):
        parser.add_argument(
            "--manifeste",
            help="UUID d'un import de manifeste auquel limiter le rapport.",
        )

    def handle(self, *args, **options):
        connaissements = Connaissement.objects.all()
        manifeste_id = options.get("manifeste")
        if manifeste_id:
            try:
                manifeste_existe = ImportManifest.objects.filter(pk=manifeste_id).exists()
            except (TypeError, ValueError) as error:
                raise CommandError("Identifiant de manifeste invalide.") from error
            if not manifeste_existe:
                raise CommandError("Manifeste introuvable.")
            connaissements = connaissements.filter(
                avis_prealable__import_manifest_id=manifeste_id
            )

        total_bl = connaissements.count()
        evaluations = EvaluationBL.objects.filter(bl__in=connaissements)
        derniere_evaluation = evaluations.filter(
            bl_id=OuterRef("bl_id")
        ).order_by("-calculee_le", "-pk").values("pk")[:1]
        evaluations = evaluations.filter(pk=Subquery(derniere_evaluation))
        total_evaluations = evaluations.count()

        self.stdout.write(
            f"Rapport règles : {total_bl} BL sélectionnés ; {total_evaluations} évaluations courantes."
        )

        for critere in Critere.objects.filter(actif=True).order_by("code"):
            resultats = ResultatCritere.objects.filter(
                evaluation__in=evaluations,
                critere=critere,
            )
            total_resultats = resultats.count()
            comptages = Counter(resultats.values_list("etat", flat=True))
            role_score = (
                " (informatif — hors score)"
                if resultats.filter(decisionnel=False).exists()
                else ""
            )
            resume = " | ".join(
                f"{etat}={comptages[etat]} ({_pourcentage(comptages[etat], total_resultats)})"
                for etat in ETATS
            )
            self.stdout.write(f"{critere.code}{role_score} : {resume}")

            if total_resultats and comptages[ResultatCritere.Etat.DECLENCHE] * 2 > total_resultats:
                self.stdout.write(
                    self.style.WARNING(
                        f"AVERTISSEMENT {critere.code} : déclenché sur plus de 50 % des BL évalués."
                    )
                )

            if critere.code == "description_insuffisante":
                causes = Counter()
                for details in resultats.values_list("details", flat=True):
                    variables = details.get("variables", {}) if isinstance(details, dict) else {}
                    causes_enregistrees = variables.get("causes", {})
                    for cause in CAUSES_DESCRIPTION:
                        if causes_enregistrees.get(cause):
                            causes[cause] += 1
                resume_causes = " | ".join(
                    f"{cause}={causes[cause]} ({_pourcentage(causes[cause], total_resultats)})"
                    for cause in CAUSES_DESCRIPTION
                )
                self.stdout.write(f"description_insuffisante causes : {resume_causes}")


def _pourcentage(numerateur, denominateur):
    return f"{(100 * numerateur / denominateur):.1f} %" if denominateur else "0.0 %"
