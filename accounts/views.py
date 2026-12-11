from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.debug import sensitive_post_parameters

from .audit import journaliser_authentification
from .forms import ChangementMotDePasseForm
from .models import JournalAuditAuthentification


@login_required
def accueil(request):
    """Envoie chaque utilisateur vers son espace selon son rôle."""
    cibles = {
        "declarant": "espace_declarant",
        "agent": "evaluations_manifestes_agent",
        "admin": "espace_admin",
    }
    return redirect(cibles.get(request.user.role, "login"))


@sensitive_post_parameters()
@login_required
def changer_mot_de_passe(request):
    form = ChangementMotDePasseForm(
        request.user,
        request.POST or None,
    )
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            utilisateur = form.save()
            utilisateur.must_change_password = False
            utilisateur.save(update_fields=["must_change_password"])
            journaliser_authentification(
                JournalAuditAuthentification.Action.CHANGEMENT,
                utilisateur,
                utilisateur,
            )
        update_session_auth_hash(request, utilisateur)
        messages.success(request, "Votre mot de passe a été modifié.")
        return redirect("accueil")

    return render(
        request,
        "registration/password_change.html",
        {
            "form": form,
            "premiere_connexion": request.user.must_change_password,
        },
    )


# Les fonctions `erreur_403` et `erreur_404` sont des gestionnaires d'erreurs personnalisés pour les codes d'état HTTP 403 (Accès interdit) et 404 (Page introuvable). Elles affichent une page d'erreur adaptée à l'utilisateur connecté, en fournissant un contexte approprié pour chaque type d'erreur.

def erreur_403(request, exception=None):
    """Affiche une page d'accès interdit adaptée à l'utilisateur connecté."""
    context = {"error_code": "403", "error_title": "Accès interdit"}
    if request.user.is_authenticated:
        context["espace_url"] = {
            "declarant": "espace_declarant",
            "agent": "evaluations_manifestes_agent",
            "admin": "espace_admin",
        }.get(request.user.role)
    return render(request, "403.html", context, status=403)


def erreur_csrf(request, reason=""):
    """Explique comment récupérer après le rejet sécurisé d'un formulaire."""
    return render(request, "403_csrf.html", status=403)


def erreur_404(request, exception=None):
    """Affiche une page lisible lorsqu'une ressource n'existe pas."""
    context = {"error_code": "404", "error_title": "Page introuvable"}
    if request.user.is_authenticated:
        context["espace_url"] = {
            "declarant": "espace_declarant",
            "agent": "evaluations_manifestes_agent",
            "admin": "espace_admin",
        }.get(request.user.role)
    return render(request, "404.html", context, status=404)
