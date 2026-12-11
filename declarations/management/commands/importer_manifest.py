"""Commande d'import d'un manifeste ANTASER."""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from declarations.services.import_antaser import importer_fichier


class Command(BaseCommand):
    help = "Importe un fichier XML ANTASER de façon idempotente."

    def add_arguments(self, parser):
        parser.add_argument("fichier", help="Chemin du fichier XML ANTASER à importer.")

    def handle(self, *args, **options):
        fichier = Path(options["fichier"])
        if not fichier.is_file():
            raise CommandError(f"Fichier introuvable : {fichier}")

        import_manifest = importer_fichier(fichier)
        self.stdout.write(self.style.SUCCESS(
            f"Import {import_manifest.pk} : {import_manifest.get_statut_display()} "
            f"({import_manifest.erreurs.count()} erreur(s))."
        ))
