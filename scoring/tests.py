from datetime import date, datetime, timezone as datetime_timezone
from decimal import Decimal
from io import StringIO
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from accounts.models import Utilisateur
from declarations.models import Declaration, Navire, Operateur
from scoring.models import (
    Critere,
    ReferentielDelaisDouaniers,
    ReferentielMotsClefsVagues,
    ReferentielPavillonsMou,
    ReferentielPoidsIso,
    ReferentielReglesDescription,
    Score,
    ScoreDetail,
)
from scoring.catalogue import CODES_CRITERES_EFFECTIFS
from scoring.management.commands.import_referentiels import Command as ImportReferentielsCommand
from scoring.services.description_insuffisante import evaluer_description_insuffisante
from scoring.services.declaration_tardive import evaluer_declaration_tardive
from scoring.services.marchandise_sensible import evaluer_marchandise_sensible
from scoring.services.acteur_opaque import evaluer_acteur_opaque
from scoring.services.incoherence_masses import evaluer_incoherence_masses
from scoring.services.agregation import (
    calculer_synergie_description_dgx,
    orienter_score,
    plafonner_score,
)
from scoring.services.pavillon_a_risque import evaluer_pavillon_a_risque
from scoring.services.poids_excessif import evaluer_poids_excessif


@override_settings(DEBUG=True)
class CritereCodeTests(TestCase):
    """Vérifie que le champ 'code' unique existe et est utilisé par seed_demo."""

    def test_code_est_un_champ_unique(self):
        """Le champ code doit être unique et slugifié."""
        field = Critere._meta.get_field("code")
        self.assertTrue(field.unique)

    def test_seed_demo_popule_les_codes(self):
        """Après seed, chaque critère a son code associé."""
        from io import StringIO
        from django.core.management import call_command
        call_command("seed_demo", allow_demo=True, stdout=StringIO())

        self.assertEqual(
            set(Critere.objects.values_list("code", flat=True)),
            CODES_CRITERES_EFFECTIFS,
        )

    def test_seed_demo_use_get_or_create_sur_code(self):
        """seed_demo doit faire get_or_create(code=code, ...) — relance idempotent."""
        from io import StringIO
        from django.core.management import call_command
        call_command("seed_demo", allow_demo=True, stdout=StringIO())
        count_apres_premier_seed = Critere.objects.count()

        # Second appel : pas de doublons grâce à get_or_create(code=code)
        call_command("seed_demo", allow_demo=True, stdout=StringIO())
        self.assertEqual(Critere.objects.count(), count_apres_premier_seed)


class CatalogueCriteresTests(TestCase):
    def test_initialisation_cree_sept_criteres_et_conserve_les_poids_existants(self):
        Critere.objects.create(
            code="declaration_tardive",
            nom="Configuration locale",
            categorie=Critere.Categorie.OPERATEUR,
            poids=15,
        )
        legacy = Critere.objects.create(
            code="critere_historique",
            nom="Historique",
            categorie=Critere.Categorie.CARGAISON,
            poids=99,
        )

        call_command("initialiser_criteres", stdout=StringIO())

        self.assertEqual(
            set(Critere.objects.filter(actif=True).values_list("code", flat=True)),
            CODES_CRITERES_EFFECTIFS,
        )
        self.assertEqual(Critere.objects.get(code="declaration_tardive").poids, 15)
        self.assertFalse(Critere.objects.get(code="declaration_tardive").decisionnel)
        legacy.refresh_from_db()
        self.assertFalse(legacy.actif)
        self.assertEqual(legacy.motif_inactif, "hors périmètre de la version 2.1")

    def test_option_ponderation_validee_aligne_les_poids_existants(self):
        Critere.objects.create(
            code="declaration_tardive",
            nom="Configuration locale",
            categorie=Critere.Categorie.OPERATEUR,
            poids=15,
        )

        call_command("initialiser_criteres", "--appliquer-ponderation-validee", stdout=StringIO())

        self.assertEqual(Critere.objects.get(code="declaration_tardive").poids, 10)
        self.assertEqual(Critere.objects.get(code="acteur_opaque").poids, 15)
        self.assertEqual(Critere.objects.get(code="incoherence_masses").poids, 15)
        self.assertEqual(
            sum(
                Critere.objects.filter(actif=True, decisionnel=True).values_list("poids", flat=True)
            ),
            100,
        )


class ReferentielsImportTests(TestCase):
    def test_import_idempotent_ne_modifie_pas_une_version_existante(self):
        command = ImportReferentielsCommand()
        payload = {
            "source_version": "TEST_IMMUTABLE",
            "valid_from": date(2026, 1, 1),
            "valid_to": None,
            "source_url": "https://example.test/source",
        }
        enregistrement = {
            "code_iso": "45G1",
            "type_conteneur": "Conteneur test",
            "poids_max_kg": 32500,
        }

        self.assertTrue(
            command._upsert(
                ReferentielPoidsIso,
                ("code_iso",),
                payload,
                enregistrement.copy(),
            )
        )
        self.assertFalse(
            command._upsert(
                ReferentielPoidsIso,
                ("code_iso",),
                payload,
                enregistrement.copy(),
            )
        )
        enregistrement["poids_max_kg"] = 30000
        with self.assertRaisesMessage(CommandError, "Publiez une nouvelle version"):
            command._upsert(
                ReferentielPoidsIso,
                ("code_iso",),
                payload,
                enregistrement,
            )

        self.assertEqual(
            ReferentielPoidsIso.objects.get(
                code_iso="45G1",
                source_version="TEST_IMMUTABLE",
            ).poids_max_kg,
            32500,
        )

    def test_import_est_idempotent_et_applique_l_arbitrage_45g1(self):
        call_command("import_referentiels", stdout=StringIO())
        premiers_totaux = (
            ReferentielPoidsIso.objects.count(),
            ReferentielMotsClefsVagues.objects.count(),
            ReferentielPavillonsMou.objects.count(),
            ReferentielDelaisDouaniers.objects.count(),
            ReferentielReglesDescription.objects.count(),
        )
        call_command("import_referentiels", stdout=StringIO())

        self.assertEqual(
            (
                ReferentielPoidsIso.objects.count(),
                ReferentielMotsClefsVagues.objects.count(),
                ReferentielPavillonsMou.objects.count(),
                ReferentielDelaisDouaniers.objects.count(),
                ReferentielReglesDescription.objects.count(),
            ),
            premiers_totaux,
        )
        self.assertEqual(premiers_totaux, (9, 29, 77, 4, 1))
        self.assertEqual(
            ReferentielPoidsIso.objects.get(code_iso="45G1").poids_max_kg,
            32500,
        )
        self.assertEqual(
            ReferentielDelaisDouaniers.objects.get(
                code_transport="MARITIME_CONTAINER"
            ).point_reference,
            "ETA",
        )
        self.assertTrue(
            ReferentielMotsClefsVagues.objects.filter(mot_clef="STC").exists()
        )
        self.assertFalse(
            ReferentielMotsClefsVagues.objects.filter(mot_clef="GOODS").exists()
        )
        calibration = ReferentielReglesDescription.objects.get()
        self.assertEqual(calibration.seuil_longueur, 4)
        self.assertIn(r"\bSTC\b", calibration.formules_standard)
        self.assertEqual(calibration.mots_precis_courts, ["RICE", "SUGAR", "CEMENT"])
        liban = ReferentielPavillonsMou.objects.get(
            code_pavillon="LB", source_version="PARIS_MOU_2025_RESULTS"
        )
        self.assertEqual(liban.statut_wgb, "GREY")
        self.assertEqual(liban.valid_from, date(2026, 7, 1))

        liste_actuelle = ReferentielPavillonsMou.objects.filter(
            source_version="PARIS_MOU_CYCLE_2023_2025"
        )
        # Les 69 positions publiées partagent le code MH entre deux lignes.
        # L'arbitrage métier retient MH=WHITE : il reste donc 68 codes uniques.
        self.assertEqual(liste_actuelle.count(), 68)
        self.assertEqual(liste_actuelle.get(code_pavillon="MH").statut_wgb, "WHITE")
        self.assertEqual(liste_actuelle.get(code_pavillon="LB").statut_wgb, "GREY")
        self.assertEqual(liste_actuelle.get(code_pavillon="TZ").statut_wgb, "BLACK")
        self.assertEqual(liste_actuelle.get(code_pavillon="TG").valid_from, date(2026, 7, 1))
        self.assertEqual(liste_actuelle.get(code_pavillon="TG").valid_to, date(2027, 7, 6))

    def test_import_a_blanc_n_ecrit_aucune_donnee(self):
        call_command("import_referentiels", "--dry-run", stdout=StringIO())

        self.assertEqual(ReferentielPoidsIso.objects.count(), 0)

    def test_admin_referentiel_permet_une_nouvelle_version_mais_pas_de_modifier_ou_supprimer(self):
        from django.contrib import admin
        from django.test import RequestFactory

        from scoring.admin import ReferentielPoidsIsoAdmin

        utilisateur = SimpleNamespace(
            has_perm=lambda permission: True,
            is_active=True,
            is_staff=True,
            is_superuser=True,
        )
        request = RequestFactory().get("/django-admin/")
        request.user = utilisateur
        model_admin = ReferentielPoidsIsoAdmin(ReferentielPoidsIso, admin.site)
        referentiel = ReferentielPoidsIso(
            code_iso="45G1",
            type_conteneur="Conteneur test",
            poids_max_kg=32500,
            valid_from=date(2026, 1, 1),
            source_version="TEST_ADMIN",
        )

        self.assertTrue(model_admin.has_add_permission(request))
        self.assertEqual(model_admin.get_readonly_fields(request), ())
        self.assertFalse(model_admin.has_change_permission(request, referentiel))
        self.assertEqual(
            set(model_admin.get_readonly_fields(request, referentiel)),
            {field.name for field in referentiel._meta.fields},
        )
        self.assertFalse(model_admin.has_delete_permission(request, referentiel))

    def test_periode_de_validite_inversee_est_refusee(self):
        referentiel = ReferentielPoidsIso(
            code_iso="45G1",
            type_conteneur="40' Dry High Cube",
            poids_max_kg=32500,
            valid_from=date(2026, 11, 3),
            valid_to=date(2026, 11, 2),
            source_version="TEST",
        )

        with self.assertRaises(ValidationError):
            referentiel.full_clean()


class ScoreImportTests(TestCase):
    def setUp(self):
        operateur = Operateur.objects.create(nom="Consignation test", statut="connu")
        declarant = Utilisateur.objects.create_user(
            username="declarant-score", password="secret", role="declarant", societe=operateur
        )
        navire = Navire.objects.create(
            nom="Navire test", numero_imo="9074729", pavillon_actuel="LB"
        )
        self.declaration = Declaration.objects.create(
            declarant=declarant,
            navire=navire,
            operateur=operateur,
            type_marchandise="Marchandise de test",
            poids_declare_kg=1000,
            type_conteneur="45G1",
            valeur_declaree=1000,
            moyen_paiement="virement",
            date_arrivee_prevue=timezone.now(),
        )
        self.critere = Critere.objects.create(
            code="poids_excessif", nom="Poids excessif", categorie="cargaison", poids=20
        )

    def test_score_et_detail_sont_associes_a_la_declaration(self):
        score = Score.objects.create(
            declaration=self.declaration,
            score_total=20,
            couleur=Score.Couleur.VERT,
            voie_douaniere=Score.VoieDouaniere.VERTE,
            actions_recommandees=["Validation automatique"],
        )
        detail = ScoreDetail.objects.create(
            declaration=self.declaration,
            score=score,
            critere=self.critere,
            points_attribues=20,
            details="Poids déclaré supérieur à la limite ISO 45G1.",
        )

        self.assertEqual(detail.score, score)
        self.assertEqual(score.details.get(), detail)

    def test_score_ne_depasse_pas_100_points(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Score.objects.create(declaration=self.declaration, score_total=101)


class PoidsExcessifTests(SimpleTestCase):
    LIMITES = {"45G1": Decimal("32500")}

    @staticmethod
    def conteneur(numero, code_iso, poids_brut_kg):
        return SimpleNamespace(
            numero=numero,
            code_iso=code_iso,
            poids_brut_kg=poids_brut_kg,
        )

    def test_poids_inferieur_ou_egal_a_la_limite_ne_declenche_pas(self):
        resultat = evaluer_poids_excessif(
            [
                self.conteneur("CONT-1", "45G1", 32499),
                self.conteneur("CONT-2", "45G1", 32500),
            ],
            self.LIMITES,
        )

        self.assertEqual(resultat, {
            "actif": False,
            "points": 0,
            "details": "Aucun dépassement de poids brut ISO détecté.",
        })

    def test_poids_strictement_superieur_declenche_vingt_points_une_seule_fois(self):
        resultat = evaluer_poids_excessif(
            [
                self.conteneur("CONT-1", "45G1", 32501),
                self.conteneur("CONT-2", "45G1", 33000),
            ],
            self.LIMITES,
        )

        self.assertTrue(resultat["actif"])
        self.assertEqual(resultat["points"], 20)
        self.assertIn("CONT-1 (45G1) : 32501 kg > 32500 kg", resultat["details"])
        self.assertIn("CONT-2 (45G1) : 33000 kg > 32500 kg", resultat["details"])

    def test_reference_absente_est_non_evaluable_et_pas_favorable(self):
        resultat = evaluer_poids_excessif(
            [self.conteneur("CONT-1", "99ZZ", 40000)], self.LIMITES
        )

        self.assertFalse(resultat["actif"])
        self.assertEqual(resultat["points"], 0)
        self.assertIn("Non évaluable", resultat["details"])
        self.assertIn("limite ISO absente", resultat["details"])

    def test_evaluation_partielle_ne_cache_pas_un_conteneur_non_evaluable(self):
        resultat = evaluer_poids_excessif(
            [
                self.conteneur("CONT-1", "45G1", 32000),
                self.conteneur("CONT-2", "", 32000),
            ],
            self.LIMITES,
        )

        self.assertFalse(resultat["actif"])
        self.assertEqual(resultat["points"], 0)
        self.assertIn("Évaluation partielle", resultat["details"])
        self.assertIn("code ISO absent", resultat["details"])


class DescriptionInsuffisanteTests(SimpleTestCase):
    MOTS_CLEFS = ("GENERAL CARGO", "FAK", "SAID TO CONTAIN", "STC")
    FORMULES_STANDARD = (
        r"\bSAID\s+TO\s+CONTAIN\b",
        r"\bSTC\b",
        r"\bSLAC\b",
        r"\bSHIPPER['’]?S\s+LOAD\s+AND\s+COUNT\b",
        r"\b\d+\s*[Xx]\s*\d{2}\b",
        r"\bPACKAGES?\s+IN\s+TOTAL\b",
    )
    SEUIL_LONGUEUR = 4
    MOTS_PRECIS_COURTS = ("RICE", "SUGAR", "CEMENT")

    @staticmethod
    def ligne(position, description):
        return SimpleNamespace(position=position, description=description)

    def evaluer(self, *descriptions):
        return evaluer_description_insuffisante(
            [self.ligne(position, description) for position, description in enumerate(descriptions, start=1)],
            self.MOTS_CLEFS,
            self.FORMULES_STANDARD,
            self.SEUIL_LONGUEUR,
            self.MOTS_PRECIS_COURTS,
        )

    def test_formule_seule_et_formule_avec_marchandise_precise_ne_declenchent_pas(self):
        formule_seule = self.evaluer("STC")
        formule_avec_marchandise = self.evaluer(
            "SHIPPER'S LOAD AND COUNT 1X20 HDPE POLYMER GRANULES PACKAGES IN TOTAL"
        )

        self.assertFalse(formule_seule["actif"])
        self.assertIn("formules standard seules", formule_seule["details"])
        self.assertFalse(formule_avec_marchandise["actif"])

    def test_fak_declenche_mais_fake_ne_declenche_pas_par_sous_chaine(self):
        fak = self.evaluer("FAK")
        fake = self.evaluer("FAKE LEATHER SHOES WITH RUBBER SOLES")

        self.assertTrue(fak["actif"])
        self.assertTrue(fak["causes"]["mot_vague"])
        self.assertFalse(fake["actif"])

    def test_mots_vagues_et_goods_sont_distingues(self):
        general_cargo = self.evaluer("GENERAL CARGO")
        general_cargo_accentue = self.evaluer("GÉNÉRAL CARGO")
        goods = self.evaluer("GOODS")
        household_goods = self.evaluer("HOUSEHOLD GOODS")

        self.assertTrue(general_cargo["actif"])
        self.assertTrue(general_cargo_accentue["actif"])
        self.assertFalse(goods["actif"])
        self.assertFalse(household_goods["actif"])

    def test_description_vide_declenche_mais_marchandise_precise_courte_ne_declenche_pas(self):
        vide = self.evaluer("")
        rice = self.evaluer("RICE")
        sugar = self.evaluer("SUGAR")
        cement = self.evaluer("CEMENT")

        self.assertTrue(vide["actif"])
        self.assertTrue(vide["causes"]["longueur"])
        self.assertFalse(rice["actif"])
        self.assertFalse(sugar["actif"])
        self.assertFalse(cement["actif"])

    def test_absence_de_lignes_est_non_evaluable_et_pas_favorable(self):
        resultat = evaluer_description_insuffisante(
            [],
            self.MOTS_CLEFS,
            self.FORMULES_STANDARD,
            self.SEUIL_LONGUEUR,
            self.MOTS_PRECIS_COURTS,
        )

        self.assertFalse(resultat["actif"])
        self.assertEqual(resultat["points"], 0)
        self.assertIn("Non évaluable", resultat["details"])
        self.assertTrue(resultat["causes"]["absence_ligne"])


class DeclarationTardiveTests(SimpleTestCase):
    ETA = datetime(2026, 11, 10, 12, 0, tzinfo=datetime_timezone.utc)

    def test_transmission_apres_eta_moins_vingt_quatre_heures_declenche(self):
        resultat = evaluer_declaration_tardive(
            datetime(2026, 11, 9, 12, 1, tzinfo=datetime_timezone.utc),
            self.ETA,
            24,
        )

        self.assertTrue(resultat["actif"])
        self.assertEqual(resultat["points"], 10)

    def test_transmission_a_l_echeance_ne_declenche_pas(self):
        resultat = evaluer_declaration_tardive(
            datetime(2026, 11, 9, 12, 0, tzinfo=datetime_timezone.utc),
            self.ETA,
            24,
        )

        self.assertFalse(resultat["actif"])
        self.assertEqual(resultat["points"], 0)

    def test_date_absente_est_non_evaluable(self):
        resultat = evaluer_declaration_tardive(None, self.ETA, 24)

        self.assertFalse(resultat["actif"])
        self.assertIn("Non évaluable", resultat["details"])


class PavillonARisqueTests(SimpleTestCase):
    STATUTS = {"FR": "WHITE", "LB": "GREY", "TG": "BLACK"}

    def test_liste_blanche_ne_declenche_pas(self):
        resultat = evaluer_pavillon_a_risque("fr", self.STATUTS)

        self.assertFalse(resultat["actif"])
        self.assertEqual(resultat["points"], 0)
        self.assertIn("liste blanche", resultat["details"])

    def test_liste_grise_declenche_dix_points(self):
        resultat = evaluer_pavillon_a_risque("LB", self.STATUTS)

        self.assertTrue(resultat["actif"])
        self.assertEqual(resultat["points"], 10)
        self.assertIn("liste grise", resultat["details"])

    def test_liste_noire_declenche_vingt_points(self):
        resultat = evaluer_pavillon_a_risque("TG", self.STATUTS)

        self.assertTrue(resultat["actif"])
        self.assertEqual(resultat["points"], 20)
        self.assertIn("liste noire", resultat["details"])

    def test_code_absent_ou_non_reference_est_non_evaluable(self):
        for code in ("", None, "ZZ"):
            with self.subTest(code=code):
                resultat = evaluer_pavillon_a_risque(code, self.STATUTS)

                self.assertFalse(resultat["actif"])
                self.assertEqual(resultat["points"], 0)
                self.assertIn("Non évaluable", resultat["details"])


class MarchandiseSensibleTests(SimpleTestCase):
    @staticmethod
    def dgx(classe, numero_onu):
        return SimpleNamespace(classe=classe, numero_onu=numero_onu)

    def test_declaration_dgx_declenche_vingt_points(self):
        resultat = evaluer_marchandise_sensible([self.dgx("3", "1263")])

        self.assertTrue(resultat["actif"])
        self.assertEqual(resultat["points"], 20)
        self.assertIn("DGX", resultat["details"])

    def test_absence_de_dgx_ne_penalise_pas_la_description(self):
        resultat = evaluer_marchandise_sensible([])

        self.assertFalse(resultat["actif"])
        self.assertEqual(resultat["points"], 0)
        self.assertIn("Aucune déclaration DGX", resultat["details"])

    def test_source_dgx_absente_est_non_evaluable(self):
        resultat = evaluer_marchandise_sensible(None)

        self.assertFalse(resultat["actif"])
        self.assertEqual(resultat["points"], 0)
        self.assertIn("Non évaluable", resultat["details"])


class ActeurOpaqueTests(SimpleTestCase):
    @staticmethod
    def partie(nom="", identifiant_source="", adresse=None):
        return SimpleNamespace(
            nom=nom,
            identifiant_source=identifiant_source,
            adresse=[] if adresse is None else adresse,
        )

    def test_to_order_sans_notify_exploitable_declenche_dix_points(self):
        resultat = evaluer_acteur_opaque(self.partie("TO ORDER OF SHIPPER"), [])

        self.assertTrue(resultat["actif"])
        self.assertEqual(resultat["points"], 10)

    def test_to_order_avec_notify_nomme_ne_declenche_pas(self):
        resultat = evaluer_acteur_opaque(
            self.partie("TO ORDER"),
            [self.partie("TRANSITAIRE IDENTIFIE")],
        )

        self.assertFalse(resultat["actif"])
        self.assertEqual(resultat["points"], 0)
        self.assertIn("Notify Party exploitable", resultat["details"])

    def test_notify_vide_ne_neutralise_pas_to_order(self):
        resultat = evaluer_acteur_opaque(self.partie("TO THE ORDER OF BANK"), [self.partie()])

        self.assertTrue(resultat["actif"])
        self.assertEqual(resultat["points"], 10)

    def test_consignataire_identifie_ne_declenche_pas(self):
        resultat = evaluer_acteur_opaque(self.partie("IMPORTATEUR SA"), [])

        self.assertFalse(resultat["actif"])
        self.assertEqual(resultat["points"], 0)

    def test_consignataire_absent_est_non_evaluable(self):
        resultat = evaluer_acteur_opaque(None, [])

        self.assertFalse(resultat["actif"])
        self.assertEqual(resultat["points"], 0)
        self.assertIn("Non évaluable", resultat["details"])


class IncoherenceMassesTests(SimpleTestCase):
    @staticmethod
    def conteneur(identifiant, poids_brut_kg, tare_kg):
        return SimpleNamespace(pk=identifiant, numero=identifiant, poids_brut_kg=poids_brut_kg, tare_kg=tare_kg)

    @staticmethod
    def ligne(conteneur_id, poids_net_kg):
        return SimpleNamespace(conteneur_id=conteneur_id, poids_net_kg=poids_net_kg)

    def test_somme_de_toutes_les_marchandises_coherente_ne_declenche_pas(self):
        conteneur = self.conteneur("CONT-1", Decimal("1500"), Decimal("500"))
        resultat = evaluer_incoherence_masses(
            [conteneur],
            [self.ligne("CONT-1", Decimal("400")), self.ligne("CONT-1", Decimal("600"))],
        )

        self.assertFalse(resultat["actif"])
        self.assertEqual(resultat["points"], 0)

    def test_ecart_strictement_superieur_a_cinq_cents_kg_declenche(self):
        conteneur = self.conteneur("CONT-1", Decimal("2001"), Decimal("500"))
        resultat = evaluer_incoherence_masses(
            [conteneur],
            [self.ligne("CONT-1", Decimal("1000"))],
        )

        self.assertTrue(resultat["actif"])
        self.assertEqual(resultat["points"], 10)
        self.assertIn("501", resultat["details"])

    def test_ecart_egal_a_cinq_cents_kg_ne_declenche_pas(self):
        conteneur = self.conteneur("CONT-1", Decimal("2000"), Decimal("500"))
        resultat = evaluer_incoherence_masses(
            [conteneur],
            [self.ligne("CONT-1", Decimal("1000"))],
        )

        self.assertFalse(resultat["actif"])
        self.assertEqual(resultat["points"], 0)

    def test_poids_manquant_est_non_evaluable_et_pas_favorable(self):
        conteneur = self.conteneur("CONT-1", Decimal("1500"), Decimal("500"))
        resultat = evaluer_incoherence_masses(
            [conteneur],
            [self.ligne("CONT-1", None)],
        )

        self.assertFalse(resultat["actif"])
        self.assertEqual(resultat["points"], 0)
        self.assertIn("Non évaluable", resultat["details"])

    def test_anomalie_confirmee_n_est_pas_masquee_par_un_autre_conteneur_incomplet(self):
        resultat = evaluer_incoherence_masses(
            [
                self.conteneur("CONT-ANOMALIE", Decimal("2001"), Decimal("500")),
                self.conteneur("CONT-INCOMPLET", Decimal("1500"), Decimal("500")),
            ],
            [
                self.ligne("CONT-ANOMALIE", Decimal("1000")),
                self.ligne("CONT-INCOMPLET", None),
            ],
        )

        self.assertTrue(resultat["actif"])
        self.assertEqual(resultat["points"], 10)


class AgregationScoreTests(SimpleTestCase):
    def test_les_quatre_orientations_respectent_les_bornes_validees(self):
        attendus = (
            (0, "faible", "vert", "verte"),
            (29, "faible", "vert", "verte"),
            (30, "modere", "jaune", "jaune"),
            (49, "modere", "jaune", "jaune"),
            (50, "eleve", "orange", "orange"),
            (74, "eleve", "orange", "orange"),
            (75, "critique", "rouge", "rouge"),
            (100, "critique", "rouge", "rouge"),
        )
        for score, niveau, couleur, voie in attendus:
            with self.subTest(score=score):
                orientation = orienter_score(score)
                self.assertEqual(orientation["niveau"], niveau)
                self.assertEqual(orientation["couleur"], couleur)
                self.assertEqual(orientation["voie"], voie)
                self.assertTrue(orientation["actions_recommandees"])

    def test_synergie_est_limitee_au_meme_conteneur_et_le_score_est_plafonne(self):
        self.assertEqual(
            calculer_synergie_description_dgx({"CONT-1"}, {"CONT-2"}),
            [],
        )
        synergies = calculer_synergie_description_dgx({"CONT-1"}, {"CONT-1"})
        self.assertEqual(synergies[0]["points"], 10)

        score, plafonne = plafonner_score(100 + synergies[0]["points"])
        self.assertEqual(score, 100)
        self.assertTrue(plafonne)
