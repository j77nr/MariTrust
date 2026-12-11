from django import forms
from django.core.exceptions import ValidationError
from django.forms import BaseModelFormSet, modelformset_factory

from .models import Critere


class CritereAdminForm(forms.ModelForm):
    poids = forms.IntegerField(
        min_value=0,
        max_value=100,
        label="Poids",
        widget=forms.NumberInput(
            attrs={"class": "form-control form-control-sm mt-weight-input", "min": 0, "max": 100}
        ),
    )
    actif = forms.BooleanField(
        required=False,
        label="Actif",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    class Meta:
        model = Critere
        fields = ["poids", "actif"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["poids"].widget.attrs["aria-label"] = f"Poids de {self.instance.nom}"
        self.fields["actif"].widget.attrs["aria-label"] = f"Activer {self.instance.nom}"


class CritereAdminBaseFormSet(BaseModelFormSet):
    """Empêche une configuration active dont le maximum dépasserait 100 points."""

    def clean(self):
        super().clean()
        if any(self.errors):
            return

        total = sum(
            form.cleaned_data.get("poids", 0)
            for form in self.forms
            if form.cleaned_data.get("actif") and form.instance.decisionnel
        )
        if total > 100:
            raise ValidationError(
                "Le total des critères décisionnels actifs ne peut pas dépasser 100 points."
            )


CritereAdminFormSet = modelformset_factory(
    Critere,
    form=CritereAdminForm,
    formset=CritereAdminBaseFormSet,
    extra=0,
)
