"""Worker persistant des manifestes ANTASER placés en file."""

import time

from django.core.management.base import BaseCommand

from declarations.services.import_antaser import executer_prochain_traitement


class Command(BaseCommand):
    help = "Traite les manifestes ANTASER en attente hors des requêtes HTTP."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Traite au plus un manifeste puis s'arrête.",
        )
        parser.add_argument(
            "--intervalle",
            type=float,
            default=2.0,
            help="Secondes entre deux vérifications d'une file vide (défaut : 2).",
        )

    def handle(self, *args, **options):
        une_fois = options["once"]
        intervalle = max(0.2, options["intervalle"])
        self.stdout.write("Worker d'import MariTrust démarré.")

        while True:
            traite = executer_prochain_traitement()
            if une_fois:
                return
            if not traite:
                time.sleep(intervalle)
