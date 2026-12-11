# Migration de la table declarations_revueconnaissement pour la gestion des revues internes de connaissements.
import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models

class Migration(migrations.Migration):

    dependencies = [
        ('declarations', '0004_import_manifest_provenance'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='RevueConnaissement',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('statut', models.CharField(choices=[('nouveau', 'Nouveau'), ('en_examen', 'En examen'), ('cloture', 'Clôturé')], default='nouveau', max_length=20)),
                ('cree_le', models.DateTimeField(auto_now_add=True)),
                ('mis_a_jour_le', models.DateTimeField(auto_now=True)),
                ('connaissement', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='revue_interne', to='declarations.connaissement')),
                ('responsable', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='revues_responsable', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Revue interne de connaissement',
                'verbose_name_plural': 'Revues internes de connaissements',
            },
        ),
        migrations.CreateModel(
            name='EvenementRevueConnaissement',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('statut_avant', models.CharField(choices=[('nouveau', 'Nouveau'), ('en_examen', 'En examen'), ('cloture', 'Clôturé')], max_length=20)),
                ('statut_apres', models.CharField(choices=[('nouveau', 'Nouveau'), ('en_examen', 'En examen'), ('cloture', 'Clôturé')], max_length=20)),
                ('commentaire', models.TextField(blank=True, max_length=1000)),
                ('cree_le', models.DateTimeField(auto_now_add=True)),
                ('auteur', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='evenements_revue_bl', to=settings.AUTH_USER_MODEL)),
                ('revue', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='evenements', to='declarations.revueconnaissement')),
            ],
            options={
                'verbose_name': 'Événement de revue de connaissement',
                'verbose_name_plural': 'Événements de revue de connaissement',
                'ordering': ['-cree_le'],
            },
        ),
        migrations.AddIndex(
            model_name='revueconnaissement',
            index=models.Index(fields=['statut', '-mis_a_jour_le'], name='declaration_statut_0ff337_idx'),
        ),
        migrations.AddIndex(
            model_name='evenementrevueconnaissement',
            index=models.Index(fields=['revue', '-cree_le'], name='declaration_revue_i_85118c_idx'),
        ),
    ]
