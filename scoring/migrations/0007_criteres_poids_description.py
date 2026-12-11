from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("scoring", "0006_critere_description_template_critere_motif_inactif_and_more"),
    ]

    # La configuration initiale relève de seed_demo. Une migration ne doit pas
    # écraser les choix de pondération déjà enregistrés en base.
    operations = []
