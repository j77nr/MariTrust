"""
Formulaires pour l'application 'declarations'.

Contient :
- valider_imo() : validation du numéro IMO selon l'algorithme de checksum.
- DeclarationForm : formulaire principal rencontré par un déclarant.
- DeclarationPortEscaleForm : formulaire interne pour un port d'escale.
- PortEscaleFormSet : factory de formset dynamique pour les escales.
"""
from django import forms
from django.core.exceptions import ValidationError
from django.forms import inlineformset_factory
from .models import Declaration, DeclarationPortEscale


class ManifestUploadForm(forms.Form):
    """Valide l'enveloppe du fichier avant son import ANTASER tolérant."""

    fichier = forms.FileField(
        label="Manifeste ANTASER (.xml)",
        help_text="Fichier XML ANTASER, 10 Mo maximum.",
        widget=forms.ClearableFileInput(attrs={"accept": ".xml,application/xml,text/xml"}),
    )

    taille_max_octets = 10 * 1024 * 1024

    def clean_fichier(self):
        fichier = self.cleaned_data["fichier"]
        if not fichier.name.lower().endswith(".xml"):
            raise ValidationError("Seuls les fichiers XML ANTASER (.xml) sont acceptés.")
        if fichier.size > self.taille_max_octets:
            raise ValidationError("Le manifeste dépasse la taille maximale de 10 Mo.")
        return fichier


# ─── VALIDATION IMO (chiffre de contrôle maritime) ──────────────────────────
def valider_imo(imo):
    """
    Valide un numéro IMO (International Maritime Organization).

    Format : 7 chiffres. Les 6 premiers sont l'identifiant, le 7e est un
    chiffre de contrôle calculé ainsi :
        total = d[0]*7 + d[1]*6 + d[2]*5 + d[3]*4 + d[4]*3 + d[5]*2
        contrôle = total % 10  → doit === d[6]

    Exemple : 9074729 → 9×7+0×6+7×5+4×4+7×3+2×2 = 139 → 139%10=9 ✓
    """
    imo = str(imo).strip()
    # ✓ 7 chiffres exactement
    if len(imo) != 7 or not imo.isdigit():
        raise ValidationError("Le numéro IMO doit contenir exactement 7 chiffres.")
    # ✓ checksum avec poids décroissants [7,6,5,4,3,2]
    poids = [7, 6, 5, 4, 3, 2]
    total = sum(int(d) * p for d, p in zip(imo[:6], poids))
    if total % 10 != int(imo[6]):
        raise ValidationError("Numéro IMO invalide (chiffre de contrôle incorrect).")
    return imo


# ─── FORMULAIRE PRINCIPAL ────────────────────────────────────────────────────
class DeclarationForm(forms.ModelForm):
    """
    Formulaire principal de création d'une déclaration anticipée.

    Les 3 champs 'navire_*' sont des CharField LIBRES (saisie manuelle),
    pas des dropdowns. Le lien vers le modèle Navire se fait dans views.py
    via get_or_create(numero_imo=...).
    """

    # 1) Nom du navire — saisie libre car le navire peut être inconnu du système
    navire_nom = forms.CharField(
        label="Nom du navire", max_length=150,
        help_text="Recherche par IMO. Si le navire n'existe pas, il sera créé.",
    )
    # 2) Numéro IMO — identifiant unique immuable du navire (validé par checksum)
    navire_imo = forms.CharField(
        label="Numéro IMO", max_length=10,
        help_text="7 chiffres (ex: 9074729).",
    )
    # 3) Pavillon — requis logiquement pour un navire nouveau, mais optionnel
    #    au niveau du formulaire car inutile si le navire existe déjà en base
    navire_pavillon = forms.CharField(
        label="Pavillon", max_length=100, required=False,
        help_text="Requis seulement si le navire est nouveau.",
    )

    class Meta:
        model = Declaration  # Modèle lié

        # ← 6 champs du modèle que le déclarant saisit directement
        # Les champs calculés (score, niveau_risque, statut_traitement)
        # sont INTENTIONNELLEMENT absents → invisibles au déclarant
        fields = [
            "type_marchandise", "poids_declare_kg", "type_conteneur",
            "valeur_declaree", "moyen_paiement", "date_arrivee_prevue",
        ]
        widgets = {
            # datetime-local → <input type="datetime-local"> (picker HTML5 natif)
            "date_arrivee_prevue": forms.DateTimeInput(
                attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
            ),
        }

    def __init__(self, *args, **kwargs):
        """Applique la classe CSS Bootstrap à tous les widgets du formulaire."""
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"
        # moyen_paiement utilise un <select> → classe form-select
        self.fields["moyen_paiement"].widget.attrs["class"] = "form-select"

    def clean_navire_imo(self):
        """Valide le numéro IMO via l'algorithme de checksum (appelé automatiquement)."""
        return valider_imo(self.cleaned_data["navire_imo"])


# ─── FORMULAIRE PORT D'ESCALE (utilisé dans le formset) ──────────────────────
class DeclarationPortEscaleForm(forms.ModelForm):
    """Un seul port d'escale dans le formulaire de création de déclaration."""
    class Meta:
        model = DeclarationPortEscale       # Table pivot : déclaration ↔ port
        fields = ["port_escale"]

    def __init__(self, *args, **kwargs):
        """Rend le port optionnel (required=False) → ligne vide ignorée."""
        super().__init__(*args, **kwargs)
        self.fields["port_escale"].required = False
        self.fields["port_escale"].widget.attrs["class"] = "form-select"


# ─── FACTORY : FORMSET DE PORTS (jusqu'à 10 ports) ───────────────────────────
# Crée 10 formulaires PortEscale affichés simultanément.
# L'ordre de passage est assigné dans views.py via enumerate().
PortEscaleFormSet = inlineformset_factory(
    Declaration,                     # Modèle PARENT
    DeclarationPortEscale,           # Modèle ENFANT (liaison)
    form=DeclarationPortEscaleForm,  # Formulaire interne
    extra=10,                        # 10 formulaires vides par défaut
    max_num=10,                      # Maximum 10 ports
    validate_max=True,               # Active la limite max_num
    can_delete=False,                # Pas de case "supprimer"
)
