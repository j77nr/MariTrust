"""
Vues pour l'application 'declarations'.

Contient :
- creer_declaration : vue principale pour déposer une nouvelle déclaration.
- mes_declarations : liste des déclarations du déclarant connecté.

Sécurité :
- @login_required : exige une authentification.
- _verifier_declarant_avec_societe : vérifie le rôle et la société.
"""
from django.contrib import messages                    # Framework de notifications (messages.info)
from django.contrib.auth.decorators import login_required  # Exige l'authentification
from django.core.exceptions import PermissionDenied    # Lève HTTP 403
from django.db import transaction                      # Pour la gestion ACID (rollback)
from django.shortcuts import redirect, render          # Fonctions utilitaires Django
from django.views.decorators.cache import never_cache

from .forms import (  # Import des formulaires
    DeclarationForm,
    ManifestUploadForm,
    PortEscaleFormSet,
)
from .models import Declaration, Navire               # Import des modèles
from .services.import_antaser import recevoir_contenu


# ─── FONCTION D'AIDE : vérification des droits ────────────────────────────────
def _verifier_declarant_avec_societe(request):
    """
    Vérifie que l'utilisateur connecté :
    1) A le rôle 'declarant' (et non 'agent' ou 'admin').  ← est_declarant
    2) Est rattaché à une société (operateur).            ← societe_id

    Lance PermissionDenied → HTTP 403 si l'une de ces conditions échoue.
    → Garantit qu'un agent ne peut pas accéder aux routes du déclarant.
    """
    if not request.user.est_declarant:
        raise PermissionDenied("Seuls les déclarants peuvent accéder à cet espace.")
    if request.user.societe_id is None:
        raise PermissionDenied("Votre compte déclarant n'est rattaché à aucune société.")


@never_cache
@login_required
def televerser_manifeste(request):
    """Téléverse un manifeste XML pour la société du déclarant connecté.

    Le fichier est importé de façon tolérante : une ligne XML invalide est
    journalisée sans empêcher l'enregistrement des autres BL du manifeste.
    """
    _verifier_declarant_avec_societe(request)

    if request.method == "POST":
        form = ManifestUploadForm(request.POST, request.FILES)
        if form.is_valid():
            fichier = form.cleaned_data["fichier"]
            import_manifest, traitement, cree = recevoir_contenu(
                fichier.read(),
                fichier.name,
                deposant=request.user,
                operateur=request.user.societe,
            )
            if (
                import_manifest.operateur_id is not None
                and import_manifest.operateur_id != request.user.societe_id
            ):
                form.add_error(
                    "fichier",
                    "Ce manifeste ne peut pas être associé à votre société.",
                )
            else:
                if cree:
                    messages.success(
                        request,
                        "Le manifeste a été reçu et placé en file de traitement. "
                        "Vous pouvez continuer à travailler pendant son analyse.",
                    )
                else:
                    messages.info(
                        request,
                        "Ce manifeste a déjà été reçu. Son état de traitement est affiché ci-dessous.",
                    )
                return redirect("espace_declarant")
    else:
        form = ManifestUploadForm()
    return render(request, "declarations/manifest_upload.html", {"form": form})


# ─── VUE : Création d'une déclaration ─────────────────────────────────────────
@login_required
def creer_declaration(request):
    """
    Affiche et traite le formulaire de creation d'une declaration anticipée.
    Flux : droits -> validation -> creation Navire (get_or_create) -> escales -> save.
    """
    _verifier_declarant_avec_societe(request)   # HTTP 403 si droits insuffisants

    declaration = Declaration()
    if request.method == "POST":
        form = DeclarationForm(request.POST, instance=declaration)
        formset = PortEscaleFormSet(request.POST, instance=declaration)
        if form.is_valid() and formset.is_valid():  # ← Validation côté serveur
            with transaction.atomic():  # ← ACID : tout ou rien (rollback si erreur)
                # --- Saisie libre du navire (3 champs CharField) ---
                # Numéro IMO (validé checksum via form.clean_navire_imo)
                navire_imo = form.cleaned_data["navire_imo"]
                # Nom saisi par le déclarant
                navire_nom = form.cleaned_data["navire_nom"]
                # Pavillon saisi (ex: TG, FR) — requis seulement si navire nouveau
                navire_pavillon = form.cleaned_data["navire_pavillon"]

                # BUG FIX : pavillon validé AVANT get_or_create
                # sinon : navire créé avec pavillon="Inconnu" par défaut
                if not Navire.objects.filter(numero_imo=navire_imo).exists() and not navire_pavillon:
                    form.add_error(
                        "navire_pavillon",
                        "Le pavillon est requis pour un nouveau navire."
                    )
                    return render(request, "declarations/declaration_form.html", {
                        "form": form, "formset": formset, "societe": request.user.societe,
                    })

                # get_or_create : cherche par numero_imo → crée si absent
                # defaults = valeurs utilisées SEULEMENT si le navire est absent
                navire, navire_cree = Navire.objects.get_or_create(
                    numero_imo=navire_imo,
                    defaults={"nom": navire_nom, "pavillon_actuel": navire_pavillon or "Inconnu"},
                )
                # Le navire existe → on ne modifie JAMAIS ses champs (historique préservé)
                if not navire_cree:
                    # Le navire existe : on ne modifie JAMAIS ses champs
                    if navire.nom != navire_nom:
                        messages.info(
                            request,
                            f"Navire existant conservé : {navire.nom} (IMO {navire_imo})."
                        )

                # Assemblage : on règle les FK manuellement (commit=False)
                declaration = form.save(commit=False)
                declaration.declarant = request.user        # Lié au déclarant connecté
                declaration.operateur = request.user.societe  # Société (impossible à falsifier)
                declaration.navire = navire                 # Navire créé ou récupéré ci-dessus
                declaration.save()  # → déclenche post_save si signal : scoring

                # Enregistrement des escales (ordonnérées selon l'ordre de saisie)
                for ordre, escale in enumerate(formset.save(commit=False), start=1):
                    escale.declaration = declaration
                    escale.ordre_passage = ordre   # Position 1,2,3... dans le trajet
                    escale.save()

                return redirect("declarations:mes_declarations")  # → page de liste
    else:
        form = DeclarationForm(instance=declaration)
        formset = PortEscaleFormSet(instance=declaration)
    return render(request, "declarations/declaration_form.html", {
        "form": form, "formset": formset, "societe": request.user.societe,
    })


@login_required
def mes_declarations(request):
    """Affiche les déclarations du déclarant connecté.

    Optimisations SQL :
    - select_related : jointure pour éviter le problème N+1 (navire, opérateur)
    - prefetch_related : chargement anticipé des escales

    Le déclarant ne voit JAMAIS le score ou le niveau_risque.
    """
    _verifier_declarant_avec_societe(request)   # HTTP 403 si droits insuffisants

    # Filtrage : seulement les déclarations du déclarant connecté
    declarations = (
        Declaration.objects.filter(declarant=request.user)
        .select_related("navire", "operateur")  # Eager join pour éviter N+1
        .prefetch_related("declarationportescale_set__port_escale")  # Escales
    )
    return render(request, "declarations/declaration_list.html", {"declarations": declarations})
