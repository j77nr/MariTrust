from django import forms
from django.utils import timezone

from declarations.models import ObservationEquasis, RevueConnaissement


class ObservationEquasisForm(forms.ModelForm):
    class Meta:
        model = ObservationEquasis
        fields = (
            "correspondance_imo",
            "constat_psc",
            "date_evenement",
            "autorite_source",
            "date_consultation",
            "commentaire",
        )
        widgets = {
            "date_evenement": forms.DateInput(
                format="%Y-%m-%d",
                attrs={"type": "date"},
            ),
            "date_consultation": forms.DateInput(
                format="%Y-%m-%d",
                attrs={"type": "date"},
            ),
            "commentaire": forms.Textarea(attrs={"rows": 3, "maxlength": 500}),
        }
        labels = {
            "correspondance_imo": "Correspondance de l'IMO",
            "constat_psc": "Constat PSC",
            "date_evenement": "Date de l'événement (si détention ou inspection)",
            "autorite_source": "Autorité PSC source",
            "date_consultation": "Date de consultation Equasis",
            "commentaire": "Commentaire bref",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css_class = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs["class"] = css_class

    def clean(self):
        cleaned_data = super().clean()
        identity = cleaned_data.get("correspondance_imo")
        finding = cleaned_data.get("constat_psc")
        event_date = cleaned_data.get("date_evenement")
        consulted_on = cleaned_data.get("date_consultation")
        authority = cleaned_data.get("autorite_source", "").strip()
        event_findings = {
            ObservationEquasis.ConstatPSC.DETENTION,
            ObservationEquasis.ConstatPSC.INSPECTION_SANS_DETENTION,
        }

        if finding in event_findings:
            if identity != ObservationEquasis.CorrespondanceIMO.CONFIRMEE:
                self.add_error(
                    "correspondance_imo",
                    "Confirmez l'IMO avant d'associer un événement PSC au navire.",
                )
            if not event_date:
                self.add_error("date_evenement", "Indiquez la date de l'événement rapporté.")
            if not authority:
                self.add_error("autorite_source", "Indiquez l'autorité PSC consultée.")
        elif finding == ObservationEquasis.ConstatPSC.AUCUN_EVENEMENT:
            cleaned_data["date_evenement"] = None
            cleaned_data["autorite_source"] = ""
        elif event_date:
            self.add_error(
                "date_evenement",
                "Une date d'événement n'est utile que pour une détention ou une inspection.",
            )
        if event_date and consulted_on and event_date > consulted_on:
            self.add_error(
                "date_evenement",
                "La date de l'événement ne peut pas être postérieure à la consultation.",
            )
        if consulted_on and consulted_on > timezone.localdate():
            self.add_error(
                "date_consultation",
                "La date de consultation ne peut pas être dans le futur.",
            )
        return cleaned_data


class RevueConnaissementForm(forms.Form):
    """Action minimale de suivi d'un BL par un agent de contrôle."""

    statut = forms.ChoiceField(label="Action de revue")
    commentaire = forms.CharField(
        label="Constat ou commentaire",
        required=False,
        max_length=1000,
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "maxlength": 1000,
                "placeholder": "Ajoutez un constat interne si nécessaire.",
            }
        ),
    )

    def __init__(self, *args, revue=None, **kwargs):
        super().__init__(*args, **kwargs)
        statut = revue.statut if revue else RevueConnaissement.Statut.NOUVEAU
        choices = {
            RevueConnaissement.Statut.NOUVEAU: [
                (RevueConnaissement.Statut.EN_EXAMEN, "Prendre en charge"),
            ],
            RevueConnaissement.Statut.EN_EXAMEN: [
                (RevueConnaissement.Statut.EN_EXAMEN, "Ajouter un constat"),
                (RevueConnaissement.Statut.ANALYSE, "Valider l'analyse"),
            ],
            RevueConnaissement.Statut.ANALYSE: [
                (RevueConnaissement.Statut.EN_EXAMEN, "Rouvrir l'examen"),
            ],
        }
        self.fields["statut"].choices = choices[statut]
        self.fields["statut"].widget.attrs["class"] = "form-select form-select-sm"
        self.fields["commentaire"].widget.attrs["class"] = "form-control form-control-sm"
