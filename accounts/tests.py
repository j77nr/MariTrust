from django.contrib.auth.models import AnonymousUser
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from io import StringIO

from .models import JournalAuditAuthentification, Utilisateur
from .views import erreur_403


class ConnexionTests(TestCase):
    def tearDown(self):
        call_command("axes_reset")
        super().tearDown()

    def test_login_est_accessible_sans_authentification_et_sans_identifiants_pre_remplis(self):
        response = self.client.get(reverse("login"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertNotContains(response, 'value="agent@maritrust.demo"')
        self.assertNotContains(response, 'value="maritrust2026"')
        self.assertNotContains(response, "Profil de démonstration")
        self.assertNotContains(response, "Connexion chiffrée et auditée")
        self.assertContains(response, 'class="login-aside"')
        self.assertNotContains(response, 'class="mt-brand login-aside-brand')
        self.assertContains(response, 'class="login-aside-copy visually-hidden"')
        self.assertNotContains(response, 'class="login-hero-copy"')

    def test_connexion_conserve_la_redirection_existante_par_role(self):
        utilisateur = Utilisateur.objects.create_user(
            username="agent-test", password="MariTrust-test-2026", role="agent"
        )

        response = self.client.post(
            reverse("login"),
            {"username": utilisateur.username, "password": "MariTrust-test-2026"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("accueil"))

    def test_cookies_session_sont_configures_et_expirent_apres_deux_heures(self):
        utilisateur = Utilisateur.objects.create_user(
            username="cookie-test",
            password="MariTrust-test-2026",
            role="agent",
        )

        response = self.client.post(
            reverse("login"),
            {"username": utilisateur.username, "password": "MariTrust-test-2026"},
        )

        session_cookie = response.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(settings.SESSION_COOKIE_NAME, "maritrust_session_v2")
        self.assertNotIn("sessionid", response.cookies)
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertEqual(settings.SESSION_COOKIE_AGE, 2 * 60 * 60)
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST)
        self.assertTrue(session_cookie["httponly"])
        self.assertEqual(session_cookie["samesite"], "Lax")

    def test_cinq_tentatives_echouees_declenchent_un_blocage_temporaire(self):
        utilisateur = Utilisateur.objects.create_user(
            username="lockout-test",
            password="MariTrust-test-2026",
            role="agent",
        )

        for _ in range(5):
            response = self.client.post(
                reverse("login"),
                {"username": utilisateur.username, "password": "incorrect"},
            )

        response = self.client.post(
            reverse("login"),
            {
                "username": utilisateur.username,
                "password": "MariTrust-test-2026",
            },
        )

        self.assertEqual(response.status_code, 429)
        self.assertContains(response, 'class="login-shell"', status_code=429)
        self.assertContains(
            response,
            "Connexion temporairement suspendue",
            status_code=429,
        )
        self.assertContains(response, 'role="alert"', status_code=429)

    def test_le_blocage_d_un_compte_ne_bloque_pas_un_autre_compte_sur_la_meme_ip(self):
        compte_bloque = Utilisateur.objects.create_user(
            username="lockout-agent",
            password="MariTrust-test-2026",
            role="agent",
        )
        autre_compte = Utilisateur.objects.create_user(
            username="lockout-declarant",
            password="MariTrust-test-2026",
            role="declarant",
        )

        for _ in range(5):
            self.client.post(
                reverse("login"),
                {"username": compte_bloque.username, "password": "incorrect"},
            )

        response = self.client.post(
            reverse("login"),
            {
                "username": autre_compte.username,
                "password": "MariTrust-test-2026",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("accueil"))

    @override_settings(DEBUG=True)
    def test_seed_demo_refuse_sans_confirmation_explicite(self):
        with self.assertRaisesMessage(CommandError, "--allow-demo"):
            call_command("seed_demo", stdout=StringIO())

    @override_settings(DEBUG=False)
    def test_seed_demo_refuse_hors_mode_debug(self):
        with self.assertRaisesMessage(CommandError, "DEBUG=True"):
            call_command("seed_demo", allow_demo=True, stdout=StringIO())

    @override_settings(DEBUG=True)
    def test_seed_demo_garde_ses_comptes_accessibles_sans_changement_force(self):
        call_command("seed_demo", allow_demo=True, stdout=StringIO())

        utilisateur = Utilisateur.objects.get(username="agent1")
        self.assertFalse(utilisateur.must_change_password)
        self.assertTrue(utilisateur.check_password("demo1234"))


class GestionMotDePasseAdminTests(TestCase):
    def setUp(self):
        self.administrateur = Utilisateur.objects.create_superuser(
            username="superadmin-test",
            email="superadmin@example.test",
            password="Admin-test-password-2026!",
            role="admin",
        )
        self.client.force_login(self.administrateur)

    def creer_compte_par_admin(self, username="agent-temporaire"):
        url_creation = reverse("admin:accounts_utilisateur_add")
        response_formulaire = self.client.get(url_creation)
        self.assertEqual(response_formulaire.status_code, 200)
        champs = response_formulaire.context["adminform"].form.fields
        self.assertNotIn("password", champs)
        self.assertNotIn("password1", champs)
        self.assertNotIn("password2", champs)

        response = self.client.post(
            url_creation,
            {
                "username": username,
                "first_name": "Agent",
                "last_name": "Démo",
                "email": f"{username}@example.test",
                "role": Utilisateur.Role.AGENT,
                "societe": "",
                "is_active": "on",
                "_save": "Enregistrer",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "admin/accounts/utilisateur/temporary_password.html",
        )
        return (
            Utilisateur.objects.get(username=username),
            response.context["temporary_password"],
            response,
        )

    def test_creation_premiere_connexion_changement_et_audit(self):
        utilisateur, mot_de_passe_provisoire, response_creation = (
            self.creer_compte_par_admin()
        )
        self.assertTrue(utilisateur.must_change_password)
        self.assertTrue(utilisateur.check_password(mot_de_passe_provisoire))
        self.assertFalse(
            utilisateur.password == mot_de_passe_provisoire,
            "Le mot de passe provisoire ne doit pas être stocké en clair.",
        )
        self.assertTrue(
            mot_de_passe_provisoire in response_creation.content.decode(),
            "Le mot de passe provisoire doit être affiché dans la réponse unique.",
        )
        self.assertIn("no-store", response_creation["Cache-Control"])

        evenements = JournalAuditAuthentification.objects.filter(compte=utilisateur)
        self.assertEqual(evenements.count(), 1)
        creation = evenements.get()
        self.assertEqual(
            creation.action,
            JournalAuditAuthentification.Action.CREATION_COMPTE,
        )
        self.assertEqual(creation.auteur, self.administrateur)
        self.assertEqual(creation.compte_identifiant, utilisateur.username)

        client_utilisateur = Client()
        reponse_connexion = client_utilisateur.post(
            reverse("login"),
            {
                "username": utilisateur.username,
                "password": mot_de_passe_provisoire,
            },
        )
        self.assertEqual(reponse_connexion.status_code, 302)
        reponse_espace = client_utilisateur.get(reverse("accueil"))
        self.assertRedirects(
            reponse_espace,
            reverse("changer_mot_de_passe"),
            fetch_redirect_response=False,
        )

        url_changement = reverse("changer_mot_de_passe")
        reponse_meme_mot_de_passe = client_utilisateur.post(
            url_changement,
            {
                "old_password": mot_de_passe_provisoire,
                "new_password1": mot_de_passe_provisoire,
                "new_password2": mot_de_passe_provisoire,
            },
        )
        self.assertEqual(reponse_meme_mot_de_passe.status_code, 200)
        self.assertContains(
            reponse_meme_mot_de_passe,
            "différent du mot de passe provisoire",
        )
        self.assertTrue(utilisateur.must_change_password)
        self.assertEqual(evenements.count(), 1)

        nouveau_mot_de_passe = "Nouvelle-Phrase!Securisee-2026"
        reponse_changement = client_utilisateur.post(
            url_changement,
            {
                "old_password": mot_de_passe_provisoire,
                "new_password1": nouveau_mot_de_passe,
                "new_password2": nouveau_mot_de_passe,
            },
        )
        self.assertRedirects(
            reponse_changement,
            reverse("accueil"),
            fetch_redirect_response=False,
        )
        utilisateur.refresh_from_db()
        self.assertFalse(utilisateur.must_change_password)
        self.assertTrue(utilisateur.check_password(nouveau_mot_de_passe))
        self.assertEqual(evenements.count(), 2)
        self.assertTrue(
            evenements.filter(
                action=JournalAuditAuthentification.Action.CHANGEMENT,
                auteur=utilisateur,
            ).exists()
        )
        self.assertNotIn(
            "password",
            {field.name for field in JournalAuditAuthentification._meta.fields},
        )

        reponse_acces = client_utilisateur.get(reverse("accueil"))
        self.assertRedirects(
            reponse_acces,
            reverse("evaluations_manifestes_agent"),
            fetch_redirect_response=False,
        )

    def test_reinitialisation_admin_invalide_les_sessions_et_journalise(self):
        utilisateur = Utilisateur.objects.create_user(
            username="agent-a-reinitialiser",
            password="Ancien-mot-de-passe-2026!",
            role="agent",
        )
        client_utilisateur = Client()
        reponse_connexion = client_utilisateur.post(
            reverse("login"),
            {
                "username": utilisateur.username,
                "password": "Ancien-mot-de-passe-2026!",
            },
        )
        self.assertEqual(reponse_connexion.status_code, 302)

        url_reinitialisation = reverse(
            "admin:auth_user_password_change",
            args=[utilisateur.pk],
        )
        self.assertEqual(self.client.get(url_reinitialisation).status_code, 200)
        response = self.client.post(
            url_reinitialisation,
            {"confirm_reset": "yes"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "admin/accounts/utilisateur/temporary_password.html",
        )

        utilisateur.refresh_from_db()
        mot_de_passe_provisoire = response.context["temporary_password"]
        self.assertTrue(utilisateur.must_change_password)
        self.assertTrue(utilisateur.check_password(mot_de_passe_provisoire))
        self.assertFalse(
            utilisateur.password == mot_de_passe_provisoire,
            "Le mot de passe provisoire ne doit pas être stocké en clair.",
        )
        self.assertTrue(
            JournalAuditAuthentification.objects.filter(
                action=JournalAuditAuthentification.Action.REINITIALISATION,
                auteur=self.administrateur,
                compte=utilisateur,
            ).exists()
        )

        reponse_ancienne_session = client_utilisateur.get(reverse("accueil"))
        self.assertEqual(reponse_ancienne_session.status_code, 302)
        self.assertTrue(
            reponse_ancienne_session["Location"].startswith(reverse("login"))
        )


class PagesErreurTests(TestCase):
    def test_page_404_est_affichee_avec_le_retour_adapter(self):
        utilisateur = Utilisateur.objects.create_user(
            username="agent-404", password="MariTrust-test-2026", role="agent"
        )
        self.client.force_login(utilisateur)

        response = self.client.get("/une-page-qui-n-existe-pas/")

        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, "404.html")
        self.assertContains(response, "Cette page n’existe pas", status_code=404)
        self.assertContains(response, "RESSOURCE INTROUVABLE", status_code=404)
        self.assertContains(response, "mt-error-card", status_code=404)
        self.assertContains(response, 'href="/static/css/maritrust.css"', status_code=404)
        self.assertContains(response, "Retour à mon espace", status_code=404)
        self.assertContains(response, reverse("evaluations_manifestes_agent"), status_code=404)

    def test_page_403_est_affichee_pour_un_acces_interdit(self):
        declarant = Utilisateur.objects.create_user(
            username="declarant-403", password="MariTrust-test-2026", role="declarant"
        )
        self.client.force_login(declarant)

        response = self.client.get(reverse("evaluations_manifestes_agent"))

        self.assertEqual(response.status_code, 403)
        self.assertTemplateUsed(response, "403.html")
        self.assertContains(response, "ACCÈS REFUSÉ", status_code=403)
        self.assertContains(response, "administrateur", status_code=403)
        self.assertContains(response, reverse("espace_declarant"), status_code=403)

    def test_pages_derreur_sont_accessibles_aux_visiteurs(self):
        response_404 = self.client.get("/une-adresse-inconnue/")

        self.assertEqual(response_404.status_code, 404)
        self.assertTemplateUsed(response_404, "404.html")

        request = RequestFactory().get("/zone-protegee/")
        request.user = AnonymousUser()
        response_403 = erreur_403(request)

        self.assertEqual(response_403.status_code, 403)
