from django.contrib import admin

from .models import (
    AvisPrealable,
    Connaissement,
    Conteneur,
    Declaration,
    DeclarationPortEscale,
    ErreurImport,
    HistoriqueTraitement,
    ImportManifest,
    LigneMarchandise,
    MarchandiseDangereuse,
    Navire,
    ObservationEquasis,
    Operateur,
    PartieManifeste,
    PortEscale,
    RevueConnaissement,
    EvenementRevueConnaissement,
    TraitementImportManifest,
)


class PortInline(admin.TabularInline):
    model = DeclarationPortEscale
    extra = 0


@admin.register(Operateur)
class OperateurAdmin(admin.ModelAdmin):
    list_display = (
        "nom",
        "code_consignataire",
        "code_guce",
        "statut",
        "date_premiere_transaction",
        "nb_infractions",
    )
    list_filter = ("statut",)
    search_fields = ("nom", "code_consignataire", "code_guce")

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


@admin.register(Declaration)
class DeclarationAdmin(admin.ModelAdmin):
    list_display = ("id", "navire", "operateur", "score", "niveau_risque", "statut_traitement", "date_declaration")
    list_filter = ("niveau_risque", "statut_traitement")
    inlines = [PortInline]


admin.site.register([Navire, PortEscale, HistoriqueTraitement])
admin.site.register([
    ImportManifest,
    TraitementImportManifest,
    AvisPrealable,
    Connaissement,
    Conteneur,
    LigneMarchandise,
    PartieManifeste,
    MarchandiseDangereuse,
    ErreurImport,
])


@admin.register(RevueConnaissement)
class RevueConnaissementAdmin(admin.ModelAdmin):
    list_display = (
        "connaissement",
        "statut",
        "responsable",
        "mis_a_jour_le",
    )
    list_filter = ("statut",)
    search_fields = ("connaissement__numero_bl", "connaissement__reference_sic")
    readonly_fields = ("connaissement", "statut", "responsable", "cree_le", "mis_a_jour_le")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EvenementRevueConnaissement)
class EvenementRevueConnaissementAdmin(admin.ModelAdmin):
    list_display = ("revue", "statut_avant", "statut_apres", "auteur", "cree_le")
    list_filter = ("statut_avant", "statut_apres")
    readonly_fields = tuple(field.name for field in EvenementRevueConnaissement._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ObservationEquasis)
class ObservationEquasisAdmin(admin.ModelAdmin):
    list_display = (
        "connaissement",
        "correspondance_imo",
        "constat_psc",
        "date_consultation",
        "agent",
        "enregistre_le",
    )
    list_filter = ("correspondance_imo", "constat_psc", "date_consultation")
    readonly_fields = (
        "connaissement",
        "agent",
        "correspondance_imo",
        "constat_psc",
        "date_evenement",
        "autorite_source",
        "date_consultation",
        "commentaire",
        "enregistre_le",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
