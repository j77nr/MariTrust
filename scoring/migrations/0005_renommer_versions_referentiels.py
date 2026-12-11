from django.db import migrations


def renommer_versions(apps, schema_editor):
    ReferentielPoidsIso = apps.get_model("scoring", "ReferentielPoidsIso")
    ReferentielMotsClefsVagues = apps.get_model("scoring", "ReferentielMotsClefsVagues")
    ReferentielDelaisDouaniers = apps.get_model("scoring", "ReferentielDelaisDouaniers")

    ReferentielPoidsIso.objects.filter(
        source_version="MARI_TRUST_V2_1_ISO_OPERATEURS_2026_11"
    ).update(source_version="ISO_OPERATEURS_INITIAL_2026_11")
    ReferentielMotsClefsVagues.objects.filter(
        source_version="MARI_TRUST_V2_1_MOTS_VAGUES_2026_11"
    ).update(source_version="MOTS_VAGUES_INITIAL_2026_11")
    ReferentielDelaisDouaniers.objects.filter(
        source_version="MARI_TRUST_V2_1_DELAIS_2026_11"
    ).update(source_version="DELAIS_DOUANIERS_INITIAL_2026_11")


class Migration(migrations.Migration):
    dependencies = [("scoring", "0004_import_manifestes")]

    operations = [migrations.RunPython(renommer_versions, migrations.RunPython.noop)]
