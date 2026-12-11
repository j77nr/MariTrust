# ─── COMMANDE : seed_demo ──────────────────────────────────────────────────────
"""
Commande de gestion : création de données de démonstration.

Crée (de façon idempotente) :
- Un opérateur (société) de test
- 3 comptes : déclarant1 (déclarant), agent1 (agent), admin1 (admin)
- 4 ports d'escale avec des niveaux de risque variés
- 11 critères de scoring paramétrés

Chaque création utilise get_or_create(code=…) → re-exécution sans doublons.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.audit import journaliser_authentification
from accounts.models import JournalAuditAuthentification, Utilisateur
from declarations.models import Operateur, PortEscale
from scoring.catalogue import CATALOGUE_CRITERES_EFFECTIFS
from scoring.models import Critere

class Command(BaseCommand):
    """Commande de gestion : création de données de démonstration idempotente."""
    help = "Creer des donnees de demonstration (comptes, societe, ports, criteres)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--allow-demo",
            action="store_true",
            help="Autorise explicitement la création des données de démonstration.",
        )

    def handle(self, *args, **options):
        """Exécute la création des données de demo (idempotente via get_or_create)."""
        if not settings.DEBUG:
            raise CommandError(
                "seed_demo est réservé à un environnement de démonstration avec DEBUG=True."
            )
        if not options["allow_demo"]:
            raise CommandError(
                "Passez --allow-demo pour confirmer la création explicite des données de démonstration."
            )

        # 1) Société / opérateur de test (liée aux comptes déclarant)
        societe, _ = Operateur.objects.get_or_create(
            nom="Société Démo Consignation", defaults={"statut": "connu"})

        # 2) 3 comptes : déclarant (lié à la société), agent (sans société), admin
        comptes = [("declarant1", "declarant", societe), ("agent1", "agent", None), ("admin1", "admin", None)]
        for username, role, soc in comptes:
            with transaction.atomic():
                u, created = Utilisateur.objects.get_or_create(
                    username=username,
                    defaults={
                        "role": role,
                        "societe": soc,
                        "is_staff": role == "admin",
                        "must_change_password": False,
                    },
                )
                if created:
                    u.set_password("demo1234")
                    u.must_change_password = False
                    u.save(update_fields=("password", "must_change_password"))
                    journaliser_authentification(
                        JournalAuditAuthentification.Action.CREATION_COMPTE,
                        None,
                        u,
                        auteur_identifiant="seed_demo",
                    )
                elif u.must_change_password:
                    u.must_change_password = False
                    u.save(update_fields=("must_change_password",))

        # 3) Ports d'escale avec niveau de risque (poids utilisé par le scoring)
        ports = [("Lomé", "Togo", "faible"), ("Abidjan", "Côte d'Ivoire", "faible"),
                 ("Lagos", "Nigeria", "moyen"), ("Port fictif à risque", "Pays test", "eleve")]
        for nom, pays, risque in ports:
            PortEscale.objects.get_or_create(nom=nom, pays=pays, defaults={"niveau_risque": risque})

        # 4) Les sept critères MariTrust ; une configuration déjà présente
        # conserve ses paramètres grâce au get_or_create sur le code.
        for configuration in CATALOGUE_CRITERES_EFFECTIFS:
            code = configuration["code"]
            defaults = {cle: valeur for cle, valeur in configuration.items() if cle != "code"}
            Critere.objects.get_or_create(code=code, defaults=defaults)

        self.stdout.write(self.style.SUCCESS("Données de démonstration créées (mot de passe : demo1234)."))
