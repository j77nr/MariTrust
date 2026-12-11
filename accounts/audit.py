from .models import JournalAuditAuthentification


def journaliser_authentification(action, auteur, compte, auteur_identifiant=None):
    JournalAuditAuthentification.objects.create(
        action=action,
        auteur=auteur,
        auteur_identifiant=(
            auteur_identifiant
            if auteur_identifiant is not None
            else auteur.get_username()
        ),
        compte=compte,
        compte_identifiant=compte.get_username(),
    )
