from django.db import migrations, models


def rendre_delai_non_decisionnel(apps, schema_editor):
    Critere = apps.get_model("scoring", "Critere")
    Critere.objects.filter(code="declaration_tardive").update(decisionnel=False)


def retablir_delai_decisionnel(apps, schema_editor):
    Critere = apps.get_model("scoring", "Critere")
    Critere.objects.filter(code="declaration_tardive").update(decisionnel=True)


class Migration(migrations.Migration):

    dependencies = [
        ("scoring", "0009_evaluation_bl_orientation"),
    ]

    operations = [
        migrations.AddField(
            model_name="critere",
            name="decisionnel",
            field=models.BooleanField(
                default=True,
                help_text="Si désactivé, le critère est évalué à titre informatif sans influencer le score.",
            ),
        ),
        migrations.AddField(
            model_name="resultatcritere",
            name="decisionnel",
            field=models.BooleanField(default=True),
        ),
        migrations.RunPython(
            rendre_delai_non_decisionnel,
            retablir_delai_decisionnel,
        ),
    ]
