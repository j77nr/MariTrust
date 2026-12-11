from django.urls import path

from . import views

urlpatterns = [
    path("declarant/", views.EspaceDeclarant.as_view(), name="espace_declarant"),
    path(
        "declarant/imports/etat/",
        views.EtatImportsDeclarant.as_view(),
        name="etat_imports_declarant",
    ),
    path(
        "declarant/manifestes/<uuid:manifest_id>/erreurs/",
        views.ErreursImportDeclarant.as_view(),
        name="erreurs_import_declarant",
    ),
    path("agent/", views.EspaceAgent.as_view(), name="espace_agent"),
    path(
        "agent/manifestes/",
        views.EvaluationsManifestesAgent.as_view(),
        name="evaluations_manifestes_agent",
    ),
    path(
        "agent/manifestes/<uuid:bl_id>/equasis/",
        views.ObservationEquasisAgent.as_view(),
        name="observation_equasis_agent",
    ),
    path(
        "agent/manifestes/<uuid:bl_id>/revue/",
        views.RevueConnaissementAgent.as_view(),
        name="revue_connaissement_agent",
    ),
    path(
        "agent/alertes/<uuid:alerte_id>/lire/",
        views.LireAlertePrioritaireAgent.as_view(),
        name="lire_alerte_prioritaire_agent",
    ),
    path(
        "agent/manifestes/notifications/lire/",
        views.LireNotificationsManifestesAgent.as_view(),
        name="lire_notifications_manifestes_agent",
    ),
    path(
        "agent/manifestes/notifications/",
        views.NotificationsManifestesAgent.as_view(),
        name="notifications_manifestes_agent",
    ),
    path("administration/", views.EspaceAdmin.as_view(), name="espace_admin"),
]
