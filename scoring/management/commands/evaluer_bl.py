from django.core.management.base import BaseCommand

from declarations.models import Connaissement
from scoring.services.moteur import evaluer_bl


class Command(BaseCommand):
    help = "Évalue les connaissements importés ou les réévalue tous."

    def add_arguments(self, parser):
        parser.add_argument(
            "--tous",
            action="store_true",
            help="Réévalue aussi les connaissements ayant déjà un historique.",
        )

    def handle(self, *args, **options):
        connaissements = Connaissement.objects.order_by("pk")
        if not options["tous"]:
            connaissements = connaissements.filter(evaluations__isnull=True)

        nombre = 0
        for connaissement in connaissements.iterator():
            # Cette commande sert à reprendre un stock existant : elle ne doit
            # pas générer de notifications opérationnelles rétroactives.
            evaluer_bl(connaissement, emettre_alerte=False)
            nombre += 1

        self.stdout.write(self.style.SUCCESS(f"{nombre} BL évalué(s)."))
