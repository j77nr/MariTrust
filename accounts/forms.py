import secrets

from django import forms
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import ValidationError

from .models import Utilisateur


class UtilisateurCreationForm(forms.ModelForm):
    temporary_password = None

    class Meta:
        model = Utilisateur
        fields = (
            "username",
            "first_name",
            "last_name",
            "email",
            "role",
            "societe",
            "is_active",
            "is_staff",
            "is_superuser",
            "groups",
            "user_permissions",
        )

    def save(self, commit=True):
        utilisateur = super().save(commit=False)
        self.temporary_password = secrets.token_urlsafe(24)
        utilisateur.set_password(self.temporary_password)
        utilisateur.must_change_password = True
        if commit:
            utilisateur.save()
            self.save_m2m()
        return utilisateur


class ChangementMotDePasseForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

    def clean(self):
        donnees = super().clean()
        nouveau_mot_de_passe = donnees.get("new_password1")
        if nouveau_mot_de_passe and self.user.check_password(nouveau_mot_de_passe):
            self.add_error(
                "new_password2",
                ValidationError(
                    "Le nouveau mot de passe doit être différent du mot de passe provisoire."
                ),
            )
        return donnees
