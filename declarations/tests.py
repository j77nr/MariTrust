from datetime import timedelta
from io import StringIO
import re
from unittest.mock import Mock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Utilisateur
from scoring.models import EvaluationBL, ResultatCritere
from scoring.services.moteur import evaluer_bl as evaluer_bl_original
from .models import (
    AvisPrealable,
    Connaissement,
    Conteneur,
    ErreurImport,
    ImportManifest,
    LigneMarchandise,
    MarchandiseDangereuse,
    NotificationManifesteAgent,
    Operateur,
    PartieManifeste,
    TraitementImportManifest,
)
from .services.import_antaser import (
    diffuser_nouveau_manifeste,
    executer_prochain_traitement,
    executer_traitement_import,
    importer_contenu,
    recevoir_contenu,
)
from .services import import_antaser


class DeclarationHistoriqueRedirectTests(TestCase):
    """Les anciens favoris manuels redirigent vers l'espace de dépôt XML."""

    def test_routes_historiques_redirigent_vers_mes_manifestes(self):
        for url_name in (
            "declarations:creer_declaration",
            "declarations:mes_declarations",
        ):
            with self.subTest(url_name=url_name):
                response = self.client.get(reverse(url_name))
                self.assertRedirects(
                    response,
                    reverse("espace_declarant"),
                    fetch_redirect_response=False,
                )


class ImportAntaserTests(TestCase):
    XML_PARTIEL = b'''<?xml version="1.0" encoding="ISO-8859-1"?>
<Interchanges id="INT-1" from="APLFW" to="ANTASER">
  <MessageSet id="MSG-1" date="03/11/2025 15:25:25">
    <Messages><Notification id="DAD-1" type="DAD" action="CREATE"><liste-apd>
      <apd>
        <reference-mani sic="APD-1" vaf="03/11/2025 15:24"/>
        <voyage-mani eta="04/11/2025 13:00" etd="02/11/2025 16:00" atp="ATP-1" sic="AHLC"/>
        <navire-mani nom="IONIKOS" pav="LB" lloyd="9397614"/>
        <principal-mani-lieu><principal-mani type="BL" arm="AHLC" num="BL-VALIDE" sic="DOC-1" transit="N" pia="Y">
          <equipement-mani id="FANU3635906" tare="3700" nb="1" code="45G1" poids="30950">
            <lmarchandise-mani sic="COV-1" eqd="FANU3635906" nb="330" code="PK" poids="27250"><description>FRIPERIE</description></lmarchandise-mani>
            <dgx-mani classe="3" un="1263"/>
          </equipement-mani>
          <lieux-mani first="TNRDS" last="MAPTM" pod="TNRDS" lastpod="TGLFW" fin="NENIM"/>
          <shipper-mani ids="PTY-1" nameaddress1="EXPEDITEUR" nameaddress2="ADRESSE"/>
          <consignee-mani ids="PTY-2" nameaddress1="TO ORDER"/>
          <notifyOne-mani ids="PTY-3" name1="NOTIFY VALIDE" name2="LOME"/>
        </principal-mani><principal-mani type="BL" num="" /></principal-mani-lieu>
      </apd>
    </liste-apd></Notification></Messages>
  </MessageSet>
</Interchanges>'''

    XML_SANS_CONTENEUR = b'''<Interchanges id="INT-2" from="APLFW" to="ANTASER">
      <MessageSet id="MSG-2" date="15/10/2025 17:04:22"><Messages>
        <Notification id="DAD-2" type="DAD" action="CREATE"><liste-apd><apd>
          <reference-mani sic="APD-2"/>
          <voyage-mani eta="08/10/2025 14:00"/>
          <navire-mani nom="NAVIRE" pav="PA" lloyd="9382085"/>
          <principal-mani-lieu><principal-mani type="BL" num="BL-SANS-CONTENEUR">
            <lmarchandise-mani sic="COV-2" nb="2" code="PK" poids="1000" poidsnet="900">
              <description>MARCHANDISE EN VRAC</description>
            </lmarchandise-mani>
          </principal-mani></principal-mani-lieu>
        </apd></liste-apd></Notification>
      </Messages></MessageSet>
    </Interchanges>'''

    def test_import_partiel_conserve_les_bl_valides_et_journalise_l_erreur(self):
        import_manifest = importer_contenu(self.XML_PARTIEL, "partiel.xml")

        self.assertEqual(import_manifest.statut, ImportManifest.Statut.PARTIEL)
        self.assertEqual(AvisPrealable.objects.count(), 1)
        self.assertEqual(Connaissement.objects.count(), 1)
        self.assertEqual(Conteneur.objects.count(), 1)
        self.assertEqual(LigneMarchandise.objects.count(), 1)
        self.assertEqual(MarchandiseDangereuse.objects.count(), 1)
        self.assertEqual(PartieManifeste.objects.count(), 3)
        self.assertEqual(ErreurImport.objects.count(), 1)

        conteneur = Conteneur.objects.get()
        self.assertEqual(conteneur.code_iso, "45G1")
        self.assertEqual(conteneur.tare_kg, 3700)

    def test_ligne_directe_sans_conteneur_est_importee(self):
        importer_contenu(self.XML_SANS_CONTENEUR, "sans-conteneur.xml")

        ligne = LigneMarchandise.objects.get()
        self.assertIsNone(ligne.conteneur)
        self.assertEqual(ligne.poids_declare_kg, 1000)
        self.assertEqual(ligne.poids_net_kg, 900)

    def test_meme_fichier_n_est_pas_importe_deux_fois(self):
        premier = importer_contenu(self.XML_SANS_CONTENEUR, "sans-conteneur.xml")
        second = importer_contenu(self.XML_SANS_CONTENEUR, "copie.xml")

        self.assertEqual(premier.pk, second.pk)
        self.assertEqual(ImportManifest.objects.count(), 1)
        self.assertEqual(Connaissement.objects.count(), 1)

    def test_reception_place_le_manifeste_en_file_avant_le_parsing_et_le_scoring(self):
        manifeste, traitement, cree = recevoir_contenu(
            self.XML_PARTIEL,
            "asynchrone.xml",
            lancer_worker_local=False,
        )

        self.assertTrue(cree)
        self.assertEqual(manifeste.statut, ImportManifest.Statut.RECU)
        self.assertEqual(traitement.statut, TraitementImportManifest.Statut.EN_ATTENTE)
        self.assertEqual(Connaissement.objects.count(), 0)

        self.assertTrue(executer_traitement_import(traitement.pk))
        manifeste.refresh_from_db()
        traitement.refresh_from_db()
        self.assertEqual(manifeste.statut, ImportManifest.Statut.PARTIEL)
        self.assertEqual(traitement.statut, TraitementImportManifest.Statut.TERMINE)
        self.assertEqual(traitement.bl_total, 1)
        self.assertEqual(traitement.bl_traites, 1)
        self.assertEqual(Connaissement.objects.count(), 1)

    def test_xml_invalide_est_signale_comme_echec_de_tache(self):
        manifeste, traitement, cree = recevoir_contenu(
            b"<Interchanges>", "invalide.xml", lancer_worker_local=False
        )

        self.assertTrue(cree)
        self.assertTrue(executer_traitement_import(traitement.pk))
        manifeste.refresh_from_db()
        traitement.refresh_from_db()

        self.assertEqual(manifeste.statut, ImportManifest.Statut.ECHEC)
        self.assertEqual(traitement.statut, TraitementImportManifest.Statut.ECHEC)
        self.assertEqual(traitement.phase, "Import interrompu")
        self.assertTrue(ErreurImport.objects.filter(import_manifest=manifeste).exists())

    def test_file_traite_plusieurs_manifestes_dans_l_ordre(self):
        premier, _, premier_cree = recevoir_contenu(
            self.XML_SANS_CONTENEUR,
            "premier-file.xml",
            lancer_worker_local=False,
        )
        second, _, second_cree = recevoir_contenu(
            self.XML_SANS_CONTENEUR.replace(b"INT-2", b"INT-3"),
            "second-file.xml",
            lancer_worker_local=False,
        )

        self.assertTrue(premier_cree)
        self.assertTrue(second_cree)
        self.assertTrue(executer_prochain_traitement())
        self.assertTrue(executer_prochain_traitement())
        premier.refresh_from_db()
        second.refresh_from_db()

        self.assertEqual(premier.traitement_asynchrone.statut, TraitementImportManifest.Statut.TERMINE)
        self.assertEqual(second.traitement_asynchrone.statut, TraitementImportManifest.Statut.TERMINE)

    def test_reprise_apres_interruption_rejoue_le_bl_sans_doublon(self):
        manifeste, traitement, _ = recevoir_contenu(
            self.XML_SANS_CONTENEUR,
            "interrompu-pendant-import.xml",
            lancer_worker_local=False,
        )
        importer_marchandise = import_antaser._importer_marchandise

        def interrompre_apres_import(*args, **kwargs):
            importer_marchandise(*args, **kwargs)
            raise KeyboardInterrupt

        with patch(
            "declarations.services.import_antaser._importer_marchandise",
            side_effect=interrompre_apres_import,
        ):
            with self.assertRaises(KeyboardInterrupt):
                executer_traitement_import(traitement.pk)

        traitement.refresh_from_db()
        self.assertEqual(traitement.statut, TraitementImportManifest.Statut.EN_COURS)
        self.assertEqual(AvisPrealable.objects.filter(import_manifest=manifeste).count(), 1)
        self.assertEqual(Connaissement.objects.count(), 0)
        self.assertEqual(LigneMarchandise.objects.count(), 0)

        TraitementImportManifest.objects.filter(pk=traitement.pk).update(
            heartbeat_le=timezone.now() - timedelta(hours=1)
        )

        self.assertTrue(executer_prochain_traitement())
        manifeste.refresh_from_db()
        traitement.refresh_from_db()
        self.assertEqual(manifeste.statut, ImportManifest.Statut.TERMINE)
        self.assertEqual(traitement.statut, TraitementImportManifest.Statut.TERMINE)
        self.assertEqual(AvisPrealable.objects.filter(import_manifest=manifeste).count(), 1)
        self.assertEqual(Connaissement.objects.count(), 1)
        self.assertEqual(LigneMarchandise.objects.count(), 1)

    def test_worker_ne_reprend_pas_un_traitement_avec_un_heartbeat_recent(self):
        _, traitement, _ = recevoir_contenu(
            self.XML_SANS_CONTENEUR,
            "traitement-actif.xml",
            lancer_worker_local=False,
        )
        maintenant = timezone.now()
        TraitementImportManifest.objects.filter(pk=traitement.pk).update(
            statut=TraitementImportManifest.Statut.EN_COURS,
            demarre_le=maintenant,
            heartbeat_le=maintenant,
        )

        self.assertFalse(executer_prochain_traitement())

        traitement.refresh_from_db()
        self.assertEqual(traitement.statut, TraitementImportManifest.Statut.EN_COURS)

    def test_reprise_pendant_scoring_ne_recree_pas_les_evaluations_validees(self):
        xml_deux_bls = self.XML_SANS_CONTENEUR.replace(
            b"</principal-mani></principal-mani-lieu>",
            b"</principal-mani><principal-mani type='BL' num='BL-2'/>"
            b"</principal-mani-lieu>",
        )
        manifeste, traitement, _ = recevoir_contenu(
            xml_deux_bls,
            "interrompu-pendant-scoring.xml",
            lancer_worker_local=False,
        )
        deja_evalue = False

        def interrompre_apres_premier_bl(bl, **kwargs):
            nonlocal deja_evalue
            if deja_evalue:
                raise KeyboardInterrupt
            deja_evalue = True
            return evaluer_bl_original(bl, **kwargs)

        with patch(
            "scoring.services.moteur.evaluer_bl",
            side_effect=interrompre_apres_premier_bl,
        ):
            with self.assertRaises(KeyboardInterrupt):
                executer_traitement_import(traitement.pk)

        traitement.refresh_from_db()
        self.assertEqual(traitement.phase, "Évaluation des BL")
        self.assertEqual(traitement.bl_traites, 1)
        bl_evalue = Connaissement.objects.get(evaluations__isnull=False)
        self.assertEqual(EvaluationBL.objects.filter(bl=bl_evalue).count(), 1)

        TraitementImportManifest.objects.filter(pk=traitement.pk).update(
            heartbeat_le=timezone.now() - timedelta(hours=1)
        )

        self.assertTrue(executer_prochain_traitement())
        manifeste.refresh_from_db()
        traitement.refresh_from_db()
        connaissements = list(Connaissement.objects.all())
        self.assertEqual(manifeste.statut, ImportManifest.Statut.TERMINE)
        self.assertEqual(traitement.statut, TraitementImportManifest.Statut.TERMINE)
        self.assertEqual(traitement.bl_traites, 2)
        for bl in connaissements:
            self.assertEqual(EvaluationBL.objects.filter(bl=bl).count(), 1)

    def test_echec_de_scoring_est_signale_et_les_autres_bls_sont_evalues(self):
        xml_deux_bls = self.XML_SANS_CONTENEUR.replace(
            b"</principal-mani></principal-mani-lieu>",
            b"</principal-mani><principal-mani type='BL' num='BL-2'/>"
            b"</principal-mani-lieu>",
        )
        manifeste, traitement, _ = recevoir_contenu(
            xml_deux_bls,
            "scoring-partiel.xml",
            lancer_worker_local=False,
        )
        bl_echoue = None

        def echouer_premier_bl(bl, **kwargs):
            nonlocal bl_echoue
            if bl_echoue is None:
                bl_echoue = bl.numero_bl
                raise RuntimeError("détail technique privé")
            return evaluer_bl_original(bl, **kwargs)

        with patch(
            "scoring.services.moteur.evaluer_bl",
            side_effect=echouer_premier_bl,
        ):
            self.assertTrue(executer_traitement_import(traitement.pk))

        manifeste.refresh_from_db()
        traitement.refresh_from_db()
        erreur = ErreurImport.objects.get(import_manifest=manifeste, etape="evaluation")
        bl_echoue_obj = Connaissement.objects.get(numero_bl=erreur.numero_bl)
        bl_reussi = Connaissement.objects.exclude(pk=bl_echoue_obj.pk).get()
        evaluation_non_calculable = EvaluationBL.objects.get(bl=bl_echoue_obj)
        self.assertEqual(manifeste.statut, ImportManifest.Statut.PARTIEL)
        self.assertEqual(traitement.statut, TraitementImportManifest.Statut.TERMINE)
        self.assertEqual(traitement.bl_traites, 2)
        self.assertEqual(erreur.numero_bl, bl_echoue)
        self.assertNotIn("détail technique privé", erreur.message)
        self.assertEqual(
            evaluation_non_calculable.niveau,
            EvaluationBL.Niveau.NON_CALCULABLE,
        )
        self.assertIsNone(evaluation_non_calculable.score)
        self.assertIsNone(evaluation_non_calculable.couleur)
        self.assertEqual(EvaluationBL.objects.filter(bl=bl_reussi).count(), 1)

        agent = Utilisateur.objects.create_user(
            username="agent-scoring-partiel",
            password="secret",
            role="agent",
        )
        self.client.force_login(agent)
        response = self.client.get(
            reverse("evaluations_manifestes_agent"),
            {"evaluation": evaluation_non_calculable.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Aucun score fiable n’a été produit")

    def test_notification_programmee_apres_commit_et_absente_pour_un_doublon(self):
        with patch(
            "declarations.services.import_antaser.diffuser_nouveau_manifeste"
        ) as diffuser:
            with self.captureOnCommitCallbacks(execute=True):
                manifeste, _, cree = recevoir_contenu(
                    self.XML_PARTIEL,
                    "premier.xml",
                    lancer_worker_local=False,
                )
                doublon, _, doublon_cree = recevoir_contenu(
                    self.XML_PARTIEL,
                    "copie.xml",
                    lancer_worker_local=False,
                )

        self.assertTrue(cree)
        self.assertFalse(doublon_cree)
        self.assertEqual(manifeste.pk, doublon.pk)
        diffuser.assert_called_once_with(manifeste.pk)

    def test_nouvel_import_cree_une_notification_pour_chaque_agent_actif(self):
        agents = [
            Utilisateur.objects.create_user(
                username=f"agent-notif-{index}",
                password="secret",
                role=Utilisateur.Role.AGENT,
            )
            for index in range(2)
        ]
        Utilisateur.objects.create_user(
            username="agent-inactif-notif",
            password="secret",
            role=Utilisateur.Role.AGENT,
            is_active=False,
        )
        Utilisateur.objects.create_user(
            username="admin-notif",
            password="secret",
            role=Utilisateur.Role.ADMIN,
        )

        manifeste, _, cree = recevoir_contenu(
            self.XML_PARTIEL,
            "notification-agents.xml",
            lancer_worker_local=False,
        )

        destinataires = set(
            NotificationManifesteAgent.objects.filter(
                manifeste=manifeste
            ).values_list("agent_id", flat=True)
        )
        self.assertTrue(cree)
        self.assertSetEqual(destinataires, {agent.pk for agent in agents})

    def test_diffusion_ne_contient_que_les_metadonnees_du_manifeste(self):
        manifeste = ImportManifest.objects.create(
            nom_fichier="confidentiel.xml",
            empreinte_sha256="b" * 64,
            contenu_xml="<Interchanges>secret</Interchanges>",
        )
        channel_layer = Mock()
        with (
            patch(
                "declarations.services.import_antaser.get_channel_layer",
                return_value=channel_layer,
            ),
            patch(
                "declarations.services.import_antaser.async_to_sync",
                side_effect=lambda method: method,
            ),
        ):
            diffuser_nouveau_manifeste(manifeste.pk)

        group_name, event = channel_layer.group_send.call_args.args
        self.assertEqual(group_name, "alertes_agents")
        self.assertEqual(event["type"], "manifeste.nouveau")
        self.assertEqual(event["manifeste"]["nom_fichier"], "confidentiel.xml")
        self.assertNotIn("contenu_xml", event["manifeste"])
        self.assertNotIn("secret", repr(event))


class TeleversementManifestTests(TestCase):
    """Le dépôt web rattache le fichier au compte et à la société connectés."""

    XML_VALIDE = b"""<?xml version='1.0' encoding='UTF-8'?>
    <Interchanges id='INT-WEB' from='TEST' to='ANTASER'>
      <MessageSet id='MSG-WEB' date='03/11/2025 15:25:25'><Messages/></MessageSet>
    </Interchanges>"""

    def setUp(self):
        self.societe = Operateur.objects.create(nom="Consignation dépôt", statut="connu")
        self.declarant = Utilisateur.objects.create_user(
            username="declarant-depot",
            password="secret",
            role="declarant",
            societe=self.societe,
        )
        self.agent = Utilisateur.objects.create_user(
            username="agent-depot", password="secret", role="agent"
        )

    def test_televersement_cree_un_import_auditable(self):
        self.client.force_login(self.declarant)
        fichier = SimpleUploadedFile("arrivee.xml", self.XML_VALIDE, content_type="application/xml")

        response = self.client.post(
            reverse("declarations:televerser_manifeste"), {"fichier": fichier}
        )

        self.assertRedirects(response, reverse("espace_declarant"))
        manifest = ImportManifest.objects.get()
        self.assertEqual(manifest.deposant, self.declarant)
        self.assertEqual(manifest.operateur, self.societe)
        self.assertEqual(manifest.nom_fichier, "arrivee.xml")
        self.assertEqual(
            manifest.traitement_asynchrone.statut,
            TraitementImportManifest.Statut.EN_ATTENTE,
        )

    def test_page_depot_affiche_la_zone_xml_et_un_bouton_retour(self):
        self.client.force_login(self.declarant)

        response = self.client.get(reverse("declarations:televerser_manifeste"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Fichier XML ANTASER")
        self.assertContains(response, "Choisir un fichier")
        self.assertNotContains(response, "Les lignes invalides sont signalées")
        self.assertContains(response, 'data-upload-dropzone')
        self.assertContains(response, "10 Mo max.")
        self.assertContains(response, "Retour")
        self.assertContains(response, reverse("espace_declarant"))

    def test_televersement_valide_passe_avec_un_jeton_csrf_frais(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.declarant)
        url = reverse("declarations:televerser_manifeste")
        page = client.get(url)

        self.assertEqual(page.status_code, 200)
        self.assertIn("no-store", page.headers["Cache-Control"])
        csrf_token = re.search(
            rb'name="csrfmiddlewaretoken" value="([^"]+)"',
            page.content,
        ).group(1).decode()
        fichier = SimpleUploadedFile(
            "arrivee.xml", self.XML_VALIDE, content_type="application/xml"
        )

        response = client.post(
            url,
            {"csrfmiddlewaretoken": csrf_token, "fichier": fichier},
        )

        self.assertRedirects(response, reverse("espace_declarant"))
        self.assertEqual(ImportManifest.objects.count(), 1)

    def test_rejet_csrf_affiche_une_marche_a_suivre(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.declarant)
        url = reverse("declarations:televerser_manifeste")
        client.get(url)
        fichier = SimpleUploadedFile(
            "arrivee.xml", self.XML_VALIDE, content_type="application/xml"
        )

        response = client.post(url, {"fichier": fichier})

        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "Recharger le formulaire", status_code=403)
        self.assertEqual(ImportManifest.objects.count(), 0)

    def test_fichier_non_xml_est_refuse_avant_import(self):
        self.client.force_login(self.declarant)
        fichier = SimpleUploadedFile("arrivee.txt", b"pas un XML", content_type="text/plain")

        response = self.client.post(
            reverse("declarations:televerser_manifeste"), {"fichier": fichier}
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Seuls les fichiers XML ANTASER")
        self.assertEqual(ImportManifest.objects.count(), 0)

    def test_role_non_declarant_ou_societe_absente_sont_refuses(self):
        sans_societe = Utilisateur.objects.create_user(
            username="sans-societe-depot", password="secret", role="declarant"
        )
        for utilisateur in (self.agent, sans_societe):
            with self.subTest(utilisateur=utilisateur.username):
                self.client.force_login(utilisateur)
                response = self.client.get(reverse("declarations:televerser_manifeste"))
                self.assertEqual(response.status_code, 403)


@override_settings(DEBUG=True)
class ScenarioDemonstrationTests(TestCase):
    def setUp(self):
        call_command("seed_demo", allow_demo=True, stdout=StringIO())
        call_command("import_referentiels", stdout=StringIO())

    def test_scenario_est_evalue_et_rejouable_sans_doublons(self):
        call_command("preparer_scenario_demo", stdout=StringIO())

        manifeste = ImportManifest.objects.get(
            nom_fichier="manifest_scenario_demo.xml"
        )
        self.assertEqual(manifeste.statut, ImportManifest.Statut.TERMINE)
        self.assertFalse(manifeste.erreurs.exists())
        self.assertEqual(
            Connaissement.objects.filter(
                avis_prealable__import_manifest=manifeste
            ).count(),
            4,
        )

        bl_risque = Connaissement.objects.get(numero_bl="DEMO-BL-004")
        evaluation = EvaluationBL.objects.filter(bl=bl_risque).latest("calculee_le")
        resultat = evaluation.resultats.get(critere__code="marchandise_sensible")
        self.assertEqual(resultat.etat, ResultatCritere.Etat.DECLENCHE)
        self.assertGreater(resultat.points, 0)
        self.assertEqual(evaluation.couleur, EvaluationBL.Couleur.ROUGE)

        couleurs = {
            bl.numero_bl: EvaluationBL.objects.filter(bl=bl).latest("calculee_le").couleur
            for bl in Connaissement.objects.filter(
                avis_prealable__import_manifest=manifeste
            )
        }
        self.assertEqual(
            couleurs,
            {
                "DEMO-BL-001": EvaluationBL.Couleur.VERT,
                "DEMO-BL-002": EvaluationBL.Couleur.JAUNE,
                "DEMO-BL-003": EvaluationBL.Couleur.ORANGE,
                "DEMO-BL-004": EvaluationBL.Couleur.ROUGE,
            },
        )

        call_command("preparer_scenario_demo", stdout=StringIO())

        self.assertEqual(ImportManifest.objects.count(), 1)
        self.assertEqual(
            Connaissement.objects.filter(
                avis_prealable__import_manifest=manifeste
            ).count(),
            4,
        )
        self.assertEqual(EvaluationBL.objects.filter(bl=bl_risque).count(), 1)
