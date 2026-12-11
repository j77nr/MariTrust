import secrets
from urllib.parse import unquote

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponseBadRequest
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from .audit import journaliser_authentification
from .forms import UtilisateurCreationForm
from .models import JournalAuditAuthentification, Utilisateur


@admin.register(Utilisateur)
class UtilisateurAdmin(UserAdmin):
    add_form = UtilisateurCreationForm
    list_display = (
        "username",
        "email",
        "role",
        "societe",
        "is_active",
        "must_change_password",
    )
    list_filter = ("role", "is_active", "must_change_password")
    readonly_fields = (
        "last_login",
        "date_joined",
        "password_action",
        "must_change_password",
    )

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        if not request.user.is_superuser:
            queryset = queryset.filter(is_superuser=False)
        return queryset

    def get_fieldsets(self, request, obj=None):
        if obj is None:
            return (
                (
                    None,
                    {
                        "fields": ("username",),
                        "description": (
                            "Un mot de passe provisoire aléatoire sera affiché "
                            "une seule fois après la création."
                        ),
                    },
                ),
                (
                    "Informations personnelles",
                    {"fields": ("first_name", "last_name", "email")},
                ),
                ("Rôle et société", {"fields": ("role", "societe")}),
                ("Accès", {"fields": ("is_active", "is_staff", "is_superuser")}),
                ("Groupes et permissions", {"fields": ("groups", "user_permissions")}),
            )
        return (
            (None, {"fields": ("username",)}),
            (
                "Informations personnelles",
                {"fields": ("first_name", "last_name", "email")},
            ),
            ("Rôle et société", {"fields": ("role", "societe")}),
            (
                "Accès",
                {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")},
            ),
            ("Dates importantes", {"fields": ("last_login", "date_joined")}),
            ("Sécurité", {"fields": ("must_change_password", "password_action")}),
        )

    @admin.display(description="Gestion du mot de passe")
    def password_action(self, obj):
        if obj is None:
            return "Un mot de passe provisoire sera généré après l’enregistrement."
        reset_url = reverse("admin:auth_user_password_change", args=[obj.pk])
        return format_html(
            '<a class="button" href="{}">Générer un mot de passe provisoire</a>',
            reset_url,
        )

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change:
            temporary_password = form.temporary_password
            if not temporary_password:
                raise RuntimeError("Le mot de passe provisoire n’a pas été généré.")
            request._maritrust_temporary_password = temporary_password
            journaliser_authentification(
                JournalAuditAuthentification.Action.CREATION_COMPTE,
                request.user,
                obj,
            )

    def _temporary_password_response(self, request, obj, temporary_password, title):
        response = TemplateResponse(
            request,
            "admin/accounts/utilisateur/temporary_password.html",
            {
                **self.admin_site.each_context(request),
                "title": title,
                "opts": self.model._meta,
                "original": obj,
                "temporary_password": temporary_password,
                "changelist_url": reverse("admin:accounts_utilisateur_changelist"),
                "change_url": reverse(
                    "admin:accounts_utilisateur_change",
                    args=[obj.pk],
                ),
            },
        )
        response["Cache-Control"] = "no-store, no-cache, private, max-age=0"
        response["Pragma"] = "no-cache"
        return response

    def response_add(self, request, obj, post_url_continue=None):
        temporary_password = getattr(request, "_maritrust_temporary_password", None)
        if temporary_password is None:
            return super().response_add(request, obj, post_url_continue)
        del request._maritrust_temporary_password
        return self._temporary_password_response(
            request,
            obj,
            temporary_password,
            "Compte créé",
        )

    def get_urls(self):
        custom_urls = [
            path(
                "<path:id>/password/",
                self.admin_site.admin_view(self.user_change_password),
                name="auth_user_password_change",
            ),
        ]
        return custom_urls + super().get_urls()

    def user_change_password(self, request, id, form_url=""):
        utilisateur = self.get_object(request, unquote(id))
        if utilisateur is None:
            raise Http404("Utilisateur introuvable.")
        if not self.has_change_permission(request, utilisateur):
            raise PermissionDenied

        if request.method == "POST":
            if request.POST.get("confirm_reset") != "yes":
                return HttpResponseBadRequest("Confirmation requise.")

            temporary_password = secrets.token_urlsafe(24)
            with transaction.atomic():
                utilisateur.set_password(temporary_password)
                utilisateur.must_change_password = True
                utilisateur.save(
                    update_fields=("password", "must_change_password")
                )
                journaliser_authentification(
                    JournalAuditAuthentification.Action.REINITIALISATION,
                    request.user,
                    utilisateur,
                )
            return self._temporary_password_response(
                request,
                utilisateur,
                temporary_password,
                "Mot de passe réinitialisé",
            )

        return TemplateResponse(
            request,
            "admin/accounts/utilisateur/reset_password_confirm.html",
            {
                **self.admin_site.each_context(request),
                "title": "Réinitialiser le mot de passe",
                "opts": self.model._meta,
                "original": utilisateur,
                "change_url": reverse(
                    "admin:accounts_utilisateur_change",
                    args=[utilisateur.pk],
                ),
            },
        )


@admin.register(JournalAuditAuthentification)
class JournalAuditAuthentificationAdmin(admin.ModelAdmin):
    list_display = (
        "date_action",
        "action",
        "auteur_identifiant",
        "compte_identifiant",
    )
    list_filter = ("action", "date_action")
    search_fields = ("auteur_identifiant", "compte_identifiant")
    readonly_fields = (
        "date_action",
        "action",
        "auteur",
        "auteur_identifiant",
        "compte",
        "compte_identifiant",
    )
    ordering = ("-date_action",)

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
