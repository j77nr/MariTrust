import django.db.models.deletion
from django.db import migrations, models
import uuid


class Migration(migrations.Migration):

    dependencies = [
        ("scoring", "0007_criteres_poids_description"),
    ]

    operations = [
        migrations.CreateModel(
            name="ReferentielReglesDescription",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("valid_from", models.DateField(verbose_name="Valide à partir du")),
                ("valid_to", models.DateField(blank=True, null=True, verbose_name="Valide jusqu'au")),
                ("source_version", models.CharField(max_length=100)),
                ("source_url", models.URLField(blank=True)),
                ("seuil_longueur", models.PositiveSmallIntegerField(help_text="Une description restante de cette longueur ou moins est insuffisante.")),
                ("formules_standard", models.JSONField(default=list, help_text="Expressions régulières retirées avant l'analyse de la description.")),
                ("mots_precis_courts", models.JSONField(default=list, help_text="Marchandises précises courtes qui ne déclenchent pas le seuil de longueur.")),
            ],
            options={
                "verbose_name": "Référentiel des règles de description",
                "verbose_name_plural": "Référentiels des règles de description",
                "db_table": "referentiel_regles_description",
            },
        ),
        migrations.AddConstraint(
            model_name="referentielreglesdescription",
            constraint=models.UniqueConstraint(fields=("source_version",), name="ref_regles_description_version_uniq"),
        ),
        migrations.AddConstraint(
            model_name="referentielreglesdescription",
            constraint=models.CheckConstraint(condition=models.Q(("valid_to__isnull", True), ("valid_to__gte", models.F("valid_from")), _connector="OR"), name="ref_regles_description_validite_ok"),
        ),
        migrations.AddIndex(
            model_name="referentielreglesdescription",
            index=models.Index(fields=["valid_from", "valid_to"], name="referentiel_valid_f_ee916d_idx"),
        ),
    ]
