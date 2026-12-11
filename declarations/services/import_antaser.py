"""Import tolérant aux erreurs des notifications DAD ANTASER."""

import hashlib
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.db import OperationalError, close_old_connections, transaction
from django.db.models import Q
from django.utils import timezone

from declarations.models import (
    AvisPrealable,
    Connaissement,
    Conteneur,
    ErreurImport,
    ImportManifest,
    LigneMarchandise,
    MarchandiseDangereuse,
    Navire,
    NotificationManifesteAgent,
    PartieManifeste,
    TraitementImportManifest,
)


class ImportAntaserError(ValueError):
    """Erreur de donnée localisée, journalisée sans interrompre le fichier."""


logger = logging.getLogger(__name__)

# Le serveur web de développement n'exécute qu'un import à la fois : SQLite
# n'est pas adapté à plusieurs écrivains concurrents. En production, la même
# file est consommée par la commande ``traiter_imports`` dans un processus dédié.
_worker_local = ThreadPoolExecutor(max_workers=1, thread_name_prefix="maritrust-import")
TRAITEMENT_ABANDONNE_APRES = timedelta(minutes=5)
PHASE_EVALUATION = "Évaluation des BL"


def diffuser_nouveau_manifeste(manifeste_id):
    """Diffuse aux Agents les métadonnées d'un manifeste après son enregistrement."""
    manifeste = (
        ImportManifest.objects.select_related("deposant", "operateur")
        .filter(pk=manifeste_id)
        .first()
    )
    if manifeste is None:
        return

    channel_layer = get_channel_layer()
    if channel_layer is None:
        logger.warning(
            "Aucun canal temps réel disponible pour le manifeste %s", manifeste_id
        )
        return

    async_to_sync(channel_layer.group_send)(
        "alertes_agents",
        {
            "type": "manifeste.nouveau",
            "manifeste": {
                "id": str(manifeste.pk),
                "nom_fichier": manifeste.nom_fichier,
                "societe": manifeste.operateur.nom if manifeste.operateur else "",
                "deposant": (
                    manifeste.deposant.get_full_name() or manifeste.deposant.username
                    if manifeste.deposant
                    else ""
                ),
                "statut": manifeste.get_statut_display(),
                "recu_le": manifeste.recu_le.isoformat(),
            },
        },
    )


def importer_fichier(chemin, deposant=None, operateur=None):
    """Importe un fichier ANTASER et renvoie l'objet ``ImportManifest`` créé."""
    path = Path(chemin)
    return importer_contenu(
        path.read_bytes(), path.name, deposant=deposant, operateur=operateur
    )


def recevoir_contenu(
    contenu,
    nom_fichier="manifest.xml",
    deposant=None,
    operateur=None,
    *,
    lancer_worker_local=True,
):
    """Enregistre rapidement un manifeste et place son traitement en file.

    Cette fonction ne parse ni ne score le fichier : la réponse HTTP de dépôt
    reste donc courte, même lorsqu'un manifeste contient plusieurs centaines de
    BL. Elle retourne ``(manifeste, traitement, cree)``.
    """
    contenu_bytes = contenu.encode("utf-8") if isinstance(contenu, str) else contenu
    empreinte = hashlib.sha256(contenu_bytes).hexdigest()
    contenu_texte = _decoder(contenu_bytes)

    with transaction.atomic():
        import_manifest, cree = ImportManifest.objects.get_or_create(
            empreinte_sha256=empreinte,
            defaults={
                "nom_fichier": nom_fichier,
                "contenu_xml": contenu_texte,
                "deposant": deposant,
                "operateur": operateur,
            },
        )
        if not cree:
            return import_manifest, None, False

        traitement = TraitementImportManifest.objects.create(
            import_manifest=import_manifest,
        )
        from accounts.models import Utilisateur

        agents_actifs = Utilisateur.objects.filter(
            role=Utilisateur.Role.AGENT,
            is_active=True,
        ).only("pk")
        NotificationManifesteAgent.objects.bulk_create(
            [
                NotificationManifesteAgent(
                    manifeste=import_manifest,
                    agent_id=agent.pk,
                )
                for agent in agents_actifs
            ]
        )
        if lancer_worker_local and settings.IMPORT_WORKER_LOCAL:
            transaction.on_commit(
                lambda: _worker_local.submit(_executer_dans_worker_local)
            )
        transaction.on_commit(
            lambda manifeste_id=import_manifest.pk: diffuser_nouveau_manifeste(
                manifeste_id
            )
        )
    return import_manifest, traitement, True


def importer_contenu(contenu, nom_fichier="manifest.xml", deposant=None, operateur=None):
    """Compatibilité synchrone pour commandes et tests d'import.

    Le dépôt web utilise ``recevoir_contenu``. Cette API historique attend, elle,
    la fin du traitement afin de préserver les tests et l'usage en ligne de commande.
    """
    import_manifest, traitement, cree = recevoir_contenu(
        contenu,
        nom_fichier,
        deposant=deposant,
        operateur=operateur,
        lancer_worker_local=False,
    )
    if not cree:
        return import_manifest
    executer_traitement_import(traitement.pk)
    import_manifest.refresh_from_db()
    return import_manifest


def _executer_dans_worker_local():
    """Traite la file locale avec une connexion isolée des requêtes HTTP."""
    close_old_connections()
    try:
        while executer_prochain_traitement():
            pass
    finally:
        close_old_connections()


def executer_prochain_traitement():
    """Réclame et exécute la prochaine tâche ; utilisé par le worker dédié."""
    try:
        _reinitialiser_traitements_abandonnes()
        traitement_id = (
            TraitementImportManifest.objects.filter(
                statut=TraitementImportManifest.Statut.EN_ATTENTE
            )
            .order_by("cree_le")
            .values_list("pk", flat=True)
            .first()
        )
        if traitement_id is None:
            return False
        return executer_traitement_import(traitement_id)
    except OperationalError:
        # Un autre processus peut terminer une courte écriture SQLite. La
        # tâche reste en attente, le worker la retrouvera à son prochain tour.
        logger.warning("File d'import momentanément occupée ; nouvel essai au prochain cycle.")
        return False


def _reinitialiser_traitements_abandonnes():
    """Remet en file les traitements dont le worker n'envoie plus de heartbeat."""
    maintenant = timezone.now()
    limite = maintenant - TRAITEMENT_ABANDONNE_APRES
    est_abandonne = Q(heartbeat_le__lt=limite) | (
        Q(heartbeat_le__isnull=True)
        & (Q(demarre_le__lt=limite) | Q(demarre_le__isnull=True))
    )
    candidats = TraitementImportManifest.objects.filter(
        statut=TraitementImportManifest.Statut.EN_COURS
    ).filter(est_abandonne)

    with transaction.atomic():
        ids = list(candidats.select_for_update().values_list("pk", flat=True))
        if not ids:
            return 0
        recuperes = TraitementImportManifest.objects.filter(
            pk__in=ids,
            statut=TraitementImportManifest.Statut.EN_COURS,
        ).filter(est_abandonne).update(
            statut=TraitementImportManifest.Statut.EN_ATTENTE,
            heartbeat_le=None,
            termine_le=None,
            erreur="",
        )

    if recuperes:
        logger.warning("Reprise de %s traitement(s) de manifeste interrompu(s).", recuperes)
    return recuperes


def executer_traitement_import(traitement_id):
    """Exécute une tâche persistée, avec verrouillage avant tout traitement."""
    with transaction.atomic():
        traitement = (
            TraitementImportManifest.objects.select_for_update()
            .select_related("import_manifest")
            .filter(pk=traitement_id)
            .first()
        )
        if traitement is None or traitement.statut != TraitementImportManifest.Statut.EN_ATTENTE:
            return False
        reprendre_evaluation = traitement.phase == PHASE_EVALUATION
        traitement.statut = TraitementImportManifest.Statut.EN_COURS
        traitement.demarre_le = timezone.now()
        traitement.heartbeat_le = traitement.demarre_le
        champs_a_mettre_a_jour = ["statut", "demarre_le", "heartbeat_le"]
        if not reprendre_evaluation:
            traitement.phase = "Lecture du manifeste"
            traitement.bl_total = 0
            traitement.bl_traites = 0
            champs_a_mettre_a_jour.extend(["phase", "bl_total", "bl_traites"])
        traitement.save(update_fields=champs_a_mettre_a_jour)
        import_manifest = traitement.import_manifest
        import_manifest.statut = ImportManifest.Statut.EN_COURS
        import_manifest.save(update_fields=["statut"])

    try:
        import_reussi = _importer_donnees(import_manifest, traitement_id=traitement_id)
        if not import_reussi:
            TraitementImportManifest.objects.filter(pk=traitement_id).update(
                statut=TraitementImportManifest.Statut.ECHEC,
                phase="Import interrompu",
                erreur="Le fichier ne peut pas être traité. Consultez les anomalies d'import.",
                termine_le=timezone.now(),
                heartbeat_le=timezone.now(),
            )
            return True

        total_bl = Connaissement.objects.filter(
            avis_prealable__import_manifest=import_manifest
        ).count()
        deja_traites = min(traitement.bl_traites, total_bl) if reprendre_evaluation else 0
        _mettre_a_jour_progression(
            traitement_id,
            phase=PHASE_EVALUATION,
            bl_total=total_bl,
            bl_traites=deja_traites,
        )
        _evaluer_connaissements_importes(
            import_manifest.pk,
            traitement_id=traitement_id,
            deja_traites=deja_traites,
        )
        statut = (
            ImportManifest.Statut.PARTIEL
            if import_manifest.erreurs.exists()
            else ImportManifest.Statut.TERMINE
        )
        _finaliser(import_manifest, statut)

        TraitementImportManifest.objects.filter(pk=traitement_id).update(
            statut=TraitementImportManifest.Statut.TERMINE,
            phase="Traitement terminé",
            termine_le=timezone.now(),
            heartbeat_le=timezone.now(),
        )
    except Exception as error:
        logger.exception("Échec technique du traitement du manifeste %s", import_manifest.pk)
        _journaliser_erreur(import_manifest, "traitement", str(error))
        _finaliser(import_manifest, ImportManifest.Statut.ECHEC)
        TraitementImportManifest.objects.filter(pk=traitement_id).update(
            statut=TraitementImportManifest.Statut.ECHEC,
            phase="Échec technique",
            erreur=str(error),
            termine_le=timezone.now(),
            heartbeat_le=timezone.now(),
        )
    return True


def _mettre_a_jour_progression(traitement_id, *, phase, bl_total, bl_traites):
    """Écrit un état compact, lisible par l'espace déclarant et le worker."""
    TraitementImportManifest.objects.filter(pk=traitement_id).update(
        phase=phase,
        bl_total=bl_total,
        bl_traites=bl_traites,
        heartbeat_le=timezone.now(),
    )


def _actualiser_heartbeat(traitement_id):
    if traitement_id is not None:
        TraitementImportManifest.objects.filter(pk=traitement_id).update(
            heartbeat_le=timezone.now()
        )


def _importer_donnees(import_manifest, traitement_id=None):
    """Parse et persiste le XML ; les erreurs locales restent tolérées."""
    try:
        # Le texte a déjà été décodé à la réception avec l'encodage déclaré
        # par ANTASER. Le reparcourir comme texte évite de réinterpréter une
        # déclaration ISO-8859-1 après son stockage UTF-8 en base.
        racine = ElementTree.fromstring(import_manifest.contenu_xml)
    except ElementTree.ParseError as error:
        _journaliser_erreur(import_manifest, "xml", str(error), chemin_xml="/")
        _finaliser(import_manifest, ImportManifest.Statut.ECHEC)
        return False

    if racine.tag != "Interchanges":
        _journaliser_erreur(import_manifest, "xml", "Racine attendue : Interchanges.", chemin_xml="/")
        _finaliser(import_manifest, ImportManifest.Statut.ECHEC)
        return False

    _completer_entete(import_manifest, racine)
    message_set = racine.find("MessageSet")
    if message_set is None:
        _journaliser_erreur(import_manifest, "message", "Balise MessageSet absente.")
        _finaliser(import_manifest, ImportManifest.Statut.ECHEC)
        return False

    position_apd = 0
    for notification in message_set.findall("./Messages/Notification"):
        for apd_element in notification.findall("./liste-apd/apd"):
            position_apd += 1
            _actualiser_heartbeat(traitement_id)
            avis = _importer_apd(import_manifest, apd_element, position_apd)
            if avis is None:
                continue
            for bl_element in avis_source(apd_element):
                _importer_connaissement(import_manifest, avis, bl_element, position_apd)
                _actualiser_heartbeat(traitement_id)

    return True


def _evaluer_connaissements_importes(import_manifest_id, *, traitement_id, deja_traites):
    from declarations.models import Connaissement
    from scoring.models import EvaluationBL
    from scoring.services.moteur import VERSION_MOTEUR, evaluer_bl

    connaissements = Connaissement.objects.filter(
        avis_prealable__import_manifest_id=import_manifest_id
    ).select_related("avis_prealable").order_by("pk")
    total = connaissements.count()
    if deja_traites:
        connaissements = connaissements[deja_traites:]
    for position, connaissement in enumerate(connaissements.iterator(), start=1):
        position += deja_traites
        try:
            with transaction.atomic():
                evaluer_bl(connaissement)
                _mettre_a_jour_progression(
                    traitement_id,
                    phase=PHASE_EVALUATION,
                    bl_total=total,
                    bl_traites=position,
                )
        except Exception:
            logger.exception(
                "Échec de l'évaluation après import du BL %s", connaissement.pk
            )
            with transaction.atomic():
                EvaluationBL.objects.create(
                    bl=connaissement,
                    niveau=EvaluationBL.Niveau.NON_CALCULABLE,
                    version_moteur=VERSION_MOTEUR,
                )
                _journaliser_erreur(
                    connaissement.avis_prealable.import_manifest,
                    "evaluation",
                    "Le moteur n'a pas pu évaluer ce connaissement.",
                    position_apd=connaissement.avis_prealable.position,
                    numero_bl=connaissement.numero_bl,
                )
                _mettre_a_jour_progression(
                    traitement_id,
                    phase=PHASE_EVALUATION,
                    bl_total=total,
                    bl_traites=position,
                )


def avis_source(apd_element):
    """Retourne les BL, même lorsque l'enveloppe de lieu varie."""
    return apd_element.findall(".//principal-mani")


def _completer_entete(import_manifest, racine):
    message_set = racine.find("MessageSet")
    notification = racine.find("./MessageSet/Messages/Notification")
    import_manifest.id_interchange = racine.get("id", "")
    import_manifest.emetteur = racine.get("from", "")
    import_manifest.destinataire = racine.get("to", "")
    import_manifest.id_message = message_set.get("id", "") if message_set is not None else ""
    import_manifest.id_notification = notification.get("id", "") if notification is not None else ""
    import_manifest.type_notification = notification.get("type", "") if notification is not None else ""
    import_manifest.action_notification = notification.get("action", "") if notification is not None else ""
    import_manifest.date_transmission = _date(message_set.get("date")) if message_set is not None else None
    import_manifest.save()


def _importer_apd(import_manifest, element, position):
    try:
        reference = element.find("reference-mani")
        voyage = element.find("voyage-mani")
        navire_element = element.find("navire-mani")
        navire = _resoudre_navire(navire_element) if navire_element is not None else None
        avis, _ = AvisPrealable.objects.get_or_create(
            import_manifest=import_manifest,
            position=position,
            defaults={
                "reference_sic": reference.get("sic", "") if reference is not None else "",
                "date_validation": _date(reference.get("vaf")) if reference is not None else None,
                "eta": _date(voyage.get("eta")) if voyage is not None else None,
                "etd": _date(voyage.get("etd")) if voyage is not None else None,
                "date_depart": _date(voyage.get("datedep")) if voyage is not None else None,
                "date_arrivee": _date(voyage.get("datearr")) if voyage is not None else None,
                "reference_voyage": voyage.get("atp", "") if voyage is not None else "",
                "code_ligne": voyage.get("sic", "") if voyage is not None else "",
                "navire": navire,
            },
        )
        return avis
    except (ImportAntaserError, ValueError) as error:
        _journaliser_erreur(import_manifest, "apd", str(error), position_apd=position)
        return None


def _importer_connaissement(import_manifest, avis, element, position_apd):
    numero_bl = element.get("num", "").strip()
    try:
        if not numero_bl:
            raise ImportAntaserError("Numéro de connaissement absent.")
        with transaction.atomic():
            lieux = element.find("lieux-mani")
            connaissement, cree = Connaissement.objects.get_or_create(
                avis_prealable=avis,
                numero_bl=numero_bl,
                defaults={
                    "reference_sic": element.get("sic", ""),
                    "type_document": element.get("type", ""),
                    "code_armateur": element.get("arm", ""),
                    "reference_otc": element.get("otc", ""),
                    "reference_otc_armateur": element.get("refotc", ""),
                    "est_transit": _oui_non(element.get("transit"), default=False),
                    "pia": _oui_non(element.get("pia"), default=None),
                    "port_origine": _attribut(lieux, "first"),
                    "port_dernier": _attribut(lieux, "last"),
                    "port_dechargement": _attribut(lieux, "pod"),
                    "port_destination": _attribut(lieux, "lastpod"),
                    "destination_finale": _attribut(lieux, "fin"),
                },
            )
            if not cree:
                return

            _importer_parties(import_manifest, connaissement, element, position_apd)
            position_ligne = 0
            for equipement in element.findall("equipement-mani"):
                conteneur = _importer_conteneur(import_manifest, connaissement, equipement, position_apd)
                for marchandise in equipement.findall("lmarchandise-mani"):
                    position_ligne += 1
                    _importer_marchandise(
                        import_manifest, connaissement, conteneur, marchandise, position_ligne, position_apd
                    )
                if conteneur:
                    _importer_dgx(import_manifest, conteneur, equipement, position_apd, numero_bl)

            # Certains BL sont sans equipement-mani : leurs marchandises restent valides.
            for marchandise in element.findall("lmarchandise-mani"):
                position_ligne += 1
                _importer_marchandise(
                    import_manifest, connaissement, None, marchandise, position_ligne, position_apd
                )
    except (ImportAntaserError, ValueError) as error:
        _journaliser_erreur(
            import_manifest, "connaissement", str(error), position_apd=position_apd, numero_bl=numero_bl
        )


def _importer_conteneur(import_manifest, connaissement, element, position_apd):
    numero = element.get("id", "").strip()
    try:
        if not numero:
            raise ImportAntaserError("Numéro de conteneur absent.")
        with transaction.atomic():
            return Conteneur.objects.create(
                connaissement=connaissement,
                numero=numero,
                code_iso=element.get("code", "").strip().upper(),
                tare_kg=_decimal(element.get("tare")),
                poids_brut_kg=_decimal(element.get("poids")),
                nombre=_entier(element.get("nb")),
                reference_sic=element.get("sic", ""),
                longueur_mm=_entier(element.get("long")),
                volume=_decimal(element.get("vol")),
            )
    except (ImportAntaserError, ValueError) as error:
        _journaliser_erreur(
            import_manifest, "conteneur", str(error), position_apd=position_apd,
            numero_bl=connaissement.numero_bl, extrait=numero,
        )
        return None


def _importer_marchandise(import_manifest, connaissement, conteneur, element, position, position_apd):
    try:
        with transaction.atomic():
            LigneMarchandise.objects.create(
                connaissement=connaissement,
                conteneur=conteneur,
                position=position,
                reference_sic=element.get("sic", ""),
                reference_equipement=element.get("eqd", ""),
                nombre_colis=_entier(element.get("nb")),
                code_colis=element.get("code", ""),
                poids_declare_kg=_decimal(element.get("poids")),
                poids_net_kg=_decimal(element.get("poidsnet")),
                volume=_decimal(element.get("volume")),
                marques=_texte_enfant(element, "marques"),
                description=_texte_enfant(element, "description"),
            )
    except (ImportAntaserError, ValueError) as error:
        _journaliser_erreur(
            import_manifest, "marchandise", str(error), position_apd=position_apd,
            numero_bl=connaissement.numero_bl, chemin_xml="lmarchandise-mani",
        )


def _importer_dgx(import_manifest, conteneur, element, position_apd, numero_bl):
    for dgx in element.findall("dgx-mani"):
        try:
            MarchandiseDangereuse.objects.create(
                conteneur=conteneur,
                classe=dgx.get("classe", ""),
                numero_onu=dgx.get("un", ""),
            )
        except ValueError as error:
            _journaliser_erreur(import_manifest, "dgx", str(error), position_apd=position_apd, numero_bl=numero_bl)


def _importer_parties(import_manifest, connaissement, bl_element, position_apd):
    mapping = (
        ("shipper-mani", PartieManifeste.Role.EXPEDITEUR),
        ("consignee-mani", PartieManifeste.Role.CONSIGNATAIRE),
        ("notifyOne-mani", PartieManifeste.Role.NOTIFY_1),
        ("notifyTwo-mani", PartieManifeste.Role.NOTIFY_2),
    )
    for tag, role in mapping:
        element = bl_element.find(tag)
        if element is None:
            continue
        try:
            nom = element.get("nameaddress1") or element.get("name1") or ""
            adresse = [
                valeur for cle, valeur in element.attrib.items()
                if cle.startswith("nameaddress") and cle != "nameaddress1" and valeur
            ] or [
                valeur for cle, valeur in element.attrib.items()
                if re.fullmatch(r"name[2-5]", cle) and valeur
            ]
            PartieManifeste.objects.create(
                connaissement=connaissement,
                role=role,
                identifiant_source=element.get("ids", ""),
                nom=nom.strip(),
                adresse=adresse,
            )
        except ValueError as error:
            _journaliser_erreur(
                import_manifest, "partie", str(error), position_apd=position_apd,
                numero_bl=connaissement.numero_bl, chemin_xml=tag,
            )


def _resoudre_navire(element):
    numero_imo = element.get("lloyd", "").strip()
    if not numero_imo:
        return None
    navire, _ = Navire.objects.get_or_create(
        numero_imo=numero_imo,
        defaults={
            "nom": element.get("nom", "Navire non renseigné"),
            "pavillon_actuel": element.get("pav", ""),
        },
    )
    return navire


def _journaliser_erreur(import_manifest, etape, message, **kwargs):
    extrait = kwargs.pop("extrait", "")
    niveau = kwargs.pop("niveau", ErreurImport.Niveau.ERREUR)
    champs = {
        "import_manifest": import_manifest,
        "etape": etape,
        "message": message,
        "chemin_xml": kwargs.pop("chemin_xml", ""),
        "position_apd": kwargs.pop("position_apd", None),
        "numero_bl": kwargs.pop("numero_bl", ""),
    }
    if kwargs:
        raise TypeError(f"Champs d'erreur d'import inconnus : {', '.join(kwargs)}")
    ErreurImport.objects.get_or_create(
        **champs,
        defaults={"niveau": niveau, "extrait": extrait},
    )


def _finaliser(import_manifest, statut):
    import_manifest.statut = statut
    import_manifest.termine_le = timezone.now()
    import_manifest.save(update_fields=["statut", "termine_le"])


def _decoder(contenu):
    declaration = contenu[:200].decode("ascii", errors="ignore")
    match = re.search(r"encoding=[\"']([^\"']+)", declaration, flags=re.IGNORECASE)
    return contenu.decode(match.group(1) if match else "utf-8", errors="replace")


def _date(value):
    if not value:
        return None
    for format_date in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
        try:
            naive = datetime.strptime(value.strip(), format_date)
            return timezone.make_aware(naive, timezone.get_current_timezone())
        except ValueError:
            continue
    raise ImportAntaserError(f"Date ANTASER invalide : {value!r}.")


def _decimal(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(value)
    except (InvalidOperation, ValueError) as error:
        raise ImportAntaserError(f"Nombre décimal invalide : {value!r}.") from error


def _entier(value):
    if value in (None, ""):
        return None
    try:
        return int(value)
    except ValueError as error:
        raise ImportAntaserError(f"Entier invalide : {value!r}.") from error


def _oui_non(value, default):
    if value in (None, ""):
        return default
    if value == "Y":
        return True
    if value == "N":
        return False
    raise ImportAntaserError(f"Booléen ANTASER invalide : {value!r}.")


def _attribut(element, nom):
    return element.get(nom, "") if element is not None else ""


def _texte_enfant(element, nom):
    enfant = element.find(nom)
    return (enfant.text or "").strip() if enfant is not None else ""
