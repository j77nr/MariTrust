# Generated manually for the persisted orientation of imported BL evaluations.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("scoring", "0008_referentiel_regles_description"),
    ]

    operations = [
        migrations.AddField(
            model_name="evaluationbl",
            name="actions_recommandees",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="evaluationbl",
            name="couleur",
            field=models.CharField(
                blank=True,
                choices=[
                    ("vert", "Vert"),
                    ("jaune", "Jaune"),
                    ("orange", "Orange"),
                    ("rouge", "Rouge"),
                ],
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="evaluationbl",
            name="synergies",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="evaluationbl",
            name="voie",
            field=models.CharField(
                blank=True,
                choices=[
                    ("verte", "Voie Verte"),
                    ("jaune", "Voie Jaune"),
                    ("orange", "Voie Orange"),
                    ("rouge", "Voie Rouge"),
                ],
                max_length=10,
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name="evaluationbl",
            name="niveau",
            field=models.CharField(
                choices=[
                    ("faible", "Faible"),
                    ("moyen", "Moyen (historique)"),
                    ("modere", "Modéré"),
                    ("eleve", "Élevé"),
                    ("critique", "Critique"),
                    ("non_calculable", "Non calculable"),
                ],
                max_length=20,
            ),
        ),
    ]
