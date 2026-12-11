"""Initialise sans écraser le catalogue des critères MariTrust."""

from django.core.management.base import BaseCommand
from django.db import transaction

from scoring.catalogue import CATALOGUE_CRITERES_EFFECTIFS, CODES_CRITERES_EFFECTIFS
from scoring.models import Critere


MOTIF_HORS_PERIMETRE = "hors périmètre de la version 2.1"


class Command(BaseCommand):
    help = "Initialise les critères MariTrust sans modifier les poids existants."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Simule sans écrire en base.")
        parser.add_argument(
            "--appliquer-ponderation-validee",
            action="store_true",
            help="Aligne explicitement les poids existants sur la pondération validée.",
        )

    def handle(self, *args, **options):
        creations = 0
        reactivations = 0
        ponderations = 0
        decisionnalites = 0
        with transaction.atomic():
            for configuration in CATALOGUE_CRITERES_EFFECTIFS:
                code = configuration["code"]
                defaults = {cle: valeur for cle, valeur in configuration.items() if cle != "code"}
                critere, cree = Critere.objects.get_or_create(code=code, defaults=defaults)
                creations += int(cree)
                if not cree and (not critere.actif or critere.motif_inactif):
                    critere.actif = True
                    critere.motif_inactif = ""
                    critere.save(update_fields=["actif", "motif_inactif"])
                    reactivations += 1
                if (
                    not cree
                    and "decisionnel" in defaults
                    and critere.decisionnel != defaults["decisionnel"]
                ):
                    critere.decisionnel = defaults["decisionnel"]
                    critere.save(update_fields=["decisionnel"])
                    decisionnalites += 1
                if (
                    not cree
                    and options["appliquer_ponderation_validee"]
                    and critere.poids != defaults["poids"]
                ):
                    critere.poids = defaults["poids"]
                    critere.save(update_fields=["poids"])
                    ponderations += 1

            desactivations = Critere.objects.exclude(code__in=CODES_CRITERES_EFFECTIFS).update(
                actif=False,
                motif_inactif=MOTIF_HORS_PERIMETRE,
            )
            if options["dry_run"]:
                transaction.set_rollback(True)
                self.stdout.write(
                    self.style.WARNING(
                        f"Simulation : {creations} créations, {reactivations} réactivations, "
                        f"{ponderations} pondérations, {decisionnalites} mises à jour de statut "
                        f"décisionnel, {desactivations} désactivations (annulées)."
                    )
                )
                return

        self.stdout.write(
            self.style.SUCCESS(
                f"Catalogue initialisé : {creations} créations, {reactivations} réactivations, "
                f"{ponderations} pondérations, {decisionnalites} mises à jour de statut "
                f"décisionnel, {desactivations} désactivations."
            )
        )
