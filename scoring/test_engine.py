from datetime import date, datetime, timezone as datetime_timezone
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

from declarations.models import (
    AvisPrealable,
    Connaissement,
    Conteneur,
    ImportManifest,
    LigneMarchandise,
    MarchandiseDangereuse,
    Navire,
    PartieManifeste,
    RevueConnaissement,
)
from declarations.services.import_antaser import importer_contenu
from scoring.models import (
    AlertePrioritaire,
    Critere,
    EvaluationBL,
    ReferentielMotsClefsVagues,
    ReferentielDelaisDouaniers,
    ReferentielPavillonsMou,
    ReferentielPoidsIso,
    ReferentielReglesDescription,
    ResultatCritere,
)
from scoring.services.moteur import EtatRegle, ResultatRegle, evaluer_bl


class MoteurScoringTests(TestCase):
    def setUp(self):
        # Les critères initiaux sont fournis par migration ; chaque test du
        # moteur isole néanmoins exactement les règles qu'il exerce.
        Critere.objects.all().delete()
        manifest = ImportManifest.objects.create(
            nom_fichier="test.xml",
            empreinte_sha256="0" * 64,
            contenu_xml="<Interchanges />",
        )
        avis = AvisPrealable.objects.create(import_manifest=manifest, position=1)
        self.bl = Connaissement.objects.create(avis_prealable=avis, numero_bl="BL-TEST")

    def ajouter_critere(self, code, poids=15, **kwargs):
        return Critere.objects.create(
            code=code,
            nom=code,
            categorie=Critere.Categorie.CARGAISON,
            poids=poids,
            **kwargs,
        )

    @staticmethod
    def resultat(etat, **kwargs):
        return ResultatRegle(etat=etat, **kwargs)

    def test_regle_declenchee_sur_trois_conteneurs_ne_compte_le_poids_qu_une_fois(self):
        critere = self.ajouter_critere("test_trois_conteneurs", poids=15)
        for numero in ("CONT-1", "CONT-2", "CONT-3"):
            Conteneur.objects.create(
                connaissement=self.bl,
                numero=numero,
                code_iso="45G1",
                poids_brut_kg=Decimal("40000"),
            )

        regle = lambda contexte: self.resultat(EtatRegle.DECLENCHE)
        with patch.dict("scoring.services.moteur.REGISTRE_REGLES", {critere.code: regle}):
            evaluation = evaluer_bl(self.bl)

        resultat = evaluation.resultats.get(critere=critere)
        self.assertEqual(resultat.points, 15)
        self.assertEqual(evaluation.score, 15)
        self.assertEqual(evaluation.nb_evalues, 1)

    def test_non_declenche_attribue_zero_et_compte_comme_evalue(self):
        critere = self.ajouter_critere("test_non_declenche")
        with patch.dict(
            "scoring.services.moteur.REGISTRE_REGLES",
            {critere.code: lambda contexte: self.resultat(EtatRegle.NON_DECLENCHE)},
        ):
            evaluation = evaluer_bl(self.bl)

        self.assertEqual(evaluation.score, 0)
        self.assertEqual(evaluation.nb_evalues, 1)
        self.assertEqual(evaluation.resultats.get().points, 0)
        self.assertFalse(
            RevueConnaissement.objects.filter(connaissement=self.bl).exists()
        )

    def test_score_vert_ne_remplace_pas_un_suivi_humain_existant(self):
        critere = self.ajouter_critere("test_vert_suivi_humain")
        revue = RevueConnaissement.objects.create(
            connaissement=self.bl,
            statut=RevueConnaissement.Statut.EN_EXAMEN,
        )
        with patch.dict(
            "scoring.services.moteur.REGISTRE_REGLES",
            {critere.code: lambda contexte: self.resultat(EtatRegle.NON_DECLENCHE)},
        ):
            evaluer_bl(self.bl)

        revue.refresh_from_db()
        self.assertEqual(revue.statut, RevueConnaissement.Statut.EN_EXAMEN)

    def test_non_evaluable_et_non_applicable_ne_donnent_pas_de_points(self):
        non_evaluable = self.ajouter_critere("test_non_evaluable")
        non_applicable = self.ajouter_critere("test_non_applicable")
        with patch.dict(
            "scoring.services.moteur.REGISTRE_REGLES",
            {
                non_evaluable.code: lambda contexte: self.resultat(
                    EtatRegle.NON_EVALUABLE, motif="donnée absente"
                ),
                non_applicable.code: lambda contexte: self.resultat(
                    EtatRegle.NON_APPLICABLE, motif="hors périmètre"
                ),
            },
        ):
            evaluation = evaluer_bl(self.bl)

        self.assertIsNone(evaluation.score)
        self.assertEqual(evaluation.niveau, EvaluationBL.Niveau.NON_CALCULABLE)
        self.assertEqual(evaluation.nb_evalues, 0)
        self.assertEqual(evaluation.nb_total, 1)
        self.assertEqual(
            set(evaluation.resultats.values_list("points", flat=True)), {0}
        )

    def test_template_details_reutilise_le_motif_d_une_regle_non_applicable(self):
        critere = self.ajouter_critere(
            "test_details_non_applicable",
            description_template="{details}",
        )
        with patch.dict(
            "scoring.services.moteur.REGISTRE_REGLES",
            {
                critere.code: lambda contexte: self.resultat(
                    EtatRegle.NON_APPLICABLE,
                    motif="aucun conteneur associé",
                )
            },
        ):
            evaluation = evaluer_bl(self.bl)

        resultat = evaluation.resultats.get(critere=critere)
        self.assertEqual(resultat.etat, ResultatCritere.Etat.NON_APPLICABLE)
        self.assertEqual(resultat.observation, "aucun conteneur associé")

    def test_critere_inactif_est_non_evaluable_sans_appeler_la_regle(self):
        critere = self.ajouter_critere(
            "test_inactif",
            actif=False,
            motif_inactif="désactivé par CMS",
            description_template="{variable_absente}",
        )
        regle = patch(
            "scoring.services.moteur.REGISTRE_REGLES",
            {critere.code: lambda contexte: self.fail("règle appelée")},
        )
        with regle:
            evaluation = evaluer_bl(self.bl)

        resultat = evaluation.resultats.get()
        self.assertEqual(resultat.etat, ResultatCritere.Etat.NON_EVALUABLE)
        self.assertEqual(resultat.motif, "désactivé par CMS")

    def test_critere_actif_non_enregistre_est_non_evaluable(self):
        critere = self.ajouter_critere("test_non_enregistre")
        evaluation = evaluer_bl(self.bl)

        resultat = evaluation.resultats.get(critere=critere)
        self.assertEqual(resultat.etat, ResultatCritere.Etat.NON_EVALUABLE)
        self.assertEqual(resultat.motif, "règle non implémentée")

    def test_exception_regle_capturee_et_regles_suivantes_executees(self):
        erreur = self.ajouter_critere("test_erreur")
        autre = self.ajouter_critere("test_autre")
        called = []

        def levee(contexte):
            raise RuntimeError("détail technique privé")

        def suivante(contexte):
            called.append(True)
            return self.resultat(EtatRegle.NON_DECLENCHE)

        with patch.dict(
            "scoring.services.moteur.REGISTRE_REGLES",
            {erreur.code: levee, autre.code: suivante},
        ):
            evaluation = evaluer_bl(self.bl)

        self.assertEqual(called, [True])
        self.assertEqual(evaluation.nb_total, 2)
        self.assertEqual(
            evaluation.resultats.get(critere=erreur).motif, "erreur technique"
        )

    def test_score_plafonne_a_cent_et_indicateur_est_positionne(self):
        criteres = [self.ajouter_critere(f"test_plafond_{i}", poids=60) for i in range(2)]
        regles = {
            critere.code: lambda contexte: self.resultat(EtatRegle.DECLENCHE)
            for critere in criteres
        }
        with patch.dict("scoring.services.moteur.REGISTRE_REGLES", regles):
            evaluation = evaluer_bl(self.bl)

        self.assertEqual(evaluation.score, 100)
        self.assertTrue(evaluation.plafonne)

    def test_seuils_de_niveau(self):
        for score, niveau, couleur, voie in (
            (29, EvaluationBL.Niveau.FAIBLE, EvaluationBL.Couleur.VERT, EvaluationBL.Voie.VERTE),
            (30, EvaluationBL.Niveau.MODERE, EvaluationBL.Couleur.JAUNE, EvaluationBL.Voie.JAUNE),
            (49, EvaluationBL.Niveau.MODERE, EvaluationBL.Couleur.JAUNE, EvaluationBL.Voie.JAUNE),
            (50, EvaluationBL.Niveau.ELEVE, EvaluationBL.Couleur.ORANGE, EvaluationBL.Voie.ORANGE),
            (74, EvaluationBL.Niveau.ELEVE, EvaluationBL.Couleur.ORANGE, EvaluationBL.Voie.ORANGE),
            (75, EvaluationBL.Niveau.CRITIQUE, EvaluationBL.Couleur.ROUGE, EvaluationBL.Voie.ROUGE),
        ):
            with self.subTest(score=score):
                critere = self.ajouter_critere(f"test_seuil_{score}", poids=score)
                regles = {
                    item.code: lambda contexte: self.resultat(EtatRegle.NON_DECLENCHE)
                    for item in Critere.objects.all()
                }
                regles[critere.code] = lambda contexte: self.resultat(
                    EtatRegle.DECLENCHE
                )
                with patch.dict(
                    "scoring.services.moteur.REGISTRE_REGLES",
                    regles,
                ):
                    evaluation = evaluer_bl(self.bl)
                self.assertEqual(evaluation.niveau, niveau)
                self.assertEqual(evaluation.couleur, couleur)
                self.assertEqual(evaluation.voie, voie)

    def test_alertes_prioritaires_sont_limitees_aux_entrees_en_priorite_et_aggravations(self):
        critere = self.ajouter_critere("test_alerte", poids=60)
        regles = {critere.code: lambda contexte: self.resultat(EtatRegle.DECLENCHE)}

        with patch.dict("scoring.services.moteur.REGISTRE_REGLES", regles):
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                premiere = evaluer_bl(self.bl)
            seconde = evaluer_bl(self.bl)
            critere.poids = 75
            critere.save(update_fields=["poids"])
            troisieme = evaluer_bl(self.bl)
            critere.poids = 40
            critere.save(update_fields=["poids"])
            quatrieme = evaluer_bl(self.bl)
            critere.poids = 75
            critere.save(update_fields=["poids"])
            recalcul_historique = evaluer_bl(self.bl, emettre_alerte=False)

        self.assertEqual(premiere.couleur, EvaluationBL.Couleur.ORANGE)
        self.assertEqual(seconde.couleur, EvaluationBL.Couleur.ORANGE)
        self.assertEqual(troisieme.couleur, EvaluationBL.Couleur.ROUGE)
        self.assertEqual(quatrieme.couleur, EvaluationBL.Couleur.JAUNE)
        self.assertEqual(recalcul_historique.couleur, EvaluationBL.Couleur.ROUGE)
        self.assertEqual(AlertePrioritaire.objects.count(), 2)
        self.assertEqual(
            list(AlertePrioritaire.objects.values_list("couleur", flat=True)),
            [EvaluationBL.Couleur.ROUGE, EvaluationBL.Couleur.ORANGE],
        )
        self.assertEqual(len(callbacks), 1)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                AlertePrioritaire.objects.create(
                    evaluation=quatrieme,
                    couleur=EvaluationBL.Couleur.JAUNE,
                )

    def _preparer_criteres_synergie(self):
        description = self.ajouter_critere("description_insuffisante", poids=10)
        sensible = self.ajouter_critere("marchandise_sensible", poids=20)
        ReferentielMotsClefsVagues.objects.create(
            mot_clef="GENERAL CARGO",
            langue="en",
            valid_from=date(2020, 1, 1),
            source_version="TEST_MOTS_SYNERGIE",
        )
        ReferentielReglesDescription.objects.create(
            seuil_longueur=4,
            formules_standard=[],
            mots_precis_courts=[],
            valid_from=date(2020, 1, 1),
            source_version="TEST_DESCRIPTION_SYNERGIE",
        )
        return description, sensible

    def test_synergie_description_et_dgx_meme_conteneur(self):
        description, sensible = self._preparer_criteres_synergie()
        conteneur = Conteneur.objects.create(connaissement=self.bl, numero="CONT-S1")
        LigneMarchandise.objects.create(
            connaissement=self.bl,
            conteneur=conteneur,
            position=1,
            description="GENERAL CARGO",
        )
        MarchandiseDangereuse.objects.create(conteneur=conteneur, classe="3", numero_onu="1263")

        evaluation = evaluer_bl(self.bl)

        self.assertEqual(evaluation.score, 40)
        self.assertEqual(
            {resultat.critere_id for resultat in evaluation.resultats.all()},
            {description.id, sensible.id},
        )
        self.assertEqual(evaluation.synergies[0]["points"], 10)

    def test_synergie_ne_combine_pas_deux_conteneurs_distincts(self):
        self._preparer_criteres_synergie()
        conteneur_description = Conteneur.objects.create(
            connaissement=self.bl,
            numero="CONT-DESCRIPTION",
        )
        conteneur_dgx = Conteneur.objects.create(connaissement=self.bl, numero="CONT-DGX")
        LigneMarchandise.objects.create(
            connaissement=self.bl,
            conteneur=conteneur_description,
            position=1,
            description="GENERAL CARGO",
        )
        MarchandiseDangereuse.objects.create(
            conteneur=conteneur_dgx,
            classe="3",
            numero_onu="1263",
        )

        evaluation = evaluer_bl(self.bl)

        self.assertEqual(evaluation.score, 30)
        self.assertEqual(evaluation.synergies, [])

    def test_aucun_critere_evaluable_donne_un_score_null(self):
        critere = self.ajouter_critere("test_seul_non_evaluable")
        with patch.dict(
            "scoring.services.moteur.REGISTRE_REGLES",
            {critere.code: lambda contexte: self.resultat(
                EtatRegle.NON_EVALUABLE, motif="donnée indisponible"
            )},
            clear=True,
        ):
            evaluation = evaluer_bl(self.bl)

        self.assertIsNone(evaluation.score)
        self.assertEqual(evaluation.niveau, EvaluationBL.Niveau.NON_CALCULABLE)

    def test_description_insuffisante_utilise_le_referentiel_valide(self):
        critere = self.ajouter_critere("description_insuffisante", poids=10)
        ReferentielMotsClefsVagues.objects.create(
            mot_clef="STC",
            langue="multi",
            valid_from=date(2020, 1, 1),
            source_version="TEST_MOTS",
        )
        ReferentielMotsClefsVagues.objects.create(
            mot_clef="GENERAL CARGO",
            langue="en",
            valid_from=date(2020, 1, 1),
            source_version="TEST_MOTS",
        )
        ReferentielReglesDescription.objects.create(
            seuil_longueur=4,
            formules_standard=[r"\bSAID\s+TO\s+CONTAIN\b", r"\bSTC\b"],
            mots_precis_courts=["RICE", "SUGAR", "CEMENT"],
            valid_from=date(2020, 1, 1),
            source_version="TEST_CALIBRATION",
        )
        LigneMarchandise.objects.create(
            connaissement=self.bl,
            position=1,
            description="SAID TO CONTAIN (STC) GENERAL CARGO",
        )

        evaluation = evaluer_bl(self.bl)

        resultat = evaluation.resultats.get(critere=critere)
        self.assertEqual(resultat.etat, ResultatCritere.Etat.DECLENCHE)
        self.assertEqual(resultat.points, 10)
        self.assertEqual(
            resultat.reference_nom,
            "ReferentielMotsClefsVagues + ReferentielReglesDescription",
        )
        self.assertIn("TEST_MOTS", resultat.reference_version)
        self.assertIn("TEST_CALIBRATION", resultat.reference_version)
        self.assertTrue(resultat.details["variables"]["causes"]["mot_vague"])

    def test_declaration_tardive_utilise_eta_moins_delai_du_referentiel(self):
        critere = self.ajouter_critere("declaration_tardive", poids=10)
        eta = datetime(2026, 11, 10, 12, 0, tzinfo=datetime_timezone.utc)
        self.bl.avis_prealable.eta = eta
        self.bl.avis_prealable.save(update_fields=["eta"])
        manifest = self.bl.avis_prealable.import_manifest
        manifest.date_transmission = datetime(
            2026, 11, 9, 12, 1, tzinfo=datetime_timezone.utc
        )
        manifest.save(update_fields=["date_transmission"])
        Conteneur.objects.create(
            connaissement=self.bl,
            numero="CONT-DELAI",
            code_iso="22G1",
        )
        ReferentielDelaisDouaniers.objects.create(
            code_transport="MARITIME_CONTAINER",
            libelle_transport="Maritime conteneurisé",
            delai_heures=24,
            point_reference="ETA",
            juridiction="EU",
            valid_from=date(2020, 1, 1),
            source_version="TEST_DELAIS",
        )

        evaluation = evaluer_bl(self.bl)

        resultat = evaluation.resultats.get(critere=critere)
        self.assertEqual(resultat.etat, ResultatCritere.Etat.DECLENCHE)
        self.assertEqual(resultat.points, 10)
        self.assertEqual(resultat.reference_nom, "ReferentielDelaisDouaniers")
        self.assertEqual(resultat.reference_version, "TEST_DELAIS")
        self.assertEqual(
            resultat.details["variables"]["code_transport"], "MARITIME_CONTAINER"
        )

    def test_critere_non_decisionnel_est_visible_mais_exclu_du_score(self):
        tardivete = self.ajouter_critere(
            "declaration_tardive",
            poids=10,
            decisionnel=False,
        )
        poids = self.ajouter_critere("poids_conteneur", poids=20)
        regles = {
            tardivete.code: lambda contexte: self.resultat(
                EtatRegle.DECLENCHE,
                variables={"details": "Date de transmission après le seuil."},
            ),
            poids.code: lambda contexte: self.resultat(EtatRegle.DECLENCHE),
        }

        with patch.dict("scoring.services.moteur.REGISTRE_REGLES", regles):
            evaluation = evaluer_bl(self.bl)

        resultat_tardivete = evaluation.resultats.get(critere=tardivete)
        self.assertEqual(resultat_tardivete.etat, ResultatCritere.Etat.DECLENCHE)
        self.assertFalse(resultat_tardivete.decisionnel)
        self.assertEqual(resultat_tardivete.points, 0)
        self.assertEqual(evaluation.score, 20)
        self.assertEqual(evaluation.nb_evalues, 1)
        self.assertEqual(evaluation.nb_total, 1)

    def test_pavillon_a_risque_utilise_le_referentiel_en_vigueur(self):
        critere = self.ajouter_critere("pavillon_a_risque", poids=20)
        navire = Navire.objects.create(
            nom="Navire de test",
            numero_imo="9074729",
            pavillon_actuel="TG",
        )
        self.bl.avis_prealable.navire = navire
        self.bl.avis_prealable.save(update_fields=["navire"])
        ReferentielPavillonsMou.objects.create(
            code_pavillon="TG",
            pays="Togo",
            statut_wgb="BLACK",
            valid_from=date(2020, 1, 1),
            source_version="TEST_PAVILLONS",
        )

        evaluation = evaluer_bl(self.bl)

        resultat = evaluation.resultats.get(critere=critere)
        self.assertEqual(resultat.etat, ResultatCritere.Etat.DECLENCHE)
        self.assertEqual(resultat.points, 20)
        self.assertEqual(resultat.reference_nom, "ReferentielPavillonsMou")
        self.assertEqual(resultat.reference_version, "TEST_PAVILLONS")

    def test_marchandise_sensible_declenche_uniquement_sur_dgx(self):
        critere = self.ajouter_critere("marchandise_sensible", poids=20)
        conteneur = Conteneur.objects.create(
            connaissement=self.bl,
            numero="CONT-DGX",
            code_iso="22G1",
        )
        MarchandiseDangereuse.objects.create(
            conteneur=conteneur,
            classe="3",
            numero_onu="1263",
        )

        evaluation = evaluer_bl(self.bl)

        resultat = evaluation.resultats.get(critere=critere)
        self.assertEqual(resultat.etat, ResultatCritere.Etat.DECLENCHE)
        self.assertEqual(resultat.points, 20)
        self.assertEqual(resultat.details["variables"]["nombre_declarations_dgx"], 1)

    def test_marchandise_sensible_ne_penalise_pas_friperie_sans_dgx(self):
        critere = self.ajouter_critere("marchandise_sensible", poids=20)
        LigneMarchandise.objects.create(
            connaissement=self.bl,
            position=1,
            description="FRIPERIE / USED CLOTHES",
        )

        evaluation = evaluer_bl(self.bl)

        resultat = evaluation.resultats.get(critere=critere)
        self.assertEqual(resultat.etat, ResultatCritere.Etat.NON_DECLENCHE)
        self.assertEqual(resultat.points, 0)

    def test_acteur_opaque_exige_to_order_sans_notify_exploitable(self):
        critere = self.ajouter_critere("acteur_opaque", poids=10)
        PartieManifeste.objects.create(
            connaissement=self.bl,
            role=PartieManifeste.Role.CONSIGNATAIRE,
            nom="TO ORDER",
        )

        evaluation = evaluer_bl(self.bl)

        resultat = evaluation.resultats.get(critere=critere)
        self.assertEqual(resultat.etat, ResultatCritere.Etat.DECLENCHE)
        self.assertEqual(resultat.points, 10)

    def test_incoherence_masses_utilise_la_somme_des_poids_nets(self):
        critere = self.ajouter_critere("incoherence_masses", poids=10)
        conteneur = Conteneur.objects.create(
            connaissement=self.bl,
            numero="CONT-MASSES",
            tare_kg=Decimal("500"),
            poids_brut_kg=Decimal("2001"),
        )
        LigneMarchandise.objects.create(
            connaissement=self.bl,
            conteneur=conteneur,
            position=1,
            poids_net_kg=Decimal("400"),
        )
        LigneMarchandise.objects.create(
            connaissement=self.bl,
            conteneur=conteneur,
            position=2,
            poids_net_kg=Decimal("600"),
        )

        evaluation = evaluer_bl(self.bl)

        resultat = evaluation.resultats.get(critere=critere)
        self.assertEqual(resultat.etat, ResultatCritere.Etat.DECLENCHE)
        self.assertEqual(resultat.points, 10)

    def test_observation_est_un_instantane_du_template(self):
        critere = self.ajouter_critere(
            "test_template",
            description_template="Poids observé : {poids} kg",
        )
        regle = lambda contexte: self.resultat(
            EtatRegle.DECLENCHE, variables={"poids": "40000"}
        )
        with patch.dict("scoring.services.moteur.REGISTRE_REGLES", {critere.code: regle}):
            evaluation = evaluer_bl(self.bl)

        critere.description_template = "Nouveau texte"
        critere.save(update_fields=["description_template"])
        self.assertEqual(
            evaluation.resultats.get().observation, "Poids observé : 40000 kg"
        )

    def test_reevaluation_conserve_l_historique_et_relit_le_poids(self):
        critere = self.ajouter_critere("test_historique", poids=15)
        with patch.dict(
            "scoring.services.moteur.REGISTRE_REGLES",
            {critere.code: lambda contexte: self.resultat(EtatRegle.DECLENCHE)},
        ):
            premiere = evaluer_bl(self.bl)
            critere.poids = 35
            critere.save(update_fields=["poids"])
            seconde = evaluer_bl(self.bl)

        self.assertNotEqual(premiere.pk, seconde.pk)
        self.assertEqual(EvaluationBL.objects.filter(bl=self.bl).count(), 2)
        self.assertEqual(premiere.resultats.get().points, 15)
        self.assertEqual(seconde.resultats.get().points, 35)


class IntegrationMoteurScoringTests(TestCase):
    XML = b"""<Interchanges><MessageSet><Messages><Notification><liste-apd><apd>
      <reference-mani sic="APD-TEST"/>
      <principal-mani-lieu>
        <principal-mani type="BL" num="BL-DEPASSE">
          <equipement-mani id="CONT-DEPASSE" code="45G1" poids="33000"/>
        </principal-mani>
        <principal-mani type="BL" num="BL-ISO-INCONNU">
          <equipement-mani id="CONT-INCONNU" code="99ZZ" poids="33000"/>
        </principal-mani>
      </principal-mani-lieu>
    </apd></liste-apd></Notification></Messages></MessageSet></Interchanges>"""

    def setUp(self):
        Critere.objects.all().delete()
        Critere.objects.create(
            code="poids_conteneur",
            nom="Poids excessif",
            categorie=Critere.Categorie.CARGAISON,
            poids=15,
        )
        ReferentielPoidsIso.objects.create(
            code_iso="45G1",
            type_conteneur="Conteneur fictif",
            poids_max_kg=32500,
            valid_from=date(2020, 1, 1),
            source_version="TEST",
        )

    def test_import_evalue_chaque_bl_et_inconnus_restent_non_evaluables(self):
        with self.captureOnCommitCallbacks(execute=True):
            importer_contenu(self.XML, "manifest-fictif.xml")

        depasse = EvaluationBL.objects.get(bl__numero_bl="BL-DEPASSE")
        inconnu = EvaluationBL.objects.get(bl__numero_bl="BL-ISO-INCONNU")
        self.assertEqual(EvaluationBL.objects.count(), 2)
        self.assertEqual(depasse.resultats.get().etat, ResultatCritere.Etat.DECLENCHE)
        self.assertEqual(depasse.resultats.get().points, 15)
        self.assertEqual(
            inconnu.resultats.get().etat, ResultatCritere.Etat.NON_EVALUABLE
        )
        self.assertIsNone(inconnu.score)

    def test_commande_recalcule_selon_option_tous(self):
        with self.captureOnCommitCallbacks(execute=True):
            importer_contenu(self.XML, "manifest-commande.xml")

        avant = EvaluationBL.objects.count()
        call_command("evaluer_bl")
        self.assertEqual(EvaluationBL.objects.count(), avant)

        call_command("evaluer_bl", "--tous")
        self.assertEqual(EvaluationBL.objects.count(), avant * 2)


class RapportReglesTests(TestCase):
    def setUp(self):
        self.manifeste = ImportManifest.objects.create(
            nom_fichier="rapport.xml",
            empreinte_sha256="f" * 64,
            contenu_xml="<Interchanges />",
        )
        avis = AvisPrealable.objects.create(import_manifest=self.manifeste, position=1)
        self.critere = Critere.objects.create(
            code="description_insuffisante",
            nom="Description insuffisante",
            categorie=Critere.Categorie.CARGAISON,
            poids=10,
        )
        self._ajouter_resultat(avis, ResultatCritere.Etat.DECLENCHE, {"longueur": True})
        self._ajouter_resultat(avis, ResultatCritere.Etat.DECLENCHE, {"mot_vague": True})
        self._ajouter_resultat(avis, ResultatCritere.Etat.NON_EVALUABLE, {"absence_ligne": True})

    def _ajouter_resultat(self, avis, etat, causes):
        bl = Connaissement.objects.create(
            avis_prealable=avis,
            numero_bl=f"BL-CONFIDENTIEL-{Connaissement.objects.count() + 1}",
        )
        evaluation = EvaluationBL.objects.create(
            bl=bl,
            score=10 if etat == ResultatCritere.Etat.DECLENCHE else None,
            niveau=EvaluationBL.Niveau.FAIBLE if etat == ResultatCritere.Etat.DECLENCHE else EvaluationBL.Niveau.NON_CALCULABLE,
            nb_evalues=1 if etat == ResultatCritere.Etat.DECLENCHE else 0,
            nb_total=1,
        )
        ResultatCritere.objects.create(
            evaluation=evaluation,
            critere=self.critere,
            etat=etat,
            points=10 if etat == ResultatCritere.Etat.DECLENCHE else 0,
            details={"variables": {"causes": causes, "details": "GENERAL CARGO"}},
        )

    def test_rapport_agrege_les_etats_et_ne_divulgue_pas_de_donnees_identifiantes(self):
        self.critere.decisionnel = False
        self.critere.save(update_fields=["decisionnel"])
        self.critere.resultats_moteur.update(decisionnel=False)
        sortie = StringIO()

        call_command("rapport_regles", "--manifeste", str(self.manifeste.pk), stdout=sortie)

        rapport = sortie.getvalue()
        self.assertIn("description_insuffisante (informatif — hors score)", rapport)
        self.assertIn(
            "description_insuffisante (informatif — hors score) : "
            "declenche=2 (66.7 %)",
            rapport,
        )
        self.assertIn("non_evaluable=1 (33.3 %)", rapport)
        self.assertIn("longueur=1 (33.3 %)", rapport)
        self.assertIn("mot_vague=1 (33.3 %)", rapport)
        self.assertIn("absence_ligne=1 (33.3 %)", rapport)
        self.assertIn("AVERTISSEMENT description_insuffisante", rapport)
        self.assertNotIn("BL-CONFIDENTIEL", rapport)
        self.assertNotIn("GENERAL CARGO", rapport)
