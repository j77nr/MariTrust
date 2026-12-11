from django.contrib import admin

from .models import (
    AlertePrioritaire,
    Critere,
    EvaluationBL,
    LectureAlertePrioritaire,
    ReferentielDelaisDouaniers,
    ReferentielMotsClefsVagues,
    ReferentielPavillonsMou,
    ReferentielPoidsIso,
    ReferentielReglesDescription,
    ResultatCritere,
    Score,
    ScoreDetail,
)


@admin.register(Critere)
class CritereAdmin(admin.ModelAdmin):
    list_display = ("nom", "categorie", "poids", "actif")
    list_editable = ("poids", "actif")
    list_filter = ("categorie", "actif")
    readonly_fields = (
        "code",
        "nom",
        "categorie",
        "decisionnel",
        "description",
        "description_template",
        "source_reference",
        "motif_inactif",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(Score)
admin.site.register(ScoreDetail)


class ReferentielVersionneAdmin(admin.ModelAdmin):
    """Les versions existantes sont consultables, mais seule une nouvelle version s'ajoute."""

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return ()
        return tuple(field.name for field in obj._meta.fields)

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser and obj is None

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AlertePrioritaire)
class AlertePrioritaireAdmin(admin.ModelAdmin):
    list_display = ("evaluation", "couleur", "cree_le")
    list_filter = ("couleur",)
    readonly_fields = tuple(field.name for field in AlertePrioritaire._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LectureAlertePrioritaire)
class LectureAlertePrioritaireAdmin(admin.ModelAdmin):
    list_display = ("alerte", "agent", "lue_le")
    readonly_fields = tuple(field.name for field in LectureAlertePrioritaire._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EvaluationBL)
class EvaluationBLAdmin(admin.ModelAdmin):
    list_display = ("bl", "score", "niveau", "nb_evalues", "nb_total", "calculee_le")
    list_filter = ("niveau", "plafonne")
    readonly_fields = tuple(field.name for field in EvaluationBL._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return super().has_view_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ResultatCritere)
class ResultatCritereAdmin(admin.ModelAdmin):
    list_display = ("evaluation", "critere", "etat", "points")
    list_filter = ("etat",)
    readonly_fields = tuple(field.name for field in ResultatCritere._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return super().has_view_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ReferentielPoidsIso)
class ReferentielPoidsIsoAdmin(ReferentielVersionneAdmin):
    list_display = ("code_iso", "poids_max_kg", "valid_from", "valid_to", "source_version")
    list_filter = ("source_version",)
    search_fields = ("code_iso", "type_conteneur")


@admin.register(ReferentielMotsClefsVagues)
class ReferentielMotsClefsVaguesAdmin(ReferentielVersionneAdmin):
    list_display = ("mot_clef", "langue", "valid_from", "valid_to", "source_version")
    list_filter = ("langue", "source_version")
    search_fields = ("mot_clef",)


@admin.register(ReferentielReglesDescription)
class ReferentielReglesDescriptionAdmin(ReferentielVersionneAdmin):
    list_display = ("seuil_longueur", "valid_from", "valid_to", "source_version")
    search_fields = ("source_version",)


@admin.register(ReferentielPavillonsMou)
class ReferentielPavillonsMouAdmin(ReferentielVersionneAdmin):
    list_display = ("code_pavillon", "pays", "statut_wgb", "valid_from", "valid_to")
    list_filter = ("statut_wgb", "source_version")
    search_fields = ("code_pavillon", "pays")


@admin.register(ReferentielDelaisDouaniers)
class ReferentielDelaisDouaniersAdmin(ReferentielVersionneAdmin):
    list_display = ("code_transport", "delai_heures", "point_reference", "juridiction", "source_version")
    list_filter = ("juridiction", "point_reference", "source_version")
