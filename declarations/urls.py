from django.urls import path
from django.views.generic import RedirectView

from . import views

app_name = "declarations"

urlpatterns = [
    path("mes-manifestes/televerser/", views.televerser_manifeste, name="televerser_manifeste"),
    # Compatibilité des anciens favoris : la saisie manuelle n'est plus exposée.
    path(
        "mes-declarations/",
        RedirectView.as_view(pattern_name="espace_declarant"),
        name="mes_declarations",
    ),
    path(
        "mes-declarations/nouvelle/",
        RedirectView.as_view(pattern_name="espace_declarant"),
        name="creer_declaration",
    ),
]
