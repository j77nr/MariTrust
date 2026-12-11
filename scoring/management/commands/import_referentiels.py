"""Import idempotent des référentiels externes MariTrust."""

import json
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from scoring.models import (
    ReferentielDelaisDouaniers,
    ReferentielMotsClefsVagues,
    ReferentielPavillonsMou,
    ReferentielPoidsIso,
    ReferentielReglesDescription,
)


class Command(BaseCommand):
    help = "Importe les référentiels externes versionnés de MariTrust."

    SOURCES = (
        ("poids_iso.json", ReferentielPoidsIso, ("code_iso",)),
        ("mots_clefs_vagues.json", ReferentielMotsClefsVagues, ("mot_clef", "langue")),
        ("regles_description.json", ReferentielReglesDescription, ()),
        ("pavillons_mou.json", ReferentielPavillonsMou, ("code_pavillon",)),
        ("delais_douaniers.json", ReferentielDelaisDouaniers, ("code_transport", "juridiction")),
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--directory",
            default=str(settings.BASE_DIR / "scoring" / "data" / "referentiels" / "initial"),
            help="Répertoire contenant manifest.json et les quatre fichiers JSON.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Valide et simule l'import, puis annule la transaction.",
        )

    def handle(self, *args, **options):
        directory = Path(options["directory"])
        self._validate_manifest(directory)
        totals = {"created": 0, "unchanged": 0}

        with transaction.atomic():
            for filename, model, natural_fields in self.SOURCES:
                payload = self._load_payload(directory / filename)
                for record in payload["records"]:
                    created = self._upsert(model, natural_fields, payload, record)
                    totals["created" if created else "unchanged"] += 1

            if options["dry_run"]:
                transaction.set_rollback(True)
                self.stdout.write(self.style.WARNING(
                    f"Simulation valide : {totals['created']} créations, "
                    f"{totals['unchanged']} versions inchangées (écritures annulées)."
                ))
                return

        self.stdout.write(self.style.SUCCESS(
            f"Référentiels importés : {totals['created']} créations, "
            f"{totals['unchanged']} versions inchangées."
        ))

    def _validate_manifest(self, directory):
        manifest = self._load_json(directory / "manifest.json")
        expected = {item[0] for item in self.SOURCES}
        declared = set(manifest.get("fichiers", []))
        if declared != expected:
            raise CommandError("manifest.json doit déclarer exactement les quatre référentiels.")

    def _load_payload(self, path):
        payload = self._load_json(path)
        required = {"source_version", "valid_from", "valid_to", "source_url", "records"}
        missing = required.difference(payload)
        if missing:
            raise CommandError(f"{path.name} : clés manquantes : {', '.join(sorted(missing))}.")
        if not isinstance(payload["records"], list):
            raise CommandError(f"{path.name} : 'records' doit être une liste.")
        try:
            payload["valid_from"] = date.fromisoformat(payload["valid_from"])
            payload["valid_to"] = (
                date.fromisoformat(payload["valid_to"]) if payload["valid_to"] else None
            )
        except (TypeError, ValueError) as error:
            raise CommandError(f"{path.name} : dates ISO 8601 invalides.") from error
        return payload

    def _load_json(self, path):
        try:
            with path.open(encoding="utf-8") as file:
                return json.load(file)
        except FileNotFoundError as error:
            raise CommandError(f"Fichier introuvable : {path}") from error
        except json.JSONDecodeError as error:
            raise CommandError(f"JSON invalide dans {path.name} : {error.msg}.") from error

    def _upsert(self, model, natural_fields, payload, source_record):
        record = self._normalize_record(source_record)
        metadata = self._record_metadata(payload, record)
        missing = set(natural_fields).difference(record)
        if missing:
            raise CommandError(
                f"{model.__name__} : clé métier manquante : {', '.join(sorted(missing))}."
            )
        lookup = {field: record.pop(field) for field in natural_fields}
        lookup["source_version"] = metadata["source_version"]
        defaults = {
            **record,
            "valid_from": metadata["valid_from"],
            "valid_to": metadata["valid_to"],
            "source_url": metadata["source_url"],
        }

        # Validation explicite : l'ORM ne lance pas full_clean() lors d'un save().
        candidate = model(**lookup, **defaults)
        try:
            candidate.full_clean(validate_unique=False, validate_constraints=False)
        except Exception as error:
            raise CommandError(f"{model.__name__} : enregistrement invalide : {error}") from error
        existing = model.objects.filter(**lookup).first()
        if existing is not None:
            changed_fields = [
                field for field, value in defaults.items() if getattr(existing, field) != value
            ]
            if changed_fields:
                raise CommandError(
                    f"{model.__name__} : la version {metadata['source_version']} existe déjà "
                    f"avec des valeurs différentes ({', '.join(changed_fields)}). "
                    "Publiez une nouvelle version au lieu de modifier l'historique."
                )
            return False

        model.objects.create(**lookup, **defaults)
        return True

    @staticmethod
    def _record_metadata(payload, record):
        """Autorise une nouvelle version dans le même fichier historique.

        Les clés préfixées par ``_`` sont réservées aux métadonnées de la
        ligne ; sans elles, les métadonnées globales du fichier s'appliquent.
        """
        metadata = {}
        for field in ("source_version", "valid_from", "valid_to", "source_url"):
            metadata[field] = record.pop(f"_{field}", payload[field])
        try:
            if isinstance(metadata["valid_from"], str):
                metadata["valid_from"] = date.fromisoformat(metadata["valid_from"])
            if isinstance(metadata["valid_to"], str):
                metadata["valid_to"] = date.fromisoformat(metadata["valid_to"])
        except ValueError as error:
            raise CommandError("Métadonnées de validité par ligne invalides.") from error
        return metadata

    @staticmethod
    def _normalize_record(record):
        if not isinstance(record, dict):
            raise CommandError("Chaque entrée de référentiel doit être un objet JSON.")
        normalized = dict(record)
        for field in ("code_iso", "mot_clef", "code_pavillon", "statut_wgb", "code_transport"):
            if field in normalized and isinstance(normalized[field], str):
                normalized[field] = normalized[field].strip().upper()
        return normalized
