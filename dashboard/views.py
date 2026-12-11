from datetime import datetime, time, timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.db.models.functions import TruncDate
from django.core.paginator import Paginator
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import RedirectView, TemplateView

from accounts.mixins import RoleRequiredMixin
from declarations.models import (
    Connaissement,
    Declaration,
    DeclarationPortEscale,
    ImportManifest,
    NotificationManifesteAgent,
    ObservationEquasis,
    Operateur,
    RevueConnaissement,
    TraitementImportManifest,
)
from .forms import ObservationEquasisForm, RevueConnaissementForm
from .services.statistiques import construire_statistiques_operationnelles
from scoring.forms import CritereAdminFormSet
from scoring.models import (
    AlertePrioritaire,
    Critere,
    EvaluationBL,
    LectureAlertePrioritaire,
    ResultatCritere,
)
from scoring.services.agregation import orienter_score
from django.db.models import OuterRef, Subquery

Utilisateur = get_user_model()


class EspaceDeclarant(RoleRequiredMixin, TemplateView):
    roles = ["declarant"]
    template_name = "dashboard/declarant.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        societe_id = self.request.user.societe_id
        manifestes = ImportManifest.objects.none()
        imports_en_cours = False
        if societe_id is not None:
            manifestes = (
                ImportManifest.objects.filter(operateur_id=societe_id)
                .select_related("deposant", "operateur", "traitement_asynchrone")
                .defer("contenu_xml")
                .annotate(
                    nombre_bl=Count("avis_prealables__connaissements", distinct=True),
                    nombre_anomalies_import=Count("erreurs", distinct=True),
                )
                .order_by("-recu_le", "-pk")
            )
            imports_en_cours = TraitementImportManifest.objects.filter(
                import_manifest__operateur_id=societe_id,
                statut__in=[
                    TraitementImportManifest.Statut.EN_ATTENTE,
                    TraitementImportManifest.Statut.EN_COURS,
                ],
            ).exists()
        manifestes_page = Paginator(manifestes, 8).get_page(self.request.GET.get("page"))
        manifestes_recents = list(manifestes_page.object_list)
        for manifeste in manifestes_recents:
            try:
                manifeste.traitement = manifeste.traitement_asynchrone
            except TraitementImportManifest.DoesNotExist:
                manifeste.traitement = None
        context.update(
            manifestes_recents=manifestes_recents,
            manifestes_page=manifestes_page,
            nombre_manifestes=manifestes.count(),
            imports_partiels=manifestes.filter(
                statut__in=[ImportManifest.Statut.PARTIEL, ImportManifest.Statut.ECHEC]
            ).count(),
            imports_en_cours=imports_en_cours,
        )
        return context


class EtatImportsDeclarant(RoleRequiredMixin, View):
    """Expose une progression compacte, limitée aux imports de la société."""

    roles = ["declarant"]

    def get(self, request, *args, **kwargs):
        if request.user.societe_id is None:
            return JsonResponse({"imports": [], "imports_en_cours": False})

        traitements = list(
            TraitementImportManifest.objects.filter(
                import_manifest__operateur_id=request.user.societe_id
            )
            .select_related("import_manifest")
            .annotate(nombre_anomalies=Count("import_manifest__erreurs", distinct=True))
            .order_by("-cree_le")[:8]
        )
        attente_ids = list(
            TraitementImportManifest.objects.filter(
                import_manifest__operateur_id=request.user.societe_id,
                statut=TraitementImportManifest.Statut.EN_ATTENTE,
            )
            .order_by("cree_le")
            .values_list("pk", flat=True)
        )
        positions_file = {str(pk): position for position, pk in enumerate(attente_ids, start=1)}
        actifs = {
            TraitementImportManifest.Statut.EN_ATTENTE,
            TraitementImportManifest.Statut.EN_COURS,
        }
        imports = []
        for traitement in traitements:
            total = traitement.bl_total
            traites = min(traitement.bl_traites, total) if total else 0
            progression = round(traites * 100 / total) if total else None
            imports.append(
                {
                    "id": str(traitement.import_manifest_id),
                    "statut": traitement.statut,
                    "statut_libelle": traitement.get_statut_display(),
                    "statut_manifeste": traitement.import_manifest.statut,
                    "statut_manifeste_libelle": traitement.import_manifest.get_statut_display(),
                    "statut_affichage": (
                        traitement.statut
                        if traitement.statut in actifs
                        else traitement.import_manifest.statut
                    ),
                    "statut_affichage_libelle": (
                        traitement.get_statut_display()
                        if traitement.statut in actifs
                        else traitement.import_manifest.get_statut_display()
                    ),
                    "phase": traitement.phase,
                    "bl_total": total,
                    "bl_traites": traites,
                    "progression": progression,
                    "position_file": positions_file.get(str(traitement.pk)),
                    "actif": traitement.statut in actifs,
                    "anomalies": traitement.nombre_anomalies,
                }
            )
        return JsonResponse(
            {
                "imports": imports,
                "imports_en_cours": any(item["actif"] for item in imports),
            }
        )


class ErreursImportDeclarant(RoleRequiredMixin, TemplateView):
    """Expose les erreurs d'import sans révéler les évaluations de risque."""

    roles = ["declarant"]
    template_name = "dashboard/erreurs_import_declarant.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated or request.user.role not in self.roles:
            return super().dispatch(request, *args, **kwargs)
        if request.user.societe_id is None:
            raise Http404
        self.manifeste = get_object_or_404(
            ImportManifest.objects.filter(operateur_id=request.user.societe_id),
            pk=kwargs["manifest_id"],
        )
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            manifeste=self.manifeste,
            erreurs=self.manifeste.erreurs.all(),
        )
        return context


class EspaceAgent(RoleRequiredMixin, RedirectView):
    """Conserve l'ancienne URL agent tout en dirigeant vers les BL importés."""

    roles = ["agent", "admin"]
    pattern_name = "evaluations_manifestes_agent"


class EvaluationsManifestesAgent(RoleRequiredMixin, TemplateView):
    """Supervision des évaluations BL, réservée aux profils de contrôle."""

    roles = ["agent", "admin"]
    template_name = "dashboard/evaluations_manifestes.html"
    couleurs = ("vert", "jaune", "orange", "rouge")
    tailles_page = (8, 20, 50)
    tris = ("risque", "manifeste", "eta", "score")
    libelles_tri = {
        "risque": "Risque prioritaire",
        "manifeste": "Manifeste le plus récent",
        "eta": "ETA la plus proche",
        "score": "Score décroissant",
    }
    ordre_couleur = {"rouge": 0, "orange": 1, "jaune": 2, "vert": 3, None: 4}
    libelles_couleur = {
        "vert": "Vert",
        "jaune": "Jaune",
        "orange": "Orange",
        "rouge": "Rouge",
    }
    styles_couleur = {
        "vert": "success",
        "jaune": "warning",
        "orange": "warning",
        "rouge": "danger",
    }
    statuts_suivi = (
        RevueConnaissement.Statut.NOUVEAU,
        RevueConnaissement.Statut.EN_EXAMEN,
        RevueConnaissement.Statut.ANALYSE,
    )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        latest_evaluation = EvaluationBL.objects.filter(
            bl_id=OuterRef("bl_id")
        ).order_by("-calculee_le", "-pk")
        evaluations = list(
            EvaluationBL.objects.filter(pk=Subquery(latest_evaluation.values("pk")[:1]))
            .select_related(
                "bl__avis_prealable__import_manifest",
                "bl__avis_prealable__navire",
                "bl__revue_interne",
                "bl__revue_interne__responsable",
            )
            .defer("bl__avis_prealable__import_manifest__contenu_xml")
        )

        manifeste_filtre = self.request.GET.get("manifeste", "")
        couleur_filtre = self.request.GET.get("couleur", "")
        recherche = self.request.GET.get("q", "").strip()[:100]
        if manifeste_filtre:
            evaluations = [
                evaluation
                for evaluation in evaluations
                if str(evaluation.bl.avis_prealable.import_manifest_id) == manifeste_filtre
            ]
        if couleur_filtre in self.couleurs:
            evaluations = [
                evaluation for evaluation in evaluations if evaluation.couleur == couleur_filtre
            ]
        if recherche:
            terme = recherche.casefold()
            evaluations = [
                evaluation
                for evaluation in evaluations
                if terme in evaluation.bl.numero_bl.casefold()
                or terme in (evaluation.bl.reference_sic or "").casefold()
                or terme in str(evaluation.bl.avis_prealable.navire.numero_imo or "").casefold()
            ]

        # Le suivi humain est volontairement distinct de l'évaluation de risque.
        # Une absence de revue est présentée comme « Nouveau » pour permettre à
        # l'Agent de repérer les BL qui restent à prendre en charge.
        for evaluation in evaluations:
            try:
                evaluation.revue_interne = evaluation.bl.revue_interne
            except RevueConnaissement.DoesNotExist:
                evaluation.revue_interne = None
            evaluation.statut_suivi = (
                evaluation.revue_interne.statut
                if evaluation.revue_interne
                else RevueConnaissement.Statut.NOUVEAU
            )
            # L'absence d'objet de revue est un travail à prendre en charge,
            # et non un résultat favorable de l'évaluation automatisée.
            evaluation.libelle_suivi = (
                "À traiter"
                if evaluation.revue_interne is None
                else dict(RevueConnaissement.Statut.choices)[evaluation.statut_suivi]
            )
            evaluation.peut_modifier_revue = (
                self.request.user.est_agent
                and (
                    evaluation.revue_interne is None
                    or evaluation.revue_interne.responsable_id is None
                    or evaluation.revue_interne.responsable_id == self.request.user.id
                )
            )

        suivi_stats = {
            statut: sum(
                evaluation.statut_suivi == statut for evaluation in evaluations
            )
            for statut in self.statuts_suivi
        }
        suivi_filtre = self.request.GET.get("suivi", "")
        if suivi_filtre in self.statuts_suivi:
            evaluations = [
                evaluation
                for evaluation in evaluations
                if evaluation.statut_suivi == suivi_filtre
            ]

        mes_dossiers_filtre = self.request.GET.get("mes_dossiers", "")
        options_mes_dossiers = {
            RevueConnaissement.Statut.EN_EXAMEN,
            RevueConnaissement.Statut.ANALYSE,
        }
        if not self.request.user.est_agent or mes_dossiers_filtre not in options_mes_dossiers:
            mes_dossiers_filtre = ""
        if mes_dossiers_filtre:
            evaluations = [
                evaluation
                for evaluation in evaluations
                if evaluation.revue_interne
                and evaluation.revue_interne.responsable_id == self.request.user.id
                and evaluation.statut_suivi == mes_dossiers_filtre
            ]

        tri = self.request.GET.get("tri", "risque")
        if tri not in self.tris:
            tri = "risque"
        if tri == "manifeste":
            evaluations.sort(
                key=lambda evaluation: (
                    evaluation.bl.avis_prealable.import_manifest.recu_le,
                    evaluation.bl.numero_bl,
                ),
                reverse=True,
            )
        elif tri == "eta":
            evaluations.sort(
                key=lambda evaluation: (
                    evaluation.bl.avis_prealable.eta is None,
                    evaluation.bl.avis_prealable.eta or timezone.now(),
                    evaluation.bl.numero_bl,
                )
            )
        elif tri == "score":
            evaluations.sort(
                key=lambda evaluation: (
                    evaluation.score is None,
                    -(evaluation.score or 0),
                    evaluation.bl.numero_bl,
                )
            )
        else:
            evaluations.sort(
                key=lambda evaluation: (
                    self.ordre_couleur[evaluation.couleur],
                    -(evaluation.score if evaluation.score is not None else -1),
                    str(evaluation.bl.pk),
                )
            )
        for evaluation in evaluations:
            evaluation.style_couleur = self.styles_couleur.get(
                evaluation.couleur, "secondary"
            )
            evaluation.libelle_couleur = self.libelles_couleur.get(
                evaluation.couleur, "Non calculable"
            )
            evaluation.score_angle = f"{(evaluation.score or 0) * 3.6:.1f}"

        par_page = self.request.GET.get("par_page", "8")
        try:
            par_page = int(par_page)
        except (TypeError, ValueError):
            par_page = 8
        if par_page not in self.tailles_page:
            par_page = 8

        paginator = Paginator(evaluations, par_page)
        page_obj = paginator.get_page(self.request.GET.get("page"))
        page_links = self._construire_liens_pages(page_obj)
        selection_id = self.request.GET.get("evaluation")
        selected = next(
            (evaluation for evaluation in evaluations if str(evaluation.pk) == selection_id),
            None,
        )
        if selected:
            if selected.revue_interne:
                selected.evenements_revue_recents = list(
                    selected.revue_interne.evenements.select_related("auteur")[:5]
                )
            else:
                selected.evenements_revue_recents = []
            resultats = list(
                ResultatCritere.objects.select_related("critere")
                .filter(
                    evaluation=selected,
                    critere__actif=True,
                    decisionnel=True,
                )
            )
            for resultat in resultats:
                details = resultat.details or {}
                variables = details.get("variables", {})
                objets = details.get("objets_concernes", [])
                resultat.detail_regle = variables.get("details", "")
                resultat.objets_concernes = objets
                resultat.champs_xml = sorted(
                    {
                        objet.get("champ_xml")
                        for objet in objets
                        if objet.get("champ_xml")
                    }
                )
                resultat.reference_affichee = resultat.reference_nom or "Règle interne"
                if resultat.reference_version:
                    resultat.reference_affichee += f" · {resultat.reference_version}"
            selected.resultats_courants = resultats
            selected.criteres_declenches = [
                resultat.critere.nom
                for resultat in resultats
                if resultat.etat == ResultatCritere.Etat.DECLENCHE
            ]
            selected.nb_non_evaluables = sum(
                resultat.etat == ResultatCritere.Etat.NON_EVALUABLE
                for resultat in resultats
            )
            selected.nb_declenches = len(selected.criteres_declenches)
            selected.nb_criteres_essentiels = len(resultats)
            selected.nb_declenches_decisionnels = sum(
                resultat.etat == ResultatCritere.Etat.DECLENCHE
                for resultat in resultats
            )
        notifications_manifestes = NotificationManifesteAgent.objects.filter(
            agent=self.request.user,
            lue_le__isnull=True,
        ).select_related(
            "manifeste__deposant",
            "manifeste__operateur",
            "manifeste__traitement_asynchrone",
        ).defer("manifeste__contenu_xml")
        nombre_notifications_manifestes = notifications_manifestes.count()
        alertes_non_lues = AlertePrioritaire.objects.select_related("evaluation__bl").exclude(
            lectures__agent=self.request.user
        ).order_by("-cree_le")
        context.update(
            page_obj=page_obj,
            page_links=page_links,
            page_precedente_url=self._url_page(page_obj.previous_page_number())
            if page_obj.has_previous()
            else None,
            page_suivante_url=self._url_page(page_obj.next_page_number())
            if page_obj.has_next()
            else None,
            selected_evaluation=selected,
            notifications_manifestes=list(notifications_manifestes[:10]),
            nombre_notifications_manifestes=nombre_notifications_manifestes,
            manifestes_filtres=ImportManifest.objects.defer("contenu_xml").order_by("-recu_le"),
            manifeste_filtre=manifeste_filtre,
            couleur_filtre=couleur_filtre,
            suivi_filtre=suivi_filtre,
            mes_dossiers_filtre=mes_dossiers_filtre,
            afficher_filtre_personnel=self.request.user.est_agent,
            suivis_options=[
                {
                    "code": statut,
                    "libelle": "Nouveaux / à traiter"
                    if statut == RevueConnaissement.Statut.NOUVEAU
                    else libelle,
                }
                for statut, libelle in RevueConnaissement.Statut.choices
            ],
            suivi_stats=suivi_stats,
            recherche=recherche,
            par_page=par_page,
            tri=tri,
            tris_options=[
                {"code": code, "libelle": self.libelles_tri[code]}
                for code in self.tris
            ],
            tailles_page=self.tailles_page,
            couleurs=self.couleurs,
            libelles_couleur=self.libelles_couleur,
            couleurs_options=[
                {
                    "code": couleur,
                    "libelle": self.libelles_couleur[couleur],
                }
                for couleur in self.couleurs
            ],
            revue_form=(
                RevueConnaissementForm(revue=selected.revue_interne)
                if selected
                else None
            ),
            alertes_non_lues=list(alertes_non_lues[:10]),
            nombre_alertes_non_lues=alertes_non_lues.count(),
        )
        return context

    def _url_page(self, numero):
        parametres = self.request.GET.copy()
        parametres.pop("evaluation", None)
        parametres.pop("periode", None)
        parametres["page"] = numero
        return f"?{parametres.urlencode()}"

    def _construire_liens_pages(self, page_obj):
        total = page_obj.paginator.num_pages
        courante = page_obj.number
        if total <= 7:
            numeros = list(range(1, total + 1))
        else:
            numeros = sorted(
                {1, total, max(1, courante - 1), courante, courante + 1}
            )

        liens = []
        precedent = None
        for numero in numeros:
            if precedent is not None and numero - precedent > 1:
                liens.append({"ellipsis": True})
            liens.append(
                {
                    "number": numero,
                    "url": self._url_page(numero),
                    "current": numero == courante,
                }
            )
            precedent = numero
        return liens

class RevueConnaissementAgent(RoleRequiredMixin, View):
    """Enregistre une action humaine de revue sans toucher à l'évaluation."""

    roles = ["agent"]

    def post(self, request, *args, **kwargs):
        demande_modal = request.headers.get("X-Requested-With") == "MariTrust-modal"
        bl = get_object_or_404(Connaissement, pk=kwargs["bl_id"])
        try:
            revue = bl.revue_interne
        except RevueConnaissement.DoesNotExist:
            revue = None

        form = RevueConnaissementForm(request.POST, revue=revue)
        erreur = None
        revue_enregistree = None
        if (
            revue
            and revue.responsable_id
            and revue.responsable_id != request.user.id
        ):
            erreur = "Ce dossier est suivi par un autre Agent. Seul son responsable peut le modifier."
        elif form.is_valid():
            try:
                revue_enregistree = RevueConnaissement.appliquer_action(
                    connaissement=bl,
                    auteur=request.user,
                    statut=form.cleaned_data["statut"],
                    commentaire=form.cleaned_data["commentaire"],
                )
            except ValidationError as error:
                erreur = error.messages[0]
            else:
                if not demande_modal:
                    messages.success(request, "Le suivi interne du BL a été enregistré.")
        else:
            erreur = "Le suivi interne du BL n'a pas été enregistré."

        if demande_modal:
            if erreur:
                return JsonResponse({"ok": False, "message": erreur}, status=400)

            # Toute transition de suivi validée ferme le dossier. Le
            # navigateur met d'abord la ligne à jour, afin de ne jamais
            # présenter un état intermédiaire ambigu à l'Agent.
            return JsonResponse(
                {
                    "ok": True,
                    "evaluation_id": str(
                        bl.evaluations.order_by("-calculee_le", "-pk").values_list(
                            "pk", flat=True
                        ).first()
                    ),
                    "statut": revue_enregistree.statut,
                    "libelle": revue_enregistree.get_statut_display(),
                    "fermer_modal": True,
                }
            )

        if erreur:
            messages.error(request, erreur)

        evaluation = bl.evaluations.order_by("-calculee_le", "-pk").first()
        url = reverse("evaluations_manifestes_agent")
        if evaluation:
            url += f"?evaluation={evaluation.pk}"
        return redirect(url)


class LireAlertePrioritaireAgent(RoleRequiredMixin, View):
    """Marque une alerte comme lue pour l'Agent connecté uniquement."""

    roles = ["agent"]

    def post(self, request, *args, **kwargs):
        alerte = get_object_or_404(AlertePrioritaire, pk=kwargs["alerte_id"])
        LectureAlertePrioritaire.objects.get_or_create(
            alerte=alerte,
            agent=request.user,
        )
        return redirect(
            f"{reverse('evaluations_manifestes_agent')}?evaluation={alerte.evaluation_id}"
        )


class LireNotificationsManifestesAgent(RoleRequiredMixin, View):
    """Marque comme lues les notifications de manifeste de l'Agent connecté."""

    roles = ["agent"]

    def post(self, request, *args, **kwargs):
        nombre = NotificationManifesteAgent.objects.filter(
            agent=request.user,
            lue_le__isnull=True,
        ).update(lue_le=timezone.now())
        if nombre:
            messages.success(request, f"{nombre} notification(s) de manifeste marquée(s) comme lue(s).")
        return redirect("evaluations_manifestes_agent")


class NotificationsManifestesAgent(RoleRequiredMixin, View):
    """Expose l'état persistant des notifications à l'Agent connecté."""

    roles = ["agent"]

    def get(self, request, *args, **kwargs):
        notifications = (
            NotificationManifesteAgent.objects.filter(
                agent=request.user,
                lue_le__isnull=True,
            )
            .select_related("manifeste__deposant", "manifeste__operateur")
            .order_by("-cree_le")
        )
        total = notifications.count()
        elements = [
            {
                "id": str(notification.manifeste_id),
                "nom_fichier": notification.manifeste.nom_fichier,
                "societe": (
                    notification.manifeste.operateur.nom
                    if notification.manifeste.operateur
                    else ""
                ),
                "deposant": (
                    notification.manifeste.deposant.get_full_name()
                    or notification.manifeste.deposant.username
                    if notification.manifeste.deposant
                    else ""
                ),
                "statut": notification.manifeste.get_statut_display(),
                "recu_le": notification.cree_le.isoformat(),
            }
            for notification in notifications[:10]
        ]
        return JsonResponse({"count": total, "notifications": elements})


class ObservationEquasisAgent(RoleRequiredMixin, TemplateView):
    """Saisie et historique des constats Equasis, strictement informatifs."""

    roles = ["agent", "admin"]
    template_name = "dashboard/observation_equasis.html"

    def dispatch(self, request, *args, **kwargs):
        self.bl = get_object_or_404(
            Connaissement.objects.select_related("avis_prealable__navire"),
            pk=kwargs["bl_id"],
        )
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        return self.render_to_response(self.get_context_data(form=ObservationEquasisForm()))

    def post(self, request, *args, **kwargs):
        form = ObservationEquasisForm(request.POST)
        if form.is_valid():
            observation = form.save(commit=False)
            observation.connaissement = self.bl
            observation.agent = request.user
            observation.save()
            messages.success(request, "Le constat Equasis a été enregistré dans l'historique.")
            return redirect("observation_equasis_agent", bl_id=self.bl.pk)
        return self.render_to_response(self.get_context_data(form=form))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        evaluation = self.bl.evaluations.order_by("-calculee_le", "-pk").first()
        retour_url = reverse("evaluations_manifestes_agent")
        if evaluation:
            retour_url = f"{retour_url}?evaluation={evaluation.pk}"
        context.update(
            bl=self.bl,
            observations=self.bl.observations_equasis.select_related("agent")[:30],
            equasis_url="https://www.equasis.org/EquasisWeb/public/HomePage",
            retour_url=retour_url,
        )
        return context


class EspaceAdmin(RoleRequiredMixin, TemplateView):
    roles = ["admin"]
    template_name = "dashboard/admin.html"

    def test_func(self):
        # Un super-administrateur doit conserver l'accès au pilotage, même
        # s'il n'utilise pas un rôle métier dans son compte Django.
        return self.request.user.is_superuser or super().test_func()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        now = timezone.now()
        today = timezone.localdate()
        first_day = today - timedelta(days=6)
        week_start = timezone.make_aware(
            datetime.combine(first_day, time.min), timezone.get_current_timezone()
        )
        recent_start = now - timedelta(days=30)

        day_totals = {
            row["jour"]: row["total"]
            for row in ImportManifest.objects.filter(recu_le__gte=week_start)
            .annotate(jour=TruncDate("recu_le", tzinfo=timezone.get_current_timezone()))
            .values("jour")
            .annotate(total=Count("pk"))
        }
        trend = []
        peak = max(day_totals.values(), default=0)
        for offset in range(7):
            day = first_day + timedelta(days=offset)
            total = day_totals.get(day, 0)
            trend.append(
                {
                    "jour": day,
                    "total": total,
                    "hauteur": round(total * 100 / peak) if peak else 0,
                }
            )

        latest_evaluation = EvaluationBL.objects.filter(
            bl_id=OuterRef("bl_id")
        ).order_by("-calculee_le", "-pk")
        evaluations_recentes = EvaluationBL.objects.filter(
            pk=Subquery(latest_evaluation.values("pk")[:1]),
            calculee_le__gte=recent_start,
        )
        couleur_counts = {
            row["couleur"]: row["total"]
            for row in evaluations_recentes.values("couleur").annotate(total=Count("pk"))
        }
        evaluations_total = sum(couleur_counts.values())
        orientations = [
            {
                "code": code,
                "label": label,
                "total": couleur_counts.get(code, 0),
                "pourcentage": round(couleur_counts.get(code, 0) * 100 / evaluations_total)
                if evaluations_total
                else 0,
            }
            for code, label in (
                (EvaluationBL.Couleur.VERT, "Vert"),
                (EvaluationBL.Couleur.JAUNE, "Jaune"),
                (EvaluationBL.Couleur.ORANGE, "Orange"),
                (EvaluationBL.Couleur.ROUGE, "Rouge"),
            )
        ]

        users = Utilisateur.objects.order_by("username")
        users_total = users.count()
        users_actifs = users.filter(is_active=True).count()
        statistiques_operationnelles = construire_statistiques_operationnelles(30)
        recherche_bl = self.request.GET.get("q", "").strip()[:100]
        couleur_filtre_admin = self.request.GET.get("couleur", "")
        evaluations_table = EvaluationBL.objects.filter(
            pk=Subquery(latest_evaluation.values("pk")[:1])
        ).select_related(
            "bl__avis_prealable__import_manifest",
            "bl__avis_prealable__import_manifest__operateur",
            "bl__avis_prealable__navire",
        )
        if recherche_bl:
            evaluations_table = evaluations_table.filter(
                Q(bl__numero_bl__icontains=recherche_bl)
                | Q(bl__reference_sic__icontains=recherche_bl)
                | Q(bl__avis_prealable__navire__numero_imo__icontains=recherche_bl)
                | Q(bl__avis_prealable__import_manifest__nom_fichier__icontains=recherche_bl)
            )
        couleurs_valides = {code for code, _ in EvaluationBL.Couleur.choices}
        if couleur_filtre_admin not in couleurs_valides:
            couleur_filtre_admin = ""
        if couleur_filtre_admin:
            evaluations_table = evaluations_table.filter(couleur=couleur_filtre_admin)
        evaluations_table = list(
            evaluations_table.order_by("-calculee_le", "-pk")[:8]
        )
        manifestes_analyse = list(
            ImportManifest.objects.select_related("operateur")
            .only("id", "nom_fichier", "recu_le", "operateur__nom")
            .order_by("-recu_le", "-pk")[:10]
        )
        manifeste_ids = [manifeste.pk for manifeste in manifestes_analyse]
        totaux_bl = {
            row["avis_prealable__import_manifest_id"]: row["total"]
            for row in Connaissement.objects.filter(
                avis_prealable__import_manifest_id__in=manifeste_ids
            )
            .values("avis_prealable__import_manifest_id")
            .annotate(total=Count("pk"))
        }
        evaluations_par_manifeste = {manifeste_id: [] for manifeste_id in manifeste_ids}
        evaluations_recentes_par_bl = EvaluationBL.objects.filter(
            pk=Subquery(latest_evaluation.values("pk")[:1]),
            bl__avis_prealable__import_manifest_id__in=manifeste_ids,
        ).values(
            "bl__avis_prealable__import_manifest_id",
            "score",
            "couleur",
        )
        for evaluation in evaluations_recentes_par_bl:
            evaluations_par_manifeste[
                evaluation["bl__avis_prealable__import_manifest_id"]
            ].append(evaluation)

        libelles_niveau = dict(EvaluationBL.Niveau.choices)
        libelles_couleur = dict(EvaluationBL.Couleur.choices)
        for manifeste in manifestes_analyse:
            evaluations = evaluations_par_manifeste[manifeste.pk]
            scores = [
                evaluation["score"]
                for evaluation in evaluations
                if evaluation["score"] is not None
            ]
            score_moyen = sum(scores) / len(scores) if scores else None
            orientation_moyenne = orienter_score(score_moyen)
            couleur_moyenne = orientation_moyenne["couleur"]
            manifeste.analyse = {
                "bl_total": totaux_bl.get(manifeste.pk, 0),
                "bl_evalues": len(evaluations),
                "bl_calculables": len(scores),
                "bl_non_calculables": len(evaluations) - len(scores),
                "couverture": round(len(evaluations) * 100 / totaux_bl[manifeste.pk])
                if totaux_bl.get(manifeste.pk)
                else 0,
                "score_moyen": round(score_moyen, 1) if score_moyen is not None else None,
                "niveau_moyen": libelles_niveau.get(
                    orientation_moyenne["niveau"], "Non calculable"
                ),
                "couleur_moyenne": couleur_moyenne or "non-calculable",
                "couleur_moyenne_libelle": libelles_couleur.get(
                    couleur_moyenne, "Non calculable"
                ),
                "bl_prioritaires": sum(
                    evaluation["couleur"]
                    in (EvaluationBL.Couleur.ORANGE, EvaluationBL.Couleur.ROUGE)
                    for evaluation in evaluations
                ),
            }
        pavillon_counts = {}
        for row in (
            Connaissement.objects.values("avis_prealable__navire__pavillon_actuel")
            .annotate(total=Count("pk"))
            .order_by()
        ):
            pavillon = row["avis_prealable__navire__pavillon_actuel"] or "Non renseigné"
            pavillon_counts[pavillon] = pavillon_counts.get(pavillon, 0) + row["total"]
        maximum_bl_par_pavillon = max(pavillon_counts.values(), default=0)
        bl_par_pavillon = [
            {
                "label": pavillon,
                "total": total,
                "pourcentage": round(total * 100 / maximum_bl_par_pavillon)
                if maximum_bl_par_pavillon
                else 0,
            }
            for pavillon, total in sorted(
                pavillon_counts.items(), key=lambda item: (-item[1], item[0].casefold())
            )
        ]
        bl_importes_total = sum(pavillon_counts.values())
        context.update(
            utilisateurs_total=users_total,
            utilisateurs_actifs=users_actifs,
            utilisateurs=users,
            critere_formset=CritereAdminFormSet(queryset=Critere.objects.all(), prefix="criteres"),
            tendance=trend,
            repartition_risque=orientations,
            date_du_jour=today,
            manifestes_total=ImportManifest.objects.count(),
            bl_evalues_total=EvaluationBL.objects.filter(
                pk=Subquery(latest_evaluation.values("pk")[:1])
            ).count(),
            prioritaires_30j=evaluations_recentes.filter(
                couleur__in=[EvaluationBL.Couleur.ORANGE, EvaluationBL.Couleur.ROUGE]
            ).count(),
            evaluations_30j_total=evaluations_total,
            statistiques_operationnelles=statistiques_operationnelles,
            bl_par_pavillon=bl_par_pavillon,
            bl_importes_total=bl_importes_total,
            operateurs_total=Operateur.objects.count(),
            evaluations_table=evaluations_table,
            manifestes_analyse=manifestes_analyse,
            recherche_bl=recherche_bl,
            couleur_filtre_admin=couleur_filtre_admin,
            couleurs_evaluations=EvaluationBL.Couleur.choices,
        )
        return context

    def post(self, request, *args, **kwargs):
        formset = CritereAdminFormSet(
            request.POST,
            queryset=Critere.objects.all(),
            prefix="criteres",
        )
        if formset.is_valid():
            formset.save()
            messages.success(request, "Les critères de scoring ont été mis à jour.")
            return redirect("espace_admin")

        context = self.get_context_data(**kwargs)
        context["critere_formset"] = formset
        return self.render_to_response(context)
