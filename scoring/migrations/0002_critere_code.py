"""
Migration 0002 : ajout du champ 'code' sur le modèle Critere.

Contexte :
- Le modèle Critere était créé sans champ 'code' (migration 0001).
- Pour pouvoir référencer un critère depuis scoring/services.py sans
  dépendre d'un ID numérique fragile, on ajoute un SlugField 'code'.

Processus en 3 étapes :
1. AddField   : code = SlugField(null=True, blank=True)  → autorisé temporairement
2. RunPython  : populate_codes() → remplit 'code' pour chaque Critere existant
3. AlterField : code = SlugField(unique=True)            → rendre obligatoire et unique
"""
from django.db import migrations, models


def populate_codes(apps, schema_editor):
    """
    Donne un code stable à chaque Critere existant selon son nom.

    Mapping nom → code : permet de faire le lien entre la donnée
    historique (avant migration) et le code utilisé par services.py.
    Si le nom n'est pas dans le mapping → code = "autre".
    """
    Critere = apps.get_model("scoring", "Critere")  # ← récupère le modèle historique
    # ─── Mapping : nom humain → slug technique (identique au seed_demo) ──
    mapping = {
        "Poids incohérent avec le type de conteneur": "poids_conteneur",
        "Marchandise sensible": "marchandise_sensible",
        "Marchandise inhabituelle pour la route": "route_inhabituelle",
        "Valeur déclarée très inférieure au marché": "valeur_sous_evaluee",
        "Escale dans un port à risque (par port)": "port_a_risque",
        "Changement de pavillon récent": "pavillon_recent",
        "Infractions passées du navire (par infraction)": "infractions_navire",
        "Anomalie du signal AIS": "anomalie_ais",
        "Opérateur inconnu": "operateur_inconnu",
        "Déclaration trop proche de l'arrivée": "declaration_tardive",
        "Documents incohérents entre eux": "documents_incoherents",
        "Moyen de paiement atypique": "paiement_atypique",
    }
    to_update = []                           # Accumulateur pour bulk_update
    for critere in Critere.objects.all():
        if not critere.code:                 # ← ne touche que les critères sans code
            critere.code = mapping.get(critere.nom, "autre")
            to_update.append(critere)
    if to_update:
        Critere.objects.bulk_update(to_update, ["code"])  # ← 1 requête SQL au lieu de N


def reverse_codes(apps, schema_editor):
    """Rollback : supprime tous les codes (remise à null)."""
    Critere = apps.get_model("scoring", "Critere")
    Critere.objects.update(code=None)


class Migration(migrations.Migration):
    """
    3 étapes séquentielles dans 'operations' :
    1. AddField   → ajoute 'code' (nullable temporairement)
    2. RunPython  → populate_codes() remplit les codes existants
    3. AlterField → rend 'code' unique et non-null (obligatoire)
    """

    # ← dépend de la migration 0001 (création initiale du modèle Critere)
    dependencies = [
        ("scoring", "0001_initial"),
    ]

    operations = [
        # 1) Ajoute le champ 'code' en nullable (temporaire)
        migrations.AddField(
            model_name="critere",
            name="code",
            field=models.SlugField(
                blank=True,          # ← autorisé vide pendant le remplissage
                null=True,           # ← autorisé NULL en base pendant le remplissage
                unique=True,         # ← contrainte d'unicité
                help_text="Identifiant stable du critère (ex: poids_conteneur).",
            ),
        ),
        # 2) Remplit les codes existants via la fonction populate_codes
        migrations.RunPython(populate_codes, reverse_codes),
        # 3) Convertit 'code' en SlugField obligatoire (NOT NULL, unique)
        migrations.AlterField(
            model_name="critere",
            name="code",
            field=models.SlugField(
                unique=True,         # ← plus de null/blank autorisé
                help_text="Identifiant stable du critère (ex: poids_conteneur).",
            ),
        ),
    ]
