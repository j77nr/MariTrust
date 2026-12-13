from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Utilisateur
from declarations.models import (
    AvisPrealable,
    Connaissement,
    Declaration,
    ErreurImport,
    ImportManifest,
    Navire,
    NotificationManifesteAgent,
    Operateur,
    PortEscale,
    RevueConnaissement,
    TraitementImportManifest,
)
from scoring.models import (
    AlertePrioritaire,
    Critere,
    EvaluationBL,
    LectureAlertePrioritaire,
    ResultatCritere,
)


class EspaceAgentTests(TestCase):
    def setUp(self):
        self.agent = Utilisateur.objects.create_user(
            username="agent-test", password="Agent-test-2026", role="agent"
        )
        self.admin = Utilisateur.objects.create_user(
            username="admin-test", password="Admin-test-2026", role="admin"
        )
        self.declarant = Utilisateur.objects.create_user(
            username="declarant-test", password="Declarant-test-2026", role="declarant"
        )

    def test_agent_et_admin_peuvent_acceder_a_la_supervision(self):
        for utilisateur in (self.agent, self.admin):
            with self.subTest(role=utilisateur.role):
                self.client.force_login(utilisateur)
                response = self.client.get(reverse("espace_agent"))
                self.assertRedirects(response, reverse("evaluations_manifestes_agent"))

    def test_declarant_ne_peut_pas_acceder_a_la_supervision(self):
        self.client.force_login(self.declarant)

        response = self.client.get(reverse("espace_agent"))

        self.assertEqual(response.status_code, 403)

    def test_visiteur_non_connecte_est_redirige_vers_la_connexion(self):
        response = self.client.get(reverse("espace_agent"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])

    def test_ancienne_url_agent_mene_au_centre_des_evaluations_bl(self):
        self.client.force_login(self.agent)

        response = self.client.get(reverse("espace_agent"), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Vue d’ensemble des arrivées")


class EvaluationsManifestesAgentTests(TestCase):
    def setUp(self):
        self.agent = Utilisateur.objects.create_user(
            username="agent-manifestes", password="Agent-test-2026", role="agent"
        )
        self.declarant = Utilisateur.objects.create_user(
            username="declarant-manifestes", password="Declarant-test-2026", role="declarant"
        )
        self.admin = Utilisateur.objects.create_user(
            username="admin-manifestes", password="test-password", role="admin"
        )
        self.manifeste = ImportManifest.objects.create(
            nom_fichier="manifest-test.xml",
            empreinte_sha256="a" * 64,
            contenu_xml="<Interchanges/>",
        )
        navire = Navire.objects.create(
            nom="Navire manifeste",
            numero_imo="9074729",
            pavillon_actuel="FR",
        )
        avis = AvisPrealable.objects.create(
            import_manifest=self.manifeste,
            position=1,
            navire=navire,
            eta=timezone.now() + timedelta(days=2),
        )
        self.bl_vert = Connaissement.objects.create(
            avis_prealable=avis,
            numero_bl="BL-VERT",
            reference_sic="SIC-VERT",
        )
        self.bl_rouge = Connaissement.objects.create(
            avis_prealable=avis,
            numero_bl="BL-ROUGE",
            reference_sic="SIC-ROUGE",
            est_transit=True,
        )
        self.critere = Critere.objects.create(
            code="test_vue_manifestes",
            nom="Critère de test",
            categorie=Critere.Categorie.CARGAISON,
            poids=10,
        )
        self.evaluation_verte = EvaluationBL.objects.create(
            bl=self.bl_vert,
            score=20,
            niveau=EvaluationBL.Niveau.FAIBLE,
            couleur=EvaluationBL.Couleur.VERT,
            voie=EvaluationBL.Voie.VERTE,
            actions_recommandees=["Traitement normal recommandé."],
            nb_evalues=1,
            nb_total=1,
        )
        self.evaluation_rouge = EvaluationBL.objects.create(
            bl=self.bl_rouge,
            score=80,
            niveau=EvaluationBL.Niveau.CRITIQUE,
            couleur=EvaluationBL.Couleur.ROUGE,
            voie=EvaluationBL.Voie.ROUGE,
            actions_recommandees=["Examen approfondi recommandé."],
            nb_evalues=1,
            nb_total=1,
        )
        ResultatCritere.objects.create(
            evaluation=self.evaluation_rouge,
            critere=self.critere,
            etat=ResultatCritere.Etat.DECLENCHE,
            points=10,
            details={
                "variables": {"details": "Dépassement constaté."},
                "objets_concernes": [
                    {
                        "champ_xml": "equipement-mani@poids",
                        "valeur_observee": "40000",
                    }
                ],
            },
            reference_nom="ReferentielPoidsIso",
            reference_version="TEST_REFERENCE",
        )

    def test_agent_ne_voit_pas_de_repartitions_ni_de_tendances(self):
        self.client.force_login(self.agent)

        response = self.client.get(reverse("evaluations_manifestes_agent"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].object_list[0], self.evaluation_rouge)
        self.assertContains(response, "BL-ROUGE")
        self.assertContains(response, "9074729")
        self.assertContains(response, "SIC-ROUGE")
        self.assertContains(response, "Transit")
        self.assertContains(response, "Hors transit")
        self.assertNotIn("statistiques", response.context)
        self.assertNotIn("resumes_manifestes", response.context)
        self.assertNotContains(response, "Tendances opérationnelles")
        self.assertNotContains(response, "Répartition des BL")
        self.assertNotContains(response, "SCORE MOYEN")
        self.assertNotContains(response, "RETOUR")
        self.assertContains(response, 'data-partial-targets="#filtres-bl, #file-bl"')
        self.assertContains(response, "this.form.requestSubmit()")

    def test_dashboard_agent_ne_charge_pas_le_xml_brut_des_manifestes(self):
        self.client.force_login(self.agent)

        response = self.client.get(
            reverse("evaluations_manifestes_agent"),
            {"evaluation": self.evaluation_rouge.pk},
        )

        self.assertEqual(response.status_code, 200)
        manifeste = (
            response.context["selected_evaluation"]
            .bl.avis_prealable.import_manifest
        )
        self.assertIn("contenu_xml", manifeste.get_deferred_fields())
        manifeste_filtre = response.context["manifestes_filtres"][0]
        self.assertIn("contenu_xml", manifeste_filtre.get_deferred_fields())
        self.assertNotIn("statistiques", response.context)
        self.assertNotContains(response, "mt-stat-card-alert")

    def test_cloche_affiche_dix_imports_recents_sans_charger_le_xml(self):
        for index in range(11):
            manifeste = ImportManifest.objects.create(
                nom_fichier=f"manifeste-{index}.xml",
                empreinte_sha256=f"{index + 1:064x}",
                contenu_xml="<Interchanges/>",
            )
            NotificationManifesteAgent.objects.create(
                agent=self.agent,
                manifeste=manifeste,
            )
        self.client.force_login(self.agent)

        response = self.client.get(reverse("evaluations_manifestes_agent"))

        self.assertEqual(response.status_code, 200)
        notifications = response.context["notifications_manifestes"]
        self.assertEqual(len(notifications), 10)
        self.assertEqual(response.context["nombre_notifications_manifestes"], 11)
        self.assertTrue(
            all(
                "contenu_xml" in notification.manifeste.get_deferred_fields()
                for notification in notifications
            )
        )
        self.assertContains(response, "manifest-notifications-toggle")
        self.assertContains(response, "Nouveaux manifestes")

    def test_notification_de_manifeste_est_persistante_et_lisible_par_agent(self):
        autre_agent = Utilisateur.objects.create_user(
            username="autre-agent-notifications",
            password="Agent-test-2026",
            role="agent",
        )
        self.client.force_login(self.agent)
        premiere_page = self.client.get(reverse("evaluations_manifestes_agent"))
        self.assertEqual(premiere_page.context["nombre_notifications_manifestes"], 0)

        notification = NotificationManifesteAgent.objects.create(
            agent=self.agent,
            manifeste=self.manifeste,
        )
        notification_autre_agent = NotificationManifesteAgent.objects.create(
            agent=autre_agent,
            manifeste=self.manifeste,
        )
        etat = self.client.get(reverse("notifications_manifestes_agent"))
        self.assertEqual(etat.status_code, 200)
        self.assertEqual(etat.json()["count"], 1)
        self.assertEqual(etat.json()["notifications"][0]["nom_fichier"], "manifest-test.xml")
        response = self.client.get(reverse("evaluations_manifestes_agent"))
        self.assertEqual(response.context["nombre_notifications_manifestes"], 1)
        self.assertContains(response, "manifest-test.xml")
        response = self.client.post(reverse("lire_notifications_manifestes_agent"))

        self.assertRedirects(response, reverse("evaluations_manifestes_agent"))
        notification.refresh_from_db()
        notification_autre_agent.refresh_from_db()
        self.assertIsNotNone(notification.lue_le)
        self.assertIsNone(notification_autre_agent.lue_le)
        self.assertEqual(
            self.client.get(reverse("evaluations_manifestes_agent")).context[
                "nombre_notifications_manifestes"
            ],
            0,
        )
        self.assertEqual(
            self.client.get(reverse("notifications_manifestes_agent")).json()["count"],
            0,
        )
        self.client.force_login(autre_agent)
        self.assertEqual(
            self.client.get(reverse("notifications_manifestes_agent")).json()["count"],
            1,
        )

    def test_filtre_couleur_et_detail_ne_retennent_que_la_derniere_evaluation(self):
        ancienne = EvaluationBL.objects.create(
            bl=self.bl_vert,
            score=90,
            niveau=EvaluationBL.Niveau.CRITIQUE,
            couleur=EvaluationBL.Couleur.ROUGE,
            voie=EvaluationBL.Voie.ROUGE,
            nb_evalues=1,
            nb_total=1,
        )
        ancienne.calculee_le = self.evaluation_verte.calculee_le - timedelta(minutes=1)
        ancienne.save(update_fields=["calculee_le"])
        self.client.force_login(self.agent)

        response = self.client.get(
            reverse("evaluations_manifestes_agent"),
            {"couleur": "rouge", "evaluation": self.evaluation_rouge.pk},
        )

        self.assertEqual(list(response.context["page_obj"].object_list), [self.evaluation_rouge])
        self.assertEqual(response.context["selected_evaluation"], self.evaluation_rouge)
        self.assertContains(response, "Critère de test")
        self.assertContains(response, "Traçabilité et sources")
        self.assertContains(response, "ReferentielPoidsIso")
        self.assertContains(response, "equipement-mani@poids")

    def test_agent_recherche_un_bl_par_numero_reference_ou_imo(self):
        self.client.force_login(self.agent)

        response = self.client.get(
            reverse("evaluations_manifestes_agent"), {"q": "sic-rouge"}
        )

        self.assertEqual(response.context["recherche"], "sic-rouge")
        self.assertEqual(list(response.context["page_obj"].object_list), [self.evaluation_rouge])
        self.assertContains(response, 'placeholder="BL, IMO ou référence"')

        response = self.client.get(
            reverse("evaluations_manifestes_agent"), {"q": "9074729"}
        )
        self.assertEqual(response.context["page_obj"].paginator.count, 2)

    def test_agent_choisit_8_20_ou_50_bl_par_page(self):
        avis = self.bl_vert.avis_prealable
        for index in range(7):
            bl = Connaissement.objects.create(
                avis_prealable=avis,
                numero_bl=f"BL-PAGE-{index}",
            )
            EvaluationBL.objects.create(
                bl=bl,
                score=20,
                niveau=EvaluationBL.Niveau.FAIBLE,
                couleur=EvaluationBL.Couleur.VERT,
                voie=EvaluationBL.Voie.VERTE,
                nb_evalues=1,
                nb_total=1,
            )
        self.client.force_login(self.agent)

        response = self.client.get(reverse("evaluations_manifestes_agent"))

        self.assertEqual(response.context["par_page"], 8)
        self.assertEqual(response.context["page_obj"].paginator.per_page, 8)
        self.assertEqual(len(response.context["page_obj"].object_list), 8)
        self.assertIsNone(response.context["selected_evaluation"])
        self.assertContains(response, 'id="evaluation-modal"')
        self.assertNotContains(response, "ÉVALUATION SÉLECTIONNÉE")
        self.assertContains(response, "Résultats par page")
        self.assertContains(response, 'name="par_page"')
        self.assertContains(response, 'value="8"')
        self.assertContains(response, 'value="20"')
        self.assertContains(response, 'value="50"')

        response = self.client.get(reverse("evaluations_manifestes_agent"), {"par_page": "invalide"})
        self.assertEqual(response.context["par_page"], 8)
        self.assertEqual(response.context["page_obj"].paginator.per_page, 8)

    def test_agent_peut_trier_la_file_par_risque_manifeste_eta_ou_score(self):
        navire = self.bl_vert.avis_prealable.navire
        manifeste_recent = ImportManifest.objects.create(
            nom_fichier="manifest-recent.xml",
            empreinte_sha256="b" * 64,
            contenu_xml="<Interchanges/>",
        )
        manifeste_recent.recu_le = self.manifeste.recu_le + timedelta(hours=1)
        manifeste_recent.save(update_fields=["recu_le"])
        avis_recent = AvisPrealable.objects.create(
            import_manifest=manifeste_recent,
            position=1,
            navire=navire,
            eta=timezone.now() + timedelta(hours=1),
        )
        bl_recent = Connaissement.objects.create(
            avis_prealable=avis_recent,
            numero_bl="BL-RECENT",
        )
        evaluation_recente = EvaluationBL.objects.create(
            bl=bl_recent,
            score=60,
            niveau=EvaluationBL.Niveau.ELEVE,
            couleur=EvaluationBL.Couleur.ORANGE,
            voie=EvaluationBL.Voie.ORANGE,
            nb_evalues=1,
            nb_total=1,
        )
        self.client.force_login(self.agent)
        centre = reverse("evaluations_manifestes_agent")

        response = self.client.get(centre, {"tri": "score"})
        self.assertEqual(response.context["tri"], "score")
        self.assertEqual(response.context["page_obj"].object_list[0], self.evaluation_rouge)

        response = self.client.get(centre, {"tri": "eta"})
        self.assertEqual(response.context["tri"], "eta")
        self.assertEqual(response.context["page_obj"].object_list[0], evaluation_recente)

        response = self.client.get(centre, {"tri": "manifeste"})
        self.assertEqual(response.context["tri"], "manifeste")
        self.assertEqual(response.context["page_obj"].object_list[0], evaluation_recente)
        self.assertContains(response, "Risque prioritaire")
        self.assertContains(response, "Manifeste le plus récent")
        self.assertContains(response, "ETA la plus proche")
        self.assertContains(response, "Score décroissant")

    def test_agent_ne_voit_pas_de_synthese_statistique_par_manifeste(self):
        self.client.force_login(self.agent)

        response = self.client.get(reverse("evaluations_manifestes_agent"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Synthèse des manifestes")
        self.assertNotContains(response, "Répartition")
        self.assertNotContains(response, "score moyen")

    def test_pagination_reste_compacte_et_conserve_les_filtres(self):
        avis = self.bl_vert.avis_prealable
        for index in range(75):
            bl = Connaissement.objects.create(
                avis_prealable=avis,
                numero_bl=f"BL-PAGINATION-{index}",
            )
            EvaluationBL.objects.create(
                bl=bl,
                score=20,
                niveau=EvaluationBL.Niveau.FAIBLE,
                couleur=EvaluationBL.Couleur.VERT,
                voie=EvaluationBL.Voie.VERTE,
                nb_evalues=1,
                nb_total=1,
            )
        self.client.force_login(self.agent)

        response = self.client.get(
            reverse("evaluations_manifestes_agent"),
            {
                "q": "BL",
                "manifeste": str(self.manifeste.pk),
                "couleur": "vert",
                "periode": "7",
                "par_page": "8",
                "page": "5",
            },
        )

        self.assertEqual(response.context["page_obj"].number, 5)
        liens = response.context["page_links"]
        self.assertEqual(
            [lien.get("number") for lien in liens if not lien.get("ellipsis")],
            [1, 4, 5, 6, 10],
        )
        self.assertEqual(sum(lien.get("ellipsis", False) for lien in liens), 2)
        self.assertIn("q=BL", response.context["page_precedente_url"])
        self.assertIn(f"manifeste={self.manifeste.pk}", response.context["page_suivante_url"])
        self.assertNotIn("periode=", response.context["page_suivante_url"])
        self.assertContains(response, 'aria-current="page">5</a>')
        self.assertContains(response, "data-partial-link")

        premiere_page = self.client.get(
            reverse("evaluations_manifestes_agent"),
            {
                "q": "BL",
                "manifeste": str(self.manifeste.pk),
                "couleur": "vert",
                "par_page": "8",
                "page": "1",
            },
        )
        premiere_page_numbers = [
            lien.get("number")
            for lien in premiere_page.context["page_links"]
            if not lien.get("ellipsis")
        ]
        self.assertNotIn(0, premiere_page_numbers)
        self.assertEqual(premiere_page_numbers[0], 1)

    def test_un_clic_sur_un_bl_charge_son_dossier_dans_un_modal(self):
        self.client.force_login(self.agent)

        response = self.client.get(
            reverse("evaluations_manifestes_agent"),
            {"evaluation": self.evaluation_rouge.pk},
        )

        self.assertEqual(response.context["selected_evaluation"], self.evaluation_rouge)
        self.assertContains(response, 'id="evaluation-modal"')
        self.assertContains(response, "modal.show()")
        self.assertContains(response, "Fermer le dossier BL")
        self.assertContains(response, "fetch(url")
        self.assertContains(response, "data-retry-evaluation")
        self.assertContains(response, "mt-modal-skeleton")

    def test_agent_ne_recoit_aucune_donnee_analytique_meme_avec_un_filtre_periode(self):
        self.client.force_login(self.agent)

        response = self.client.get(reverse("evaluations_manifestes_agent"), {"periode": "7"})

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("statistiques", response.context)
        self.assertNotIn("periodes", response.context)
        self.assertNotContains(response, "Tendances opérationnelles")
        self.assertNotContains(response, "Évolution du score moyen")

    def test_detail_n_affiche_que_les_resultats_decisionnels_de_criteres_actifs(self):
        resultat = self.evaluation_rouge.resultats.get(critere=self.critere)
        resultat.decisionnel = False
        resultat.points = 0
        resultat.motif = "Résultat informatif à masquer."
        resultat.save(update_fields=["decisionnel", "points", "motif"])
        self.client.force_login(self.agent)

        response = self.client.get(
            reverse("evaluations_manifestes_agent"),
            {"evaluation": self.evaluation_rouge.pk},
        )

        self.assertNotContains(response, "Résultat informatif à masquer.")
        self.assertEqual(response.context["selected_evaluation"].nb_criteres_essentiels, 0)

        resultat.decisionnel = True
        resultat.save(update_fields=["decisionnel"])
        self.critere.actif = False
        self.critere.save(update_fields=["actif"])

        response = self.client.get(
            reverse("evaluations_manifestes_agent"),
            {"evaluation": self.evaluation_rouge.pk},
        )

        self.assertNotContains(response, "Critère de test")
        self.assertEqual(response.context["selected_evaluation"].nb_criteres_essentiels, 0)

    def test_declarant_ne_peut_pas_consulter_les_scores_des_bl(self):
        self.client.force_login(self.declarant)

        response = self.client.get(reverse("evaluations_manifestes_agent"))

        self.assertEqual(response.status_code, 403)


    def test_agent_peut_consulter_equasis_et_consigner_un_constat_sans_modifier_le_score(self):
        self.client.force_login(self.agent)
        score_before = self.evaluation_verte.score
        url = reverse("observation_equasis_agent", args=[self.bl_vert.pk])

        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Ouvrir Equasis")
        self.assertContains(page, "hors score")
        self.assertContains(page, f'value="{timezone.localdate().isoformat()}"')
        self.assertContains(
            page,
            f'href="{reverse("evaluations_manifestes_agent")}?evaluation={self.evaluation_verte.pk}"',
        )

        response = self.client.post(
            url,
            {
                "correspondance_imo": "confirmee",
                "constat_psc": "detention",
                "date_evenement": (timezone.localdate() - timedelta(days=1)).isoformat(),
                "autorite_source": "Abuja MoU",
                "date_consultation": timezone.localdate().isoformat(),
                "commentaire": "Détention rapportée à vérifier avec le dossier source.",
            },
        )

        self.assertRedirects(response, url)
        observation = self.bl_vert.observations_equasis.get()
        self.assertEqual(observation.agent, self.agent)
        self.assertEqual(observation.autorite_source, "Abuja MoU")
        self.evaluation_verte.refresh_from_db()
        self.assertEqual(self.evaluation_verte.score, score_before)
        self.assertEqual(EvaluationBL.objects.count(), 2)

    def test_constats_sont_ajoutes_a_l_historique_sans_ecraser_les_precedents(self):
        self.client.force_login(self.agent)
        url = reverse("observation_equasis_agent", args=[self.bl_vert.pk])
        payload = {
            "correspondance_imo": "confirmee",
            "constat_psc": "aucun_evenement",
            "date_evenement": "",
            "autorite_source": "",
            "date_consultation": timezone.localdate().isoformat(),
            "commentaire": "",
        }

        for _ in range(2):
            response = self.client.post(url, payload)
            self.assertRedirects(response, url)

        self.assertEqual(self.bl_vert.observations_equasis.count(), 2)

    def test_aucun_evenement_ignore_et_efface_les_details_evenement(self):
        self.client.force_login(self.agent)
        url = reverse("observation_equasis_agent", args=[self.bl_vert.pk])

        response = self.client.post(
            url,
            {
                "correspondance_imo": "confirmee",
                "constat_psc": "aucun_evenement",
                "date_evenement": (timezone.localdate() - timedelta(days=1)).isoformat(),
                "autorite_source": "Abuja MoU",
                "date_consultation": timezone.localdate().isoformat(),
                "commentaire": "Aucun événement pertinent trouvé.",
            },
        )

        self.assertRedirects(response, url)
        observation = self.bl_vert.observations_equasis.get()
        self.assertIsNone(observation.date_evenement)
        self.assertEqual(observation.autorite_source, "")

    def test_constat_de_detention_exige_un_imo_confirme_date_et_autorite(self):
        self.client.force_login(self.agent)
        url = reverse("observation_equasis_agent", args=[self.bl_vert.pk])

        response = self.client.post(
            url,
            {
                "correspondance_imo": "ambigue",
                "constat_psc": "detention",
                "date_evenement": "",
                "autorite_source": "",
                "date_consultation": timezone.localdate().isoformat(),
                "commentaire": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.bl_vert.observations_equasis.count(), 0)
        self.assertTrue(response.context["form"].has_error("correspondance_imo"))
        self.assertTrue(response.context["form"].has_error("date_evenement"))
        self.assertTrue(response.context["form"].has_error("autorite_source"))

    def test_admin_peut_consulter_et_declarant_est_refuse(self):
        url = reverse("observation_equasis_agent", args=[self.bl_vert.pk])
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 200)

        self.client.force_login(self.declarant)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {}).status_code, 403)


class AlertesPrioritairesAgentTests(TestCase):
    def setUp(self):
        self.agent = Utilisateur.objects.create_user(
            username="agent-alertes", password="Agent-test-2026", role="agent"
        )
        self.autre_agent = Utilisateur.objects.create_user(
            username="autre-agent-alertes", password="Agent-test-2026", role="agent"
        )
        self.declarant = Utilisateur.objects.create_user(
            username="declarant-alertes", password="Declarant-test-2026", role="declarant"
        )
        manifeste = ImportManifest.objects.create(
            nom_fichier="alerte.xml",
            empreinte_sha256="l" * 64,
            contenu_xml="<Interchanges/>",
        )
        avis = AvisPrealable.objects.create(import_manifest=manifeste, position=1)
        self.bl = Connaissement.objects.create(avis_prealable=avis, numero_bl="BL-ALERTE")
        self.evaluation = EvaluationBL.objects.create(
            bl=self.bl,
            score=80,
            niveau=EvaluationBL.Niveau.CRITIQUE,
            couleur=EvaluationBL.Couleur.ROUGE,
            voie=EvaluationBL.Voie.ROUGE,
            nb_evalues=1,
            nb_total=1,
        )
        self.alerte = AlertePrioritaire.objects.create(
            evaluation=self.evaluation,
            couleur=EvaluationBL.Couleur.ROUGE,
        )

    def test_agent_voit_et_peut_marquer_sa_propre_alerte_comme_lue(self):
        self.client.force_login(self.agent)
        centre = reverse("evaluations_manifestes_agent")

        response = self.client.get(centre)
        self.assertContains(response, "Alertes prioritaires")
        self.assertContains(response, "BL-ALERTE")
        self.assertContains(response, "Rouge")
        self.assertContains(response, 'id="alertes-count"')

        response = self.client.post(
            reverse("lire_alerte_prioritaire_agent", args=[self.alerte.pk])
        )
        self.assertRedirects(response, f"{centre}?evaluation={self.evaluation.pk}")
        self.assertTrue(
            LectureAlertePrioritaire.objects.filter(
                alerte=self.alerte, agent=self.agent
            ).exists()
        )

        response = self.client.get(centre)
        self.assertContains(response, "Aucune alerte prioritaire non lue.")

    def test_lecture_d_un_agent_ne_masque_pas_l_alerte_aux_autres_agents(self):
        LectureAlertePrioritaire.objects.create(alerte=self.alerte, agent=self.autre_agent)
        self.client.force_login(self.agent)

        response = self.client.get(reverse("evaluations_manifestes_agent"))

        self.assertContains(response, "BL-ALERTE")

    def test_declarant_ne_peut_pas_consulter_ni_marquer_une_alerte(self):
        self.client.force_login(self.declarant)

        self.assertEqual(self.client.get(reverse("evaluations_manifestes_agent")).status_code, 403)
        response = self.client.post(
            reverse("lire_alerte_prioritaire_agent", args=[self.alerte.pk])
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(LectureAlertePrioritaire.objects.exists())


class RevueConnaissementAgentTests(TestCase):
    """Le suivi humain d'un BL reste distinct du moteur de scoring."""

    def setUp(self):
        self.agent = Utilisateur.objects.create_user(
            username="agent-revue", password="Agent-test-2026", role="agent"
        )
        self.declarant = Utilisateur.objects.create_user(
            username="declarant-revue", password="Declarant-test-2026", role="declarant"
        )
        self.autre_agent = Utilisateur.objects.create_user(
            username="autre-agent-revue", password="Agent-test-2026", role="agent"
        )
        self.admin = Utilisateur.objects.create_user(
            username="admin-revue", password="Admin-test-2026", role="admin"
        )
        manifeste = ImportManifest.objects.create(
            nom_fichier="revue.xml",
            empreinte_sha256="r" * 64,
            contenu_xml="<Interchanges/>",
        )
        navire = Navire.objects.create(
            nom="Navire revue", numero_imo="9074729", pavillon_actuel="TG"
        )
        avis = AvisPrealable.objects.create(import_manifest=manifeste, position=1, navire=navire)
        self.bl = Connaissement.objects.create(avis_prealable=avis, numero_bl="BL-REVUE")
        self.evaluation = EvaluationBL.objects.create(
            bl=self.bl,
            score=80,
            niveau=EvaluationBL.Niveau.CRITIQUE,
            couleur=EvaluationBL.Couleur.ROUGE,
            voie=EvaluationBL.Voie.ROUGE,
            nb_evalues=1,
            nb_total=1,
        )

    def test_agent_prend_en_charge_un_bl_sans_modifier_son_score(self):
        self.client.force_login(self.agent)
        dashboard_url = reverse("evaluations_manifestes_agent")
        response = self.client.get(dashboard_url, {"evaluation": self.evaluation.pk})
        self.assertContains(response, "Suivi du dossier")
        self.assertContains(response, "Chronologie")
        self.assertContains(response, "À prendre en charge")
        self.assertContains(response, "Nouveau")

        response = self.client.post(
            reverse("revue_connaissement_agent", args=[self.bl.pk]),
            {
                "statut": RevueConnaissement.Statut.EN_EXAMEN,
                "commentaire": "Vérification documentaire demandée.",
            },
        )

        self.assertRedirects(response, f"{dashboard_url}?evaluation={self.evaluation.pk}")
        revue = RevueConnaissement.objects.get(connaissement=self.bl)
        self.assertEqual(revue.statut, RevueConnaissement.Statut.EN_EXAMEN)
        self.assertEqual(revue.responsable, self.agent)
        evenement = revue.evenements.get()
        self.assertEqual(evenement.statut_avant, RevueConnaissement.Statut.NOUVEAU)
        self.assertEqual(evenement.statut_apres, RevueConnaissement.Statut.EN_EXAMEN)
        self.assertEqual(evenement.commentaire, "Vérification documentaire demandée.")
        self.evaluation.refresh_from_db()
        self.assertEqual(self.evaluation.score, 80)
        self.assertEqual(EvaluationBL.objects.filter(bl=self.bl).count(), 1)

        response = self.client.get(dashboard_url, {"evaluation": self.evaluation.pk})
        self.assertContains(response, "En examen")
        self.assertContains(response, "Responsable")
        self.assertContains(response, "Vérification documentaire demandée.")

    def test_analyse_exige_une_prise_en_charge_prealable_et_historise_chaque_action(self):
        self.client.force_login(self.agent)
        url = reverse("revue_connaissement_agent", args=[self.bl.pk])

        # Le formulaire n'autorise pas une analyse validée depuis « Nouveau ».
        self.client.post(url, {"statut": RevueConnaissement.Statut.ANALYSE, "commentaire": ""})
        self.assertFalse(RevueConnaissement.objects.exists())

        self.client.post(
            url,
            {"statut": RevueConnaissement.Statut.EN_EXAMEN, "commentaire": "Pris en charge."},
        )
        self.client.post(
            url,
            {"statut": RevueConnaissement.Statut.ANALYSE, "commentaire": "Analyse terminée."},
        )
        revue = RevueConnaissement.objects.get(connaissement=self.bl)
        self.assertEqual(revue.statut, RevueConnaissement.Statut.ANALYSE)
        self.assertEqual(revue.evenements.count(), 2)
        self.assertEqual(
            list(revue.evenements.values_list("statut_apres", flat=True)),
            [RevueConnaissement.Statut.ANALYSE, RevueConnaissement.Statut.EN_EXAMEN],
        )

    def test_file_distingue_le_risque_du_suivi_humain_et_filtre_le_statut(self):
        """Un BL non revu reste « à traiter », même si son score existe déjà."""
        self.client.force_login(self.agent)
        centre = reverse("evaluations_manifestes_agent")

        response = self.client.get(centre)

        self.assertContains(response, "État de la file")
        self.assertContains(response, "À traiter")
        self.assertContains(response, "is-unassigned-priority")
        self.assertEqual(
            response.context["suivi_stats"][RevueConnaissement.Statut.NOUVEAU], 1
        )
        self.assertEqual(response.context["page_obj"].paginator.count, 1)

        RevueConnaissement.appliquer_action(
            connaissement=self.bl,
            auteur=self.agent,
            statut=RevueConnaissement.Statut.EN_EXAMEN,
            commentaire="Analyse commencée.",
        )
        response = self.client.get(centre, {"suivi": RevueConnaissement.Statut.EN_EXAMEN})

        self.assertContains(response, "En examen")
        self.assertContains(response, "BL-REVUE")
        self.assertEqual(response.context["suivi_filtre"], RevueConnaissement.Statut.EN_EXAMEN)
        self.assertEqual(
            response.context["suivi_stats"][RevueConnaissement.Statut.EN_EXAMEN], 1
        )
        self.assertEqual(response.context["page_obj"].paginator.count, 1)

        response = self.client.get(centre, {"suivi": RevueConnaissement.Statut.NOUVEAU})
        self.assertContains(response, "Aucun BL à afficher")
        self.assertEqual(response.context["page_obj"].paginator.count, 0)

    def test_agent_filtre_ses_bl_en_examen_et_ceux_analyses_par_lui(self):
        autre_bl = Connaissement.objects.create(
            avis_prealable=self.bl.avis_prealable,
            numero_bl="BL-AUTRE-AGENT",
        )
        EvaluationBL.objects.create(
            bl=autre_bl,
            score=60,
            niveau=EvaluationBL.Niveau.ELEVE,
            couleur=EvaluationBL.Couleur.ORANGE,
            voie=EvaluationBL.Voie.ORANGE,
            nb_evalues=1,
            nb_total=1,
        )
        bl_analyse = Connaissement.objects.create(
            avis_prealable=self.bl.avis_prealable,
            numero_bl="BL-ANALYSE-MOI",
        )
        bl_analyse_autre = Connaissement.objects.create(
            avis_prealable=self.bl.avis_prealable,
            numero_bl="BL-ANALYSE-AUTRE",
        )
        EvaluationBL.objects.create(
            bl=bl_analyse,
            score=40,
            niveau=EvaluationBL.Niveau.MODERE,
            couleur=EvaluationBL.Couleur.JAUNE,
            voie=EvaluationBL.Voie.JAUNE,
            nb_evalues=1,
            nb_total=1,
        )
        EvaluationBL.objects.create(
            bl=bl_analyse_autre,
            score=30,
            niveau=EvaluationBL.Niveau.MODERE,
            couleur=EvaluationBL.Couleur.JAUNE,
            voie=EvaluationBL.Voie.JAUNE,
            nb_evalues=1,
            nb_total=1,
        )

        RevueConnaissement.appliquer_action(
            connaissement=self.bl,
            auteur=self.agent,
            statut=RevueConnaissement.Statut.EN_EXAMEN,
            commentaire="Pris en charge par moi.",
        )
        RevueConnaissement.appliquer_action(
            connaissement=autre_bl,
            auteur=self.autre_agent,
            statut=RevueConnaissement.Statut.EN_EXAMEN,
            commentaire="Pris en charge par un autre Agent.",
        )
        RevueConnaissement.appliquer_action(
            connaissement=bl_analyse,
            auteur=self.agent,
            statut=RevueConnaissement.Statut.EN_EXAMEN,
            commentaire="Début de l'analyse.",
        )
        RevueConnaissement.appliquer_action(
            connaissement=bl_analyse,
            auteur=self.agent,
            statut=RevueConnaissement.Statut.ANALYSE,
            commentaire="Analyse terminée.",
        )
        RevueConnaissement.appliquer_action(
            connaissement=bl_analyse_autre,
            auteur=self.autre_agent,
            statut=RevueConnaissement.Statut.EN_EXAMEN,
            commentaire="Début de l'analyse par un autre Agent.",
        )
        RevueConnaissement.appliquer_action(
            connaissement=bl_analyse_autre,
            auteur=self.autre_agent,
            statut=RevueConnaissement.Statut.ANALYSE,
            commentaire="Analyse terminée par un autre Agent.",
        )

        self.client.force_login(self.agent)
        centre = reverse("evaluations_manifestes_agent")

        en_examen = self.client.get(
            centre,
            {"mes_dossiers": RevueConnaissement.Statut.EN_EXAMEN},
        )
        self.assertEqual(en_examen.status_code, 200)
        self.assertEqual(
            [evaluation.bl.numero_bl for evaluation in en_examen.context["page_obj"]],
            ["BL-REVUE"],
        )
        self.assertContains(en_examen, "En examen par moi")

        analyses = self.client.get(
            centre,
            {"mes_dossiers": RevueConnaissement.Statut.ANALYSE},
        )
        self.assertEqual(analyses.status_code, 200)
        self.assertEqual(
            [evaluation.bl.numero_bl for evaluation in analyses.context["page_obj"]],
            ["BL-ANALYSE-MOI"],
        )
        self.assertContains(analyses, "Analysés par moi")

    def test_filtre_personnel_est_reserve_aux_agents(self):
        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("evaluations_manifestes_agent"),
            {"mes_dossiers": RevueConnaissement.Statut.EN_EXAMEN},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["afficher_filtre_personnel"])
        self.assertEqual(response.context["page_obj"].paginator.count, 1)

    def test_analyse_depuis_le_modal_retourne_le_nouvel_etat_sans_redirection(self):
        """Le navigateur ferme le modal seulement après l'analyse validée."""
        self.client.force_login(self.agent)
        RevueConnaissement.appliquer_action(
            connaissement=self.bl,
            auteur=self.agent,
            statut=RevueConnaissement.Statut.EN_EXAMEN,
            commentaire="Analyse commencée.",
        )

        response = self.client.post(
            reverse("revue_connaissement_agent", args=[self.bl.pk]),
            {
                "statut": RevueConnaissement.Statut.ANALYSE,
                "commentaire": "Contrôle terminé.",
            },
            HTTP_X_REQUESTED_WITH="MariTrust-modal",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "ok": True,
                "evaluation_id": str(self.evaluation.pk),
                "statut": RevueConnaissement.Statut.ANALYSE,
                "libelle": "Analysé",
                "fermer_modal": True,
            },
        )
        self.assertEqual(
            RevueConnaissement.objects.get(connaissement=self.bl).statut,
            RevueConnaissement.Statut.ANALYSE,
        )

    def test_analyse_exige_une_conclusion(self):
        self.client.force_login(self.agent)
        RevueConnaissement.appliquer_action(
            connaissement=self.bl,
            auteur=self.agent,
            statut=RevueConnaissement.Statut.EN_EXAMEN,
            commentaire="Analyse commencée.",
        )

        response = self.client.post(
            reverse("revue_connaissement_agent", args=[self.bl.pk]),
            {"statut": RevueConnaissement.Statut.ANALYSE, "commentaire": ""},
            HTTP_X_REQUESTED_WITH="MariTrust-modal",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("conclusion", response.json()["message"])
        revue = RevueConnaissement.objects.get(connaissement=self.bl)
        self.assertEqual(revue.statut, RevueConnaissement.Statut.EN_EXAMEN)
        self.assertEqual(revue.evenements.count(), 1)

    def test_seul_le_responsable_agent_peut_modifier_un_dossier_pris_en_charge(self):
        RevueConnaissement.appliquer_action(
            connaissement=self.bl,
            auteur=self.agent,
            statut=RevueConnaissement.Statut.EN_EXAMEN,
            commentaire="Analyse commencée.",
        )
        url = reverse("revue_connaissement_agent", args=[self.bl.pk])

        self.client.force_login(self.autre_agent)
        response = self.client.post(
            url,
            {"statut": RevueConnaissement.Statut.ANALYSE, "commentaire": "Tentative."},
            HTTP_X_REQUESTED_WITH="MariTrust-modal",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("autre Agent", response.json()["message"])

        self.client.force_login(self.admin)
        response = self.client.get(
            reverse("evaluations_manifestes_agent"),
            {"evaluation": self.evaluation.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Consultation en lecture seule")
        self.assertFalse(response.context["selected_evaluation"].peut_modifier_revue)

        self.client.force_login(self.admin)
        response = self.client.post(
            url,
            {"statut": RevueConnaissement.Statut.ANALYSE, "commentaire": "Analyse contrôlée."},
            HTTP_X_REQUESTED_WITH="MariTrust-modal",
        )
        self.assertEqual(response.status_code, 403)
        revue = RevueConnaissement.objects.get(connaissement=self.bl)
        self.assertEqual(revue.statut, RevueConnaissement.Statut.EN_EXAMEN)
        self.assertEqual(revue.evenements.count(), 1)
        self.assertEqual(revue.responsable, self.agent)

    def test_prise_en_examen_depuis_le_modal_retourne_le_nouvel_etat_et_ferme_le_modal(self):
        self.client.force_login(self.agent)

        response = self.client.post(
            reverse("revue_connaissement_agent", args=[self.bl.pk]),
            {
                "statut": RevueConnaissement.Statut.EN_EXAMEN,
                "commentaire": "Prise en charge de l'analyse.",
            },
            HTTP_X_REQUESTED_WITH="MariTrust-modal",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "ok": True,
                "evaluation_id": str(self.evaluation.pk),
                "statut": RevueConnaissement.Statut.EN_EXAMEN,
                "libelle": "En examen",
                "fermer_modal": True,
            },
        )
        self.assertEqual(
            RevueConnaissement.objects.get(connaissement=self.bl).statut,
            RevueConnaissement.Statut.EN_EXAMEN,
        )

    def test_declarant_ne_peut_pas_modifier_la_revue_interne(self):
        self.client.force_login(self.declarant)

        response = self.client.post(
            reverse("revue_connaissement_agent", args=[self.bl.pk]),
            {"statut": RevueConnaissement.Statut.EN_EXAMEN, "commentaire": "Tentative."},
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(RevueConnaissement.objects.exists())


class EspaceDeclarantTests(TestCase):
    def setUp(self):
        self.declarant = Utilisateur.objects.create_user(
            username="declarant-espace", password="Declarant-test-2026", role="declarant"
        )
        self.agent = Utilisateur.objects.create_user(
            username="agent-espace", password="Agent-test-2026", role="agent"
        )
        self.admin = Utilisateur.objects.create_user(
            username="admin-espace", password="Admin-test-2026", role="admin"
        )

    def test_declarant_peut_acceder_a_son_espace_sans_voir_le_score(self):
        operateur = Operateur.objects.create(nom="Consignation espace", statut="connu")
        self.declarant.societe = operateur
        self.declarant.save(update_fields=["societe"])
        ImportManifest.objects.create(
            nom_fichier="manifest-declarant.xml",
            empreinte_sha256="b" * 64,
            contenu_xml="<Interchanges/>",
            deposant=self.declarant,
            operateur=operateur,
        )
        autre_societe = Operateur.objects.create(nom="Autre consignation", statut="connu")
        ImportManifest.objects.create(
            nom_fichier="manifeste-autre-societe.xml",
            empreinte_sha256="c" * 64,
            contenu_xml="<Interchanges/>",
            operateur=autre_societe,
        )
        self.client.force_login(self.declarant)

        response = self.client.get(reverse("espace_declarant"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "manifest-declarant.xml")
        self.assertContains(response, "Mes manifestes")
        self.assertContains(response, "Téléverser un manifeste")
        self.assertNotContains(response, "RETOUR")
        self.assertContains(response, 'data-partial-targets="#declarant-manifestes-list"')
        self.assertNotContains(response, "manifeste-autre-societe.xml")
        self.assertNotContains(response, "score")
        self.assertNotContains(response, ">73<")
        manifeste = response.context["manifestes_recents"][0]
        self.assertIn("contenu_xml", manifeste.get_deferred_fields())

    def test_declarant_sans_societe_ne_voit_pas_les_manifestes_sans_operateur(self):
        ImportManifest.objects.create(
            nom_fichier="manifeste-sans-operateur.xml",
            empreinte_sha256="n" * 64,
            contenu_xml="<Interchanges/>",
        )
        self.client.force_login(self.declarant)

        response = self.client.get(reverse("espace_declarant"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "manifeste-sans-operateur.xml")
        self.assertEqual(response.context["nombre_manifestes"], 0)

    def test_declarant_retrouve_tout_son_historique_par_pages_sans_voir_une_autre_societe(self):
        operateur = Operateur.objects.create(nom="Consignation historique", statut="connu")
        self.declarant.societe = operateur
        self.declarant.save(update_fields=["societe"])
        for index in range(9):
            ImportManifest.objects.create(
                nom_fichier=f"historique-{index}.xml",
                empreinte_sha256=str(index) * 64,
                contenu_xml="<Interchanges/>",
                deposant=self.declarant,
                operateur=operateur,
            )
        autre_societe = Operateur.objects.create(nom="Consignation étrangère", statut="connu")
        ImportManifest.objects.create(
            nom_fichier="historique-prive.xml",
            empreinte_sha256="x" * 64,
            contenu_xml="<Interchanges/>",
            operateur=autre_societe,
        )
        self.client.force_login(self.declarant)

        premiere_page = self.client.get(reverse("espace_declarant"))
        deuxieme_page = self.client.get(reverse("espace_declarant"), {"page": 2})

        self.assertEqual(premiere_page.status_code, 200)
        self.assertEqual(deuxieme_page.status_code, 200)
        self.assertEqual(len(premiere_page.context["manifestes_recents"]), 8)
        self.assertEqual(len(deuxieme_page.context["manifestes_recents"]), 1)
        self.assertEqual(premiere_page.context["nombre_manifestes"], 9)
        self.assertContains(premiere_page, "Historique de mes dépôts")
        self.assertContains(premiere_page, "?page=2")
        self.assertContains(premiere_page, "data-partial-link")
        self.assertNotContains(premiere_page, "historique-prive.xml")
        self.assertNotContains(deuxieme_page, "historique-prive.xml")

    def test_agent_et_admin_ne_peuvent_pas_acceder_a_l_espace_declarant(self):
        for utilisateur in (self.agent, self.admin):
            with self.subTest(role=utilisateur.role):
                self.client.force_login(utilisateur)
                response = self.client.get(reverse("espace_declarant"))
                self.assertEqual(response.status_code, 403)

    def test_declarant_consulte_uniquement_les_anomalies_de_son_manifeste(self):
        operateur = Operateur.objects.create(nom="Consignation anomalies", statut="connu")
        self.declarant.societe = operateur
        self.declarant.save(update_fields=["societe"])
        manifeste = ImportManifest.objects.create(
            nom_fichier="manifest-anomalie.xml",
            empreinte_sha256="e" * 64,
            contenu_xml="<Interchanges/>",
            deposant=self.declarant,
            operateur=operateur,
        )
        ErreurImport.objects.create(
            import_manifest=manifeste,
            niveau=ErreurImport.Niveau.ERREUR,
            etape="connaissement",
            chemin_xml="/Interchanges/MessageSet",
            message="Numéro de BL absent.",
        )
        self.client.force_login(self.declarant)

        response = self.client.get(reverse("erreurs_import_declarant", args=[manifeste.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Numéro de BL absent.")
        self.assertContains(response, "Journal de traitement")
        self.assertNotContains(response, "score")

    def test_declarant_recoit_l_etat_compact_de_ses_imports_en_cours(self):
        operateur = Operateur.objects.create(nom="Consignation progression", statut="connu")
        self.declarant.societe = operateur
        self.declarant.save(update_fields=["societe"])
        manifeste = ImportManifest.objects.create(
            nom_fichier="progression.xml",
            empreinte_sha256="p" * 64,
            contenu_xml="<Interchanges/>",
            operateur=operateur,
        )
        TraitementImportManifest.objects.create(
            import_manifest=manifeste,
            statut=TraitementImportManifest.Statut.EN_ATTENTE,
        )
        autre_operateur = Operateur.objects.create(nom="Consignation privée", statut="connu")
        autre = ImportManifest.objects.create(
            nom_fichier="prive.xml",
            empreinte_sha256="q" * 64,
            contenu_xml="<Interchanges/>",
            operateur=autre_operateur,
        )
        TraitementImportManifest.objects.create(import_manifest=autre)
        self.client.force_login(self.declarant)

        response = self.client.get(reverse("etat_imports_declarant"))

        self.assertEqual(response.status_code, 200)
        contenu = response.json()
        self.assertTrue(contenu["imports_en_cours"])
        self.assertEqual(len(contenu["imports"]), 1)
        self.assertEqual(contenu["imports"][0]["id"], str(manifeste.pk))
        self.assertEqual(contenu["imports"][0]["position_file"], 1)
        self.assertEqual(contenu["imports"][0]["statut_affichage"], "en_attente")

    def test_declarant_sans_societe_ne_recoit_pas_les_imports_sans_operateur(self):
        manifeste = ImportManifest.objects.create(
            nom_fichier="progression-sans-operateur.xml",
            empreinte_sha256="r" * 64,
            contenu_xml="<Interchanges/>",
        )
        TraitementImportManifest.objects.create(import_manifest=manifeste)
        self.client.force_login(self.declarant)

        response = self.client.get(reverse("etat_imports_declarant"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"imports": [], "imports_en_cours": False},
        )

    def test_declarant_sans_societe_ne_peut_pas_consulter_les_anomalies_sans_operateur(self):
        manifeste = ImportManifest.objects.create(
            nom_fichier="erreurs-sans-operateur.xml",
            empreinte_sha256="s" * 64,
            contenu_xml="<Interchanges/>",
        )
        ErreurImport.objects.create(
            import_manifest=manifeste,
            niveau=ErreurImport.Niveau.ERREUR,
            etape="connaissement",
            chemin_xml="/Interchanges/MessageSet",
            message="Anomalie réservée au traitement sans opérateur.",
        )
        self.client.force_login(self.declarant)

        response = self.client.get(
            reverse("erreurs_import_declarant", args=[manifeste.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_declarant_ne_peut_pas_consulter_les_anomalies_d_une_autre_societe(self):
        operateur = Operateur.objects.create(nom="Consignation propriétaire", statut="connu")
        manifeste = ImportManifest.objects.create(
            nom_fichier="manifest-prive.xml",
            empreinte_sha256="f" * 64,
            contenu_xml="<Interchanges/>",
            operateur=operateur,
        )
        autre_societe = Operateur.objects.create(nom="Consignation étrangère", statut="connu")
        self.declarant.societe = autre_societe
        self.declarant.save(update_fields=["societe"])
        self.client.force_login(self.declarant)

        response = self.client.get(reverse("erreurs_import_declarant", args=[manifeste.pk]))

        self.assertEqual(response.status_code, 404)

    def test_visiteur_non_connecte_est_redirige_vers_la_connexion(self):
        response = self.client.get(reverse("espace_declarant"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])


class EspaceAdminTests(TestCase):
    def setUp(self):
        self.admin = Utilisateur.objects.create_user(
            username="admin-dashboard", password="Admin-test-2026", role="admin"
        )
        self.agent = Utilisateur.objects.create_user(
            username="agent-dashboard", password="Agent-test-2026", role="agent"
        )
        self.declarant = Utilisateur.objects.create_user(
            username="declarant-dashboard", password="Declarant-test-2026", role="declarant"
        )
        self.critere = Critere.objects.create(
            code="poids_test",
            nom="Poids incohérent",
            categorie="cargaison",
            poids=25,
            description="Poids supérieur à la capacité déclarée.",
        )

    def test_administrateur_peut_acceder_aux_indicateurs_et_modifier_un_critere(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("espace_admin"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Manifestes importés")
        self.assertContains(response, 'class="mt-vigie-user mt-admin-user"')
        self.assertContains(response, 'class="mt-vigie-avatar"')
        self.assertContains(response, self.admin.username)
        self.assertNotContains(response, "/django-admin/")
        self.assertContains(response, "Poids incohérent")
        self.assertContains(response, "Poids supérieur à la capacité déclarée.")

        response = self.client.post(
            reverse("espace_admin"),
            {
                "criteres-TOTAL_FORMS": "1",
                "criteres-INITIAL_FORMS": "1",
                "criteres-MIN_NUM_FORMS": "0",
                "criteres-MAX_NUM_FORMS": "1000",
                "criteres-0-id": str(self.critere.pk),
                "criteres-0-poids": "42",
                "criteres-0-actif": "on",
            },
        )

        self.assertRedirects(response, reverse("espace_admin"))
        self.critere.refresh_from_db()
        self.assertEqual(self.critere.poids, 42)
        self.assertTrue(self.critere.actif)

    def test_indicateurs_administrateur_utilisent_les_imports_et_evaluations_bl(self):
        self.admin.is_staff = True
        self.admin.save(update_fields=["is_staff"])
        manifeste = ImportManifest.objects.create(
            nom_fichier="admin-import.xml",
            empreinte_sha256="d" * 64,
            contenu_xml="<Interchanges/>",
        )
        navire = Navire.objects.create(
            nom="Admin navire", numero_imo="9074822", pavillon_actuel="TG"
        )
        avis = AvisPrealable.objects.create(import_manifest=manifeste, position=1, navire=navire)
        bl = Connaissement.objects.create(avis_prealable=avis, numero_bl="BL-ADMIN")
        avis_sans_navire = AvisPrealable.objects.create(
            import_manifest=manifeste, position=2
        )
        Connaissement.objects.create(
            avis_prealable=avis_sans_navire, numero_bl="BL-ADMIN-SANS-PAVILLON"
        )
        evaluation = EvaluationBL.objects.create(
            bl=bl,
            score=80,
            niveau=EvaluationBL.Niveau.CRITIQUE,
            couleur=EvaluationBL.Couleur.ROUGE,
            voie=EvaluationBL.Voie.ROUGE,
            nb_evalues=1,
            nb_total=1,
        )
        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("espace_admin"),
            {"q": "BL-ADMIN", "couleur": EvaluationBL.Couleur.ROUGE},
        )

        self.assertEqual(response.context["manifestes_total"], 1)
        self.assertEqual(response.context["bl_importes_total"], 2)
        self.assertEqual(
            response.context["bl_par_pavillon"],
            [
                {"label": "Non renseigné", "total": 1, "pourcentage": 100},
                {"label": "TG", "total": 1, "pourcentage": 100},
            ],
        )
        self.assertEqual(response.context["bl_evalues_total"], 1)
        self.assertEqual(response.context["prioritaires_30j"], 1)
        self.assertEqual(
            [item.pk for item in response.context["evaluations_table"]],
            [evaluation.pk],
        )
        self.assertEqual(response.context["couleur_filtre_admin"], EvaluationBL.Couleur.ROUGE)
        self.assertEqual(
            response.context["manifestes_analyse"][0].analyse["bl_prioritaires"], 1
        )
        self.assertContains(response, "BL-ADMIN")
        self.assertContains(response, "Niveau moyen par manifeste")
        self.assertContains(response, f"?evaluation={evaluation.pk}")
        self.assertContains(response, "Tendance des imports")
        self.assertContains(response, "Répartition des orientations")
        self.assertContains(response, "BL importés par pavillon")
        self.assertContains(response, "Non renseigné")
        self.assertContains(response, "Flux observés")
        self.assertNotContains(response, "RETOUR")
        self.assertContains(response, 'data-partial-targets="#evaluations"')

        response = self.client.get(
            reverse("espace_admin"),
            {"q": "BL-ADMIN", "couleur": EvaluationBL.Couleur.VERT},
        )
        self.assertEqual(response.context["evaluations_table"], [])
        self.assertContains(response, "Aucune évaluation ne correspond aux filtres.")

    def test_niveau_moyen_par_manifeste_pondere_les_bl_calculables_et_garde_la_couverture(self):
        manifeste = ImportManifest.objects.create(
            nom_fichier="analyse-moyenne.xml",
            empreinte_sha256="v" * 64,
            contenu_xml="<Interchanges/>",
        )
        navire = Navire.objects.create(
            nom="Navire analyse moyenne",
            numero_imo="9074830",
            pavillon_actuel="TG",
        )
        avis = AvisPrealable.objects.create(
            import_manifest=manifeste,
            position=1,
            navire=navire,
        )
        bl_faible = Connaissement.objects.create(
            avis_prealable=avis,
            numero_bl="BL-MOYEN-FAIBLE",
        )
        bl_critique = Connaissement.objects.create(
            avis_prealable=avis,
            numero_bl="BL-MOYEN-CRITIQUE",
        )
        bl_non_calculable = Connaissement.objects.create(
            avis_prealable=avis,
            numero_bl="BL-MOYEN-NON-CALCULABLE",
        )
        Connaissement.objects.create(
            avis_prealable=avis,
            numero_bl="BL-MOYEN-EN-ATTENTE",
        )
        ancienne = EvaluationBL.objects.create(
            bl=bl_faible,
            score=100,
            niveau=EvaluationBL.Niveau.CRITIQUE,
            couleur=EvaluationBL.Couleur.ROUGE,
            voie=EvaluationBL.Voie.ROUGE,
            nb_evalues=1,
            nb_total=1,
        )
        EvaluationBL.objects.filter(pk=ancienne.pk).update(
            calculee_le=timezone.now() - timedelta(days=1)
        )
        EvaluationBL.objects.create(
            bl=bl_faible,
            score=20,
            niveau=EvaluationBL.Niveau.FAIBLE,
            couleur=EvaluationBL.Couleur.VERT,
            voie=EvaluationBL.Voie.VERTE,
            nb_evalues=1,
            nb_total=1,
        )
        EvaluationBL.objects.create(
            bl=bl_critique,
            score=80,
            niveau=EvaluationBL.Niveau.CRITIQUE,
            couleur=EvaluationBL.Couleur.ROUGE,
            voie=EvaluationBL.Voie.ROUGE,
            nb_evalues=1,
            nb_total=1,
        )
        EvaluationBL.objects.create(
            bl=bl_non_calculable,
            score=None,
            niveau=EvaluationBL.Niveau.NON_CALCULABLE,
            nb_evalues=0,
            nb_total=1,
        )
        self.client.force_login(self.admin)

        response = self.client.get(reverse("espace_admin"))

        analyse = next(
            item.analyse
            for item in response.context["manifestes_analyse"]
            if item.pk == manifeste.pk
        )
        self.assertEqual(analyse["score_moyen"], 50.0)
        self.assertEqual(analyse["niveau_moyen"], "Élevé")
        self.assertEqual(analyse["bl_total"], 4)
        self.assertEqual(analyse["bl_evalues"], 3)
        self.assertEqual(analyse["bl_calculables"], 2)
        self.assertEqual(analyse["bl_non_calculables"], 1)
        self.assertEqual(analyse["couverture"], 75)
        self.assertEqual(analyse["bl_prioritaires"], 1)
        self.assertContains(response, "analyse-moyenne.xml")
        self.assertContains(response, "BL pris en compte")
        self.assertContains(response, "75 %")

    def test_manifeste_sans_score_calculable_affiche_un_niveau_indisponible(self):
        manifeste = ImportManifest.objects.create(
            nom_fichier="sans-score.xml",
            empreinte_sha256="w" * 64,
            contenu_xml="<Interchanges/>",
        )
        navire = Navire.objects.create(
            nom="Navire sans score",
            numero_imo="9074848",
            pavillon_actuel="TG",
        )
        avis = AvisPrealable.objects.create(
            import_manifest=manifeste,
            position=1,
            navire=navire,
        )
        bl = Connaissement.objects.create(avis_prealable=avis, numero_bl="BL-SANS-SCORE")
        EvaluationBL.objects.create(
            bl=bl,
            score=None,
            niveau=EvaluationBL.Niveau.NON_CALCULABLE,
            nb_evalues=0,
            nb_total=1,
        )
        self.client.force_login(self.admin)

        response = self.client.get(reverse("espace_admin"))
        analyse = next(
            item.analyse
            for item in response.context["manifestes_analyse"]
            if item.pk == manifeste.pk
        )

        self.assertIsNone(analyse["score_moyen"])
        self.assertEqual(analyse["niveau_moyen"], "Non calculable")
        self.assertEqual(analyse["bl_non_calculables"], 1)
        self.assertContains(response, "Aucun score calculable")

    def test_administrateur_naccede_pas_au_backoffice_django(self):
        super_admin = Utilisateur.objects.create_superuser(
            username="super-admin-dashboard",
            email="superadmin@example.test",
            password="Super-admin-test-2026",
        )
        self.admin.is_staff = True
        self.admin.save(update_fields=["is_staff"])
        self.client.force_login(self.admin)
        urls_admin = (
            reverse("admin:accounts_utilisateur_changelist"),
            reverse("admin:declarations_operateur_changelist"),
            reverse("admin:scoring_referentielpoidsiso_changelist"),
        )
        for url in urls_admin:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn("/django-admin/login/", response["Location"])

        response = self.client.get(reverse("espace_admin"))
        self.assertContains(response, "Administrateur")
        self.assertNotContains(response, "Super-administrateur")
        self.assertNotContains(response, "/django-admin/")

        self.client.force_login(super_admin)
        for url in urls_admin:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_administrateur_ne_peut_pas_configurer_plus_de_100_points_actifs(self):
        second = Critere.objects.create(
            code="pavillon_test",
            nom="Pavillon de test",
            categorie="navire",
            poids=20,
        )
        criteres = list(Critere.objects.all())
        donnees = {
            "criteres-TOTAL_FORMS": str(len(criteres)),
            "criteres-INITIAL_FORMS": str(len(criteres)),
            "criteres-MIN_NUM_FORMS": "0",
            "criteres-MAX_NUM_FORMS": "1000",
        }
        for index, critere in enumerate(criteres):
            donnees.update(
                {
                    f"criteres-{index}-id": str(critere.pk),
                    f"criteres-{index}-poids": "60",
                    f"criteres-{index}-actif": "on",
                }
            )
        self.client.force_login(self.admin)

        response = self.client.post(reverse("espace_admin"), donnees)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ne peut pas dépasser 100 points")
        self.critere.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(self.critere.poids, 25)
        self.assertEqual(second.poids, 20)

    def test_agent_et_declarant_ne_peuvent_pas_acceder_a_l_administration(self):
        for utilisateur in (self.agent, self.declarant):
            with self.subTest(role=utilisateur.role):
                self.client.force_login(utilisateur)
                response = self.client.get(reverse("espace_admin"))
                self.assertEqual(response.status_code, 403)

    def test_visiteur_non_connecte_est_redirige_vers_la_connexion(self):
        response = self.client.get(reverse("espace_admin"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])
