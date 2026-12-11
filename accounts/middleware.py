from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse


class ChangementMotDePasseObligatoireMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        utilisateur = request.user
        prefixe_statique = f"/{settings.STATIC_URL.lstrip('/')}"
        if (
            utilisateur.is_authenticated
            and utilisateur.must_change_password
            and request.path_info
            not in {
                reverse("changer_mot_de_passe"),
                reverse("logout"),
            }
            and not request.path_info.startswith(prefixe_statique)
        ):
            return redirect("changer_mot_de_passe")
        return self.get_response(request)
