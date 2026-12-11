"""
Modèles pour l'application 'declarations'.

Architecture du domaine maritime :
  - Navire         : vaisseau identifié par son numéro IMO (immuable)
  - Operateur      : société/organisation économique derrière la cargaison
  - PortEscale     : port de escale, avec un niveau de risque paramétrable
  - Declaration    : ENTITÉ CENTRALE — une déclaration anticipée de cargaison
  - DeclarationPortEscale : table pivot (liaison + ordre de passage)
  - HistoriqueTraitement  : journal d'audit des actions d'un agent

Le score et le niveau_risque sont calculés par scoring/services.py
et stockés sur le modèle Declaration.
"""
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db import transaction
from django.utils import timezone


class Navire(models.Model):
    """
    Référentiel des navires. Conserve un historique propre à chaque navire
    (infractions, changement de pavillon, statut AIS), réutilisé comme
    critère de scoring pour Toutes ses futures déclarations.

    → Le numéro IMO est la clé primaire MÉTIER (immuable, unique).
    → Le nom peut évoluer (revente, rebranding) → d'où la conservation de l'historique.
    """
    class StatutAIS(models.TextChoices):
        """État du signal AIS : 'anomalie' vaut +25 points dans le scoring."""
        NORMAL = "normal", "Normal"           # AIS fonctionnant normalement
        ANOMALIE = "anomalie", "Anomalie détectée"   # Signal AIS absente ou anormale

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)  # UUID (immuable)
    nom = models.CharField(max_length=150)                                         # Nom commercial (peut changer)
    numero_imo = models.CharField(
        "Numéro IMO", max_length=10, unique=True,  # ← 7 chiffres + contrainte d'unicité
        help_text="Identifiant international unique du navire (7 chiffres).",
    )
    pavillon_actuel = models.CharField(max_length=100)            # Pays de pavonnage
    date_changement_pavillon = models.DateField(null=True, blank=True)  # ← historique du "flag hopping"
    nb_infractions_historique = models.PositiveIntegerField(default=0)   # ← +30 pts/infraction dans scoring
    statut_ais = models.CharField(max_length=20, choices=StatutAIS.choices, default=StatutAIS.NORMAL)  # ← +25 si anomalie

    class Meta:
        verbose_name = "Navire"
        verbose_name_plural = "Navires"
        ordering = ["nom"]

    def __str__(self):
        return f"{self.nom} (IMO {self.numero_imo})"


class Operateur(models.Model):
    """
    Référentiel des opérateurs économiques (exportateurs/importateurs).

    Chaque déclaration est liée à UN opérateur = la société du compte
    déclarant. C'est ce qui empêche un déclarant de falsifier l'opérateur.
    """
    class Statut(models.TextChoices):
        """Le statut 'inconnu' vaut +20 points dans le scoring."""
        CONNU = "connu", "Connu / enregistré"   # Opérateur connu → fiable
        INCONNU = "inconnu", "Inconnu / non enregistré"  # ← +20 pts de risque

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)  # UUID immutable
    nom = models.CharField(max_length=150)                        # Nom commercial de l'opérateur
    code_consignataire = models.CharField("Code consignataire", max_length=50, blank=True)
    code_guce = models.CharField("Code GUCE", max_length=50, blank=True)
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.INCONNU)  # ← +20 pts si "inconnu"
    date_premiere_transaction = models.DateField(null=True, blank=True)  # ← ancienneté du compte
    nb_infractions = models.PositiveIntegerField(default=0)  # ← historique de l'opérateur

    class Meta:
        verbose_name = "Opérateur"
        verbose_name_plural = "Opérateurs"
        ordering = ["nom"]

    def __str__(self):
        return self.nom


class PortEscale(models.Model):
    """
    Référentiel des ports d'escale, avec leur niveau de risque propre.
    Modifiable par l'administrateur sans intervention sur le code.
    → Chaque port à risque élevé ajoute des points au score de la déclaration.
    """
    class NiveauRisque(models.TextChoices):
        """Niveau de risque du port : utilisé pour le calcul du score du voyage."""
        FAIBLE = "faible", "Faible"   # +0 points
        MOYEN = "moyen", "Moyen"       # points moyens
        ELEVE = "eleve", "Élevé"       # +points — port de haut risque

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)  # UUID immutable
    nom = models.CharField(max_length=150)                   # Nom du port (ex: "Lomé")
    pays = models.CharField(max_length=100)                  # Pays du port (ex: "Togo")
    niveau_risque = models.CharField(max_length=20, choices=NiveauRisque.choices, default=NiveauRisque.FAIBLE)

    class Meta:
        verbose_name = "Port d'escale"
        verbose_name_plural = "Ports d'escale"
        ordering = ["pays", "nom"]
        unique_together = ("nom", "pays")

    def __str__(self):
        return f"{self.nom} ({self.pays})"


class Declaration(models.Model):
    """Entité centrale du système : une déclaration anticipée de cargaison,
    porteuse du résultat du scoring (score, niveau de risque, statut)."""

    class MoyenPaiement(models.TextChoices):
        """Mode de paiement : 'especes' vaut +60 points de risque dans le scoring."""
        VIREMENT = "virement", "Virement bancaire"     # Traceable → faible risque
        ESPECES = "especes", "Espèces"                 # ← +60 pts de risque élevé
        AUTRE = "autre", "Autre"                        # Risque modéré

    class NiveauRisque(models.TextChoices):
        """Seuil de score → niveau : <50 faible / 50-100 moyen / >100 élevé."""
        FAIBLE = "faible", "Faible"   # score < 50
        MOYEN = "moyen", "Moyen"       # score 50–100
        ELEVE = "eleve", "Élevé"       # score > 100

    class StatutTraitement(models.TextChoices):
        """Gestion du workflow d'un agent : chaque transition est tracée dans HistoriqueTraitement."""
        EN_ATTENTE = "en_attente", "En attente"       # ← valeur par défaut (nouvelle déclaration)
        EN_COURS = "en_cours", "En cours d'analyse"    # Agent a pris le dossier
        TRAITE = "traite", "Traité"                    # Dossier clos

    # ─── Clés étrangères (liaisons vers d'autres entités) ──────────────
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)  # UUID immutable

    # Le déclarant = l'utilisateur connecté (limité aux déclarants via limit_choices_to)
    declarant = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="declarations_soumises",
        limit_choices_to={"role": "declarant"},
    )
    # Le navire = lié par IMO (get_or_create dans views.py)
    navire = models.ForeignKey(Navire, on_delete=models.PROTECT, related_name="declarations")
    # L'opérateur = la société du compte déclarant (impossible à falsifier !)
    operateur = models.ForeignKey(Operateur, on_delete=models.PROTECT, related_name="declarations")
    # ─── Many-to-Many : ports d'escale (via table pivot DeclarationPortEscale) ──
    ports_escale = models.ManyToManyField(
        PortEscale, through="DeclarationPortEscale", related_name="declarations"
    )

    # ─── Champs saisis par le déclarant (Section 2 — Cargaison) ─────────────
    type_marchandise = models.CharField(max_length=150)  # Nature (ex: Cacao, Électronique)
    poids_declare_kg = models.DecimalField(max_digits=10, decimal_places=2)  # Poids en kg (cohérence avec conteneur)
    type_conteneur = models.CharField(max_length=50)  # Format (20', 40', réfrigéré...)
    valeur_declaree = models.DecimalField(max_digits=14, decimal_places=2)  # Valeur en EUR (scoring : prix/kg)
    # valeur_marche_reference : remplie par le système (optionnel) → comparaison avec valeur_declaree
    valeur_marche_reference = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    moyen_paiement = models.CharField(max_length=20, choices=MoyenPaiement.choices)  # especes = +60 risque

    # ─── Horodatage ─────────────────────────────────────────────────────
    date_declaration = models.DateTimeField(auto_now_add=True)  # ← automatique (horodatage de création)
    date_arrivee_prevue = models.DateTimeField()  # ← saisie libre par le déclarant

    # ─── Champs calculés par le moteur de scoring (scoring/services.py) ──
    # INVISIBLES au déclarant → remplis automatiquement par le signal post_save
    score = models.PositiveIntegerField(default=0)  # ← total des points (ex: 45)
    niveau_risque = models.CharField(  # ← dérivé du score : faible(<50)/moyen(50-100)/eleve(>100)
        max_length=20, choices=NiveauRisque.choices, default=NiveauRisque.FAIBLE
    )
    statut_traitement = models.CharField(  # ← workflow agent : en_attente → en_cours → traite
        max_length=20, choices=StatutTraitement.choices, default=StatutTraitement.EN_ATTENTE
    )

    class Meta:
        verbose_name = "Déclaration"
        verbose_name_plural = "Déclarations"
        ordering = ["-date_declaration"]
        indexes = [
            models.Index(fields=["niveau_risque", "statut_traitement"]),
            models.Index(fields=["-date_declaration"]),
        ]

    def __str__(self):
        return f"Déclaration {self.id} — {self.navire.nom} ({self.get_niveau_risque_display()})"


class DeclarationPortEscale(models.Model):
    """Table pivot (liaison) entre Declaration et PortEscale.

    Porte un attribut propre à la combinaison : l'ORDRE DE PASSAGE du port
    dans le trajet du navire. → Crucial pour le scoring "itinérance".
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    declaration = models.ForeignKey(Declaration, on_delete=models.CASCADE)  # ← vers la déclaration
    port_escale = models.ForeignKey(PortEscale, on_delete=models.PROTECT)   # ← vers le port
    # ordre_passage : 1 = escale la plus ancienne, 10 = dernière (max_num=10 dans le formset)
    ordre_passage = models.PositiveSmallIntegerField(
        help_text="Position du port dans le trajet (1 = escale la plus ancienne).",
    )

    class Meta:
        verbose_name = "Port d'escale de la déclaration"
        verbose_name_plural = "Ports d'escale des déclarations"
        ordering = ["declaration", "ordre_passage"]
        unique_together = ("declaration", "ordre_passage")

    def __str__(self):
        return f"{self.declaration_id} — escale {self.ordre_passage}: {self.port_escale.nom}"


class HistoriqueTraitement(models.Model):
    """
    Journal d'audit : trace chaque action effectuée par un agent sur
    une déclaration (prise en charge, analyse, commentaire...).

    → Limite les choix d'agent à ceux avec role='agent'
    → Chaque entrée a une date auto_now_add (horodatage précis)
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # ← Lien vers la déclaration modifiée (cascade : si la déclaration est supprimée, l'historique suit)
    declaration = models.ForeignKey(
        Declaration, on_delete=models.CASCADE, related_name="historique"
    )
    # ← Lien vers l'agent (PROTECT : on ne peut pas supprimer un utilisateur qui a des actions)
    # limit_choices_to={"role": "agent"} → le dropdown n'affichera que les agents
    agent = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="actions_effectuees",
        limit_choices_to={"role": "agent"},
    )
    action = models.CharField(max_length=100)  # Type d'action (ex: "prise_en_charge", "analyse")
    commentaire = models.TextField(blank=True)  # ← texte libre facultatif
    date = models.DateTimeField(auto_now_add=True)  # ← horodatage automatique de l'action

    class Meta:
        verbose_name = "Historique de traitement"
        verbose_name_plural = "Historiques de traitement"
        ordering = ["-date"]

    def __str__(self):
        return f"{self.date:%d/%m/%Y %H:%M} — {self.agent} — {self.action}"


class ImportManifest(models.Model):
    """Fichier ANTASER reçu, conservé avec son XML brut et sa provenance."""

    class Statut(models.TextChoices):
        RECU = "recu", "Reçu"
        EN_COURS = "en_cours", "En cours"
        TERMINE = "termine", "Terminé"
        PARTIEL = "partiel", "Import partiel"
        ECHEC = "echec", "Échec"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    nom_fichier = models.CharField(max_length=255)
    empreinte_sha256 = models.CharField(max_length=64, unique=True)
    contenu_xml = models.TextField()
    deposant = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="manifestes_deposes",
        help_text="Utilisateur ayant téléversé le fichier dans MariTrust.",
    )
    operateur = models.ForeignKey(
        "Operateur",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="manifestes_deposes",
        help_text="Société au nom de laquelle le manifeste a été téléversé.",
    )
    id_interchange = models.CharField(max_length=50, blank=True)
    emetteur = models.CharField(max_length=100, blank=True)
    destinataire = models.CharField(max_length=100, blank=True)
    id_message = models.CharField(max_length=50, blank=True)
    id_notification = models.CharField(max_length=50, blank=True)
    type_notification = models.CharField(max_length=20, blank=True)
    action_notification = models.CharField(max_length=20, blank=True)
    date_transmission = models.DateTimeField(null=True, blank=True)
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.RECU)
    recu_le = models.DateTimeField(auto_now_add=True)
    termine_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Import de manifeste"
        verbose_name_plural = "Imports de manifestes"
        ordering = ["-recu_le"]

    def __str__(self):
        return f"{self.nom_fichier} ({self.get_statut_display()})"


class NotificationManifesteAgent(models.Model):
    """Notification persistante d'un nouvel import pour un Agent."""

    id = models.BigAutoField(auto_created=True, primary_key=True, verbose_name="ID")
    manifeste = models.ForeignKey(
        ImportManifest,
        on_delete=models.CASCADE,
        related_name="notifications_agents",
    )
    agent = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications_manifestes",
    )
    cree_le = models.DateTimeField(auto_now_add=True)
    lue_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Notification de manifeste"
        verbose_name_plural = "Notifications de manifestes"
        ordering = ["-cree_le"]
        constraints = [
            models.UniqueConstraint(
                fields=("manifeste", "agent"),
                name="unique_notification_manifeste_agent",
            ),
        ]


class TraitementImportManifest(models.Model):
    """Tâche persistée qui découple le dépôt web du traitement d'un manifeste.

    Le fichier est reçu et audité dans ``ImportManifest`` avant que cette tâche
    soit exécutée. Elle peut donc être reprise par le worker après un redémarrage
    sans faire attendre le déclarant dans son navigateur.
    """

    class Statut(models.TextChoices):
        EN_ATTENTE = "en_attente", "En attente"
        EN_COURS = "en_cours", "En cours"
        TERMINE = "termine", "Terminé"
        ECHEC = "echec", "Échec technique"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    import_manifest = models.OneToOneField(
        ImportManifest,
        on_delete=models.CASCADE,
        related_name="traitement_asynchrone",
    )
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.EN_ATTENTE)
    phase = models.CharField(max_length=100, default="En attente de traitement")
    bl_total = models.PositiveIntegerField(default=0)
    bl_traites = models.PositiveIntegerField(default=0)
    erreur = models.TextField(blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    demarre_le = models.DateTimeField(null=True, blank=True)
    heartbeat_le = models.DateTimeField(null=True, blank=True)
    termine_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Traitement de manifeste"
        verbose_name_plural = "Traitements de manifestes"
        indexes = [models.Index(fields=["statut", "cree_le"])]

    def __str__(self):
        return f"{self.import_manifest.nom_fichier} — {self.get_statut_display()}"


class AvisPrealable(models.Model):
    """Bloc ``apd`` du message ANTASER, contenant un ou plusieurs BL."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    import_manifest = models.ForeignKey(
        ImportManifest, on_delete=models.CASCADE, related_name="avis_prealables"
    )
    position = models.PositiveIntegerField()
    reference_sic = models.CharField(max_length=50, blank=True)
    date_validation = models.DateTimeField(null=True, blank=True)
    eta = models.DateTimeField(null=True, blank=True)
    etd = models.DateTimeField(null=True, blank=True)
    date_depart = models.DateTimeField(null=True, blank=True)
    date_arrivee = models.DateTimeField(null=True, blank=True)
    reference_voyage = models.CharField(max_length=100, blank=True)
    code_ligne = models.CharField(max_length=50, blank=True)
    navire = models.ForeignKey(
        Navire, on_delete=models.PROTECT, related_name="avis_prealables_importes", null=True, blank=True
    )

    class Meta:
        verbose_name = "Avis préalable"
        verbose_name_plural = "Avis préalables"
        constraints = [
            models.UniqueConstraint(
                fields=["import_manifest", "position"],
                name="avis_prealable_import_position_uniq",
            )
        ]

    def __str__(self):
        return self.reference_sic or f"APD {self.position}"


class Connaissement(models.Model):
    """Connaissement (BL) : unité de décision et de scoring du manifeste."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    avis_prealable = models.ForeignKey(
        AvisPrealable, on_delete=models.CASCADE, related_name="connaissements"
    )
    numero_bl = models.CharField(max_length=100)
    reference_sic = models.CharField(max_length=50, blank=True)
    type_document = models.CharField(max_length=20, blank=True)
    code_armateur = models.CharField(max_length=50, blank=True)
    reference_otc = models.CharField(max_length=50, blank=True)
    reference_otc_armateur = models.CharField(max_length=100, blank=True)
    est_transit = models.BooleanField(default=False)
    pia = models.BooleanField(null=True, blank=True)
    port_origine = models.CharField(max_length=20, blank=True)
    port_dernier = models.CharField(max_length=20, blank=True)
    port_dechargement = models.CharField(max_length=20, blank=True)
    port_destination = models.CharField(max_length=20, blank=True)
    destination_finale = models.CharField(max_length=20, blank=True)

    class Meta:
        verbose_name = "Connaissement"
        verbose_name_plural = "Connaissements"
        constraints = [
            models.UniqueConstraint(
                fields=["avis_prealable", "numero_bl"],
                name="connaissement_apd_numero_uniq",
            )
        ]

    def __str__(self):
        return self.numero_bl


class RevueConnaissement(models.Model):
    """Suivi interne d'un BL, indépendant de son évaluation de risque.

    Le moteur peut réévaluer le BL à tout moment ; son score n'est jamais
    modifié par ce workflow humain. Les actions sont conservées dans
    ``EvenementRevueConnaissement`` afin que le statut courant soit traçable.
    """

    class Statut(models.TextChoices):
        NOUVEAU = "nouveau", "À traiter"
        EN_EXAMEN = "en_examen", "En examen"
        ANALYSE = "cloture", "Analysé"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connaissement = models.OneToOneField(
        Connaissement,
        on_delete=models.CASCADE,
        related_name="revue_interne",
    )
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.NOUVEAU)
    responsable = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="revues_responsable",
    )
    cree_le = models.DateTimeField(auto_now_add=True)
    mis_a_jour_le = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Revue interne de connaissement"
        verbose_name_plural = "Revues internes de connaissements"
        indexes = [models.Index(fields=["statut", "-mis_a_jour_le"])]

    def __str__(self):
        return f"{self.connaissement} — {self.get_statut_display()}"

    @classmethod
    def appliquer_action(cls, *, connaissement, auteur, statut, commentaire=""):
        """Applique une transition autorisée et ajoute un événement immuable.

        La validation d'analyse exige que le BL ait d'abord été pris en charge.
        Une analyse finalisée reste réouvrable, afin de ne pas perdre
        l'historique lorsqu'un élément nouveau apparaît.
        """

        commentaire = (commentaire or "").strip()
        transitions = {
            cls.Statut.NOUVEAU: {cls.Statut.EN_EXAMEN},
            cls.Statut.EN_EXAMEN: {cls.Statut.EN_EXAMEN, cls.Statut.ANALYSE},
            cls.Statut.ANALYSE: {cls.Statut.EN_EXAMEN},
        }

        with transaction.atomic():
            revue, _ = cls.objects.select_for_update().get_or_create(
                connaissement=connaissement
            )
            statut_avant = revue.statut
            if statut not in transitions[statut_avant]:
                raise ValidationError("Cette transition de revue n'est pas autorisée.")
            if statut == cls.Statut.ANALYSE and not commentaire:
                raise ValidationError(
                    "Renseignez la conclusion de l'analyse avant de valider le dossier."
                )
            if (
                statut_avant == cls.Statut.ANALYSE
                and statut == cls.Statut.EN_EXAMEN
                and not commentaire
            ):
                raise ValidationError(
                    "Expliquez la réouverture de l'examen dans le commentaire."
                )
            if statut == statut_avant and not commentaire:
                raise ValidationError("Ajoutez un commentaire ou modifiez le statut de revue.")

            revue.statut = statut
            # L'agent qui prend ou reprend le BL en devient le responsable.
            if statut == cls.Statut.EN_EXAMEN and statut_avant != cls.Statut.EN_EXAMEN:
                revue.responsable = auteur
            revue.save()
            EvenementRevueConnaissement.objects.create(
                revue=revue,
                auteur=auteur,
                statut_avant=statut_avant,
                statut_apres=statut,
                commentaire=commentaire,
            )
        return revue


class EvenementRevueConnaissement(models.Model):
    """Événement append-only lié au suivi interne d'un BL."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    revue = models.ForeignKey(
        RevueConnaissement,
        on_delete=models.CASCADE,
        related_name="evenements",
    )
    auteur = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="evenements_revue_bl",
    )
    statut_avant = models.CharField(max_length=20, choices=RevueConnaissement.Statut.choices)
    statut_apres = models.CharField(max_length=20, choices=RevueConnaissement.Statut.choices)
    commentaire = models.TextField(blank=True, max_length=1000)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Événement de revue de connaissement"
        verbose_name_plural = "Événements de revue de connaissement"
        ordering = ["-cree_le"]
        indexes = [models.Index(fields=["revue", "-cree_le"])]

    def __str__(self):
        return f"{self.revue.connaissement} — {self.get_statut_apres_display()}"


class Conteneur(models.Model):
    """Équipement ``equipement-mani`` d'un connaissement."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connaissement = models.ForeignKey(
        Connaissement, on_delete=models.CASCADE, related_name="conteneurs"
    )
    numero = models.CharField(max_length=20)
    code_iso = models.CharField(max_length=10, blank=True)
    tare_kg = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    poids_brut_kg = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    nombre = models.PositiveIntegerField(null=True, blank=True)
    reference_sic = models.CharField(max_length=50, blank=True)
    longueur_mm = models.PositiveIntegerField(null=True, blank=True)
    volume = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)

    class Meta:
        verbose_name = "Conteneur"
        verbose_name_plural = "Conteneurs"
        constraints = [
            models.UniqueConstraint(
                fields=["connaissement", "numero"],
                name="conteneur_bl_numero_uniq",
            )
        ]

    def __str__(self):
        return self.numero


class LigneMarchandise(models.Model):
    """Ligne ``lmarchandise-mani``, avec ou sans conteneur parent."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connaissement = models.ForeignKey(
        Connaissement, on_delete=models.CASCADE, related_name="lignes_marchandise"
    )
    conteneur = models.ForeignKey(
        Conteneur, on_delete=models.CASCADE, related_name="lignes_marchandise", null=True, blank=True
    )
    position = models.PositiveIntegerField()
    reference_sic = models.CharField(max_length=50, blank=True)
    reference_equipement = models.CharField(max_length=20, blank=True)
    nombre_colis = models.PositiveIntegerField(null=True, blank=True)
    code_colis = models.CharField(max_length=20, blank=True)
    poids_declare_kg = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    poids_net_kg = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    volume = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    marques = models.TextField(blank=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name = "Ligne de marchandise"
        verbose_name_plural = "Lignes de marchandise"
        constraints = [
            models.UniqueConstraint(
                fields=["connaissement", "position"],
                name="ligne_marchandise_bl_position_uniq",
            )
        ]

    def __str__(self):
        return self.reference_sic or f"Marchandise {self.position}"


class PartieManifeste(models.Model):
    """Expéditeur, consignataire et notify parties normalisés par BL."""

    class Role(models.TextChoices):
        EXPEDITEUR = "expediteur", "Expéditeur"
        CONSIGNATAIRE = "consignataire", "Consignataire"
        NOTIFY_1 = "notify_1", "Notify party 1"
        NOTIFY_2 = "notify_2", "Notify party 2"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connaissement = models.ForeignKey(
        Connaissement, on_delete=models.CASCADE, related_name="parties"
    )
    role = models.CharField(max_length=20, choices=Role.choices)
    identifiant_source = models.CharField(max_length=50, blank=True)
    nom = models.CharField(max_length=255, blank=True)
    adresse = models.JSONField(default=list, blank=True)

    class Meta:
        verbose_name = "Partie du manifeste"
        verbose_name_plural = "Parties du manifeste"
        constraints = [
            models.UniqueConstraint(
                fields=["connaissement", "role"],
                name="partie_manifeste_bl_role_uniq",
            )
        ]

    def __str__(self):
        return f"{self.get_role_display()} — {self.nom}"


class MarchandiseDangereuse(models.Model):
    """Déclaration DGX liée au conteneur ou à la marchandise concernée."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ligne_marchandise = models.ForeignKey(
        LigneMarchandise,
        on_delete=models.CASCADE,
        related_name="marchandises_dangereuses",
        null=True,
        blank=True,
    )
    conteneur = models.ForeignKey(
        Conteneur,
        on_delete=models.CASCADE,
        related_name="marchandises_dangereuses",
        null=True,
        blank=True,
    )
    classe = models.CharField(max_length=20, blank=True)
    numero_onu = models.CharField(max_length=20, blank=True)

    class Meta:
        verbose_name = "Marchandise dangereuse"
        verbose_name_plural = "Marchandises dangereuses"

    def __str__(self):
        return f"ONU {self.numero_onu or 'non renseigné'}"


class ErreurImport(models.Model):
    """Erreur locale journalisée sans interrompre l'import du manifeste."""

    class Niveau(models.TextChoices):
        AVERTISSEMENT = "avertissement", "Avertissement"
        ERREUR = "erreur", "Erreur"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    import_manifest = models.ForeignKey(
        ImportManifest, on_delete=models.CASCADE, related_name="erreurs"
    )
    niveau = models.CharField(max_length=20, choices=Niveau.choices, default=Niveau.ERREUR)
    etape = models.CharField(max_length=50)
    chemin_xml = models.CharField(max_length=255, blank=True)
    position_apd = models.PositiveIntegerField(null=True, blank=True)
    numero_bl = models.CharField(max_length=100, blank=True)
    message = models.TextField()
    extrait = models.TextField(blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Erreur d'import"
        verbose_name_plural = "Erreurs d'import"
        ordering = ["cree_le"]

    def __str__(self):
        return f"{self.etape} — {self.message[:80]}"


class ObservationEquasis(models.Model):
    """Constat manuel d'un agent après consultation d'Equasis, sans effet sur le score."""

    class CorrespondanceIMO(models.TextChoices):
        CONFIRMEE = "confirmee", "Correspondance confirmée"
        NON_CONFIRMEE = "non_confirmee", "Correspondance non confirmée"
        AMBIGUE = "ambigue", "Correspondance ambiguë"
        NAVIRE_INTROUVABLE = "navire_introuvable", "Navire introuvable"

    class ConstatPSC(models.TextChoices):
        DETENTION = "detention", "Détention rapportée"
        INSPECTION_SANS_DETENTION = (
            "inspection_sans_detention",
            "Inspection rapportée sans détention",
        )
        AUCUN_EVENEMENT = "aucun_evenement", "Aucun événement pertinent trouvé"
        INFORMATION_INDISPONIBLE = "information_indisponible", "Information indisponible"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connaissement = models.ForeignKey(
        Connaissement,
        on_delete=models.PROTECT,
        related_name="observations_equasis",
    )
    agent = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="observations_equasis",
    )
    correspondance_imo = models.CharField(max_length=20, choices=CorrespondanceIMO.choices)
    constat_psc = models.CharField(max_length=30, choices=ConstatPSC.choices)
    date_evenement = models.DateField(null=True, blank=True)
    autorite_source = models.CharField(max_length=120, blank=True)
    date_consultation = models.DateField(default=timezone.localdate)
    commentaire = models.CharField(
        max_length=500,
        blank=True,
        help_text="Commentaire bref de l'agent, sans copier de fiche ni d'extrait Equasis.",
    )
    enregistre_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Observation Equasis"
        verbose_name_plural = "Observations Equasis"
        ordering = ["-enregistre_le"]
        indexes = [models.Index(fields=["connaissement", "-enregistre_le"])]

    def __str__(self):
        return f"{self.connaissement.numero_bl} — {self.get_constat_psc_display()}"
