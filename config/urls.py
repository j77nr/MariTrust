from pathlib import Path

from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.conf import settings
from django.contrib.staticfiles import finders
from django.http import Http404
from django.urls import include, path
from django.views.static import serve

from accounts.views import accueil, changer_mot_de_passe


def servir_fichier_statique(request, chemin):
    """Résout les fichiers du projet et des applications Django, même sans DEBUG."""
    fichier = finders.find(chemin)
    if not fichier:
        raise Http404("Fichier statique introuvable.")
    fichier = Path(fichier)
    return serve(request, fichier.name, document_root=fichier.parent)


urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("connexion/", auth_views.LoginView.as_view(), name="login"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
    path(
        "compte/changer-mot-de-passe/",
        changer_mot_de_passe,
        name="changer_mot_de_passe",
    ),
    path("", accueil, name="accueil"),
    path("", include("declarations.urls")),
    path("", include("dashboard.urls")),
]

# Le serveur Django local ne sert pas les fichiers statiques automatiquement
# lorsque DEBUG=False. Cette règle est limitée au développement.
if settings.DEBUG is False:
    urlpatterns.insert(
        0,
        path("static/<path:chemin>", servir_fichier_statique),
    )

handler403 = "accounts.views.erreur_403"
handler404 = "accounts.views.erreur_404"