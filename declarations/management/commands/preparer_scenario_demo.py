from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from accounts.models import Utilisateur
from declarations.models import Connaissement, ImportManifest
from declarations.services.import_antaser import importer_contenu
from scoring.models import Critere, EvaluationBL, ReferentielMotsClefsVagues, ReferentielPoidsIso, ReferentielReglesDescription


class Command(BaseCommand):
    help = "Importe le manifeste fictif du scénario de démonstration MariTrust."

    def handle(self, *args, **options):
        try:
            declarant = Utilisateur.objects.select_related("societe").get(
                username="declarant1"
            )
        except Utilisateur.DoesNotExist as error:
            raise CommandError(
                "Compte de démonstration absent. Lancez d'abord "
                "'python manage.py seed_demo'."
            ) from error

        if not declarant.est_declarant or declarant.societe is None:
            raise CommandError(
                "Le compte declarant1 doit avoir le rôle Déclarant et une société."
            )
        if not Critere.objects.filter(
            code="marchandise_sensible", actif=True, decisionnel=True
        ).exists():
            raise CommandError(
                "Le critère décisionnel 'Marchandise sensible' doit être actif "
                "pour préparer ce scénario."
            )
        if not (
            ReferentielPoidsIso.objects.exists()
            and ReferentielMotsClefsVagues.objects.exists()
            and ReferentielReglesDescription.objects.exists()
        ):
            raise CommandError(
                "Référentiels incomplets. Lancez d'abord "
                "'python manage.py import_referentiels'."
            )

        fixture = (
            Path(__file__).resolve().parents[2]
            / "fixtures"
            / "manifest_scenario_demo.xml"
        )
        manifeste = importer_contenu(
            fixture.read_bytes(),
            fixture.name,
            deposant=declarant,
            operateur=declarant.societe,
        )
        connaissements = Connaissement.objects.filter(
            avis_prealable__import_manifest=manifeste
        )
        nombre_bl = connaissements.count()
        nombre_evalues = EvaluationBL.objects.filter(bl__in=connaissements).values(
            "bl_id"
        ).distinct().count()

        if manifeste.statut != ImportManifest.Statut.TERMINE:
            raise CommandError(
                f"Import du scénario non terminé : {manifeste.get_statut_display()}."
            )
        if manifeste.erreurs.exists() or nombre_bl != 4 or nombre_evalues != 4:
            raise CommandError(
                "Le scénario n'est pas complet : "
                f"{nombre_bl} BL, {nombre_evalues} évaluations, "
                f"{manifeste.erreurs.count()} anomalie(s) d'import."
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Scénario prêt : {manifeste.nom_fichier}, "
                f"{nombre_bl} BL évalués, sans anomalie d'import."
            )
        )
        self.stdout.write(
            "Repères : DEMO-BL-001 vert, DEMO-BL-002 jaune, "
            "DEMO-BL-003 orange et DEMO-BL-004 rouge."
        )
        self.stdout.write(
            "Connectez-vous avec agent1, ouvrez /agent/manifestes/, puis prenez "
            "en charge DEMO-BL-004 avant de l'enregistrer comme Analysé."
        )
