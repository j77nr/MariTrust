import re
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator
from django.db import models

from declarations.models import Declaration


class Critere(models.Model):
    """Critères de risque paramétrables par l'admin (nom, poids, activation)."""

    class Categorie(models.TextChoices):
        """Catégorie du critère : détermine quel aspect du voyage est évalué."""
        CARGAISON = "cargaison", "Cargaison"     # Risque lié à la marchandise
        NAVIRE = "navire", "Navire"             # Risque lié au navire (IMO, AIS, pavillon)
        OPERATEUR = "operateur", "Opérateur"    # Risque lié à l'opérateur économique

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # 'code' : ajouté par migration 0002_critere_code.py (fin-semaine-3)
    # SlugField unique → référence stable en Python (ex: "poids_conteneur")
    code = models.SlugField(unique=True, help_text="Identifiant stable du critère (ex: poids_conteneur).")
    nom = models.CharField(max_length=150)
    categorie = models.CharField(max_length=20, choices=Categorie.choices)
    poids = models.PositiveIntegerField(help_text="Points attribués lorsque ce critère se déclenche.")  # +pts si déclenché
    actif = models.BooleanField(default=True)  # Toggle admin sans toucher au code
    decisionnel = models.BooleanField(
        default=True,
        help_text="Si désactivé, le critère est évalué à titre informatif sans influencer le score.",
    )
    description = models.TextField(blank=True)  # Texte explicatif (facultatif)
    description_template = models.TextField(blank=True)
    source_reference = models.CharField(max_length=255, blank=True)
    motif_inactif = models.TextField(blank=True)

    class Meta:
        verbose_name = "Critère de scoring"
        verbose_name_plural = "Critères de scoring"
        ordering = ["categorie", "-poids"]

    def __str__(self):
        return f"{self.nom} (+{self.poids})"


class ScoreDetail(models.Model):
    """
    Décompose le score d'une déclaration critère par critère.

    Transparence du calcul : pourquoi le score est-ce qu'il est ?
    → L'agent peut voir quel critère a rapporté combien de points.
    → Unicité : un même critère ne peut apparaître qu'une fois par déclaration.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    declaration = models.ForeignKey(
        Declaration,
        on_delete=models.CASCADE,
        related_name="score_details",
        null=True,
        blank=True,
        help_text="Lien historique avec une déclaration saisie manuellement.",
    )
    score = models.ForeignKey(
        "Score",
        on_delete=models.CASCADE,
        related_name="details",
        null=True,
        blank=True,
        help_text="Score auquel ce détail est rattaché.",
    )
    critere = models.ForeignKey(
        Critere, on_delete=models.PROTECT, related_name="occurrences"
    )
    points_attribues = models.PositiveIntegerField()
    details = models.TextField(
        blank=True,
        help_text="Explication métier du déclenchement du critère.",
    )

    class Meta:
        verbose_name = "Détail de score"
        verbose_name_plural = "Détails de score"
        unique_together = ("declaration", "critere")

    def __str__(self):
        return f"{self.declaration_id} — {self.critere.nom}: +{self.points_attribues}"


class ReferentielVersionne(models.Model):
    """Champs communs aux référentiels externes historisés.

    Une nouvelle source ne remplace jamais une version antérieure : elle crée
    des lignes avec une nouvelle ``source_version`` et sa période de validité.
    """

    valid_from = models.DateField("Valide à partir du")
    valid_to = models.DateField("Valide jusqu'au", null=True, blank=True)
    source_version = models.CharField(max_length=100)
    source_url = models.URLField(blank=True)

    class Meta:
        abstract = True

    def clean(self):
        super().clean()
        if self.valid_to and self.valid_to < self.valid_from:
            from django.core.exceptions import ValidationError

            raise ValidationError({"valid_to": "La fin de validité doit être postérieure au début."})


class ReferentielPoidsIso(ReferentielVersionne):
    """Poids brut maximal opérationnel par code ISO 668 de conteneur."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code_iso = models.CharField(max_length=4)
    type_conteneur = models.CharField(max_length=100)
    poids_max_kg = models.PositiveIntegerField()

    class Meta:
        db_table = "referentiel_poids_iso"
        verbose_name = "Référentiel de poids ISO"
        verbose_name_plural = "Référentiels de poids ISO"
        constraints = [
            models.UniqueConstraint(
                fields=["code_iso", "source_version"],
                name="ref_poids_iso_code_version_uniq",
            ),
            models.CheckConstraint(
                condition=models.Q(valid_to__isnull=True) | models.Q(valid_to__gte=models.F("valid_from")),
                name="ref_poids_iso_validite_ok",
            ),
        ]
        indexes = [models.Index(fields=["code_iso", "valid_from", "valid_to"])]

    def __str__(self):
        return f"{self.code_iso} — {self.poids_max_kg} kg ({self.source_version})"


class ReferentielMotsClefsVagues(ReferentielVersionne):
    """Expressions génériques interdites dans les descriptions de cargaison."""

    class Langue(models.TextChoices):
        FRANCAIS = "fr", "Français"
        ANGLAIS = "en", "Anglais"
        MULTILINGUE = "multi", "Multilingue"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mot_clef = models.CharField(max_length=100)
    langue = models.CharField(max_length=5, choices=Langue.choices, default=Langue.MULTILINGUE)

    class Meta:
        db_table = "referentiel_mots_clefs_vagues"
        verbose_name = "Référentiel de mots clefs vagues"
        verbose_name_plural = "Référentiels de mots clefs vagues"
        constraints = [
            models.UniqueConstraint(
                fields=["mot_clef", "langue", "source_version"],
                name="ref_mots_vagues_version_uniq",
            ),
            models.CheckConstraint(
                condition=models.Q(valid_to__isnull=True) | models.Q(valid_to__gte=models.F("valid_from")),
                name="ref_mots_vagues_validite_ok",
            ),
        ]
        indexes = [models.Index(fields=["mot_clef", "valid_from", "valid_to"])]

    def __str__(self):
        return self.mot_clef


class ReferentielReglesDescription(ReferentielVersionne):
    """Paramètres versionnés de calibration de DESCRIPTION_INSUFFISANTE."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    seuil_longueur = models.PositiveSmallIntegerField(
        help_text="Une description restante de cette longueur ou moins est insuffisante."
    )
    formules_standard = models.JSONField(
        default=list,
        help_text="Expressions régulières retirées avant l'analyse de la description.",
    )
    mots_precis_courts = models.JSONField(
        default=list,
        help_text="Marchandises précises courtes qui ne déclenchent pas le seuil de longueur.",
    )

    class Meta:
        db_table = "referentiel_regles_description"
        verbose_name = "Référentiel des règles de description"
        verbose_name_plural = "Référentiels des règles de description"
        constraints = [
            models.UniqueConstraint(
                fields=["source_version"],
                name="ref_regles_description_version_uniq",
            ),
            models.CheckConstraint(
                condition=models.Q(valid_to__isnull=True) | models.Q(valid_to__gte=models.F("valid_from")),
                name="ref_regles_description_validite_ok",
            ),
        ]
        indexes = [models.Index(fields=["valid_from", "valid_to"])]

    def clean(self):
        super().clean()
        if not isinstance(self.formules_standard, list) or not all(
            isinstance(expression, str) for expression in self.formules_standard
        ):
            from django.core.exceptions import ValidationError

            raise ValidationError({"formules_standard": "Une liste d'expressions régulières est requise."})
        if not isinstance(self.mots_precis_courts, list) or not all(
            isinstance(mot, str) for mot in self.mots_precis_courts
        ):
            from django.core.exceptions import ValidationError

            raise ValidationError({"mots_precis_courts": "Une liste de libellés est requise."})
        try:
            for expression in self.formules_standard:
                re.compile(expression, flags=re.IGNORECASE)
        except re.error as error:
            from django.core.exceptions import ValidationError

            raise ValidationError({"formules_standard": f"Expression régulière invalide : {error}"}) from error

    def __str__(self):
        return f"Description ≤ {self.seuil_longueur} caractères ({self.source_version})"


class ReferentielPavillonsMou(ReferentielVersionne):
    """Listes blanche, grise et noire du Paris MoU, datées et historisées."""

    class StatutWgb(models.TextChoices):
        BLANCHE = "WHITE", "Liste blanche"
        GRISE = "GREY", "Liste grise"
        NOIRE = "BLACK", "Liste noire"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code_pavillon = models.CharField(max_length=2)
    pays = models.CharField(max_length=100)
    statut_wgb = models.CharField(max_length=5, choices=StatutWgb.choices)

    class Meta:
        db_table = "referentiel_pavillons_mou"
        verbose_name = "Référentiel des pavillons Paris MoU"
        verbose_name_plural = "Référentiels des pavillons Paris MoU"
        constraints = [
            models.UniqueConstraint(
                fields=["code_pavillon", "source_version"],
                name="ref_pavillons_mou_version_uniq",
            ),
            models.CheckConstraint(
                condition=models.Q(valid_to__isnull=True) | models.Q(valid_to__gte=models.F("valid_from")),
                name="ref_pavillons_mou_validite_ok",
            ),
        ]
        indexes = [models.Index(fields=["code_pavillon", "valid_from", "valid_to"])]

    def __str__(self):
        return f"{self.code_pavillon} — {self.get_statut_wgb_display()}"


class ReferentielDelaisDouaniers(ReferentielVersionne):
    """Délais de dépôt applicables selon le type de transport et la juridiction."""

    class PointReference(models.TextChoices):
        ETA = "ETA", "Heure d'arrivée estimée"
        CHARGEMENT = "CHARGEMENT", "Heure de chargement"
        DEPART_DERNIER_PORT = "DEPART_DERNIER_PORT", "Départ du dernier port étranger"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code_transport = models.CharField(max_length=40)
    libelle_transport = models.CharField(max_length=150)
    delai_heures = models.PositiveSmallIntegerField()
    point_reference = models.CharField(max_length=30, choices=PointReference.choices)
    juridiction = models.CharField(max_length=10, default="EU")

    class Meta:
        db_table = "referentiel_delais_douaniers"
        verbose_name = "Référentiel des délais douaniers"
        verbose_name_plural = "Référentiels des délais douaniers"
        constraints = [
            models.UniqueConstraint(
                fields=["code_transport", "juridiction", "source_version"],
                name="ref_delais_douaniers_version_uniq",
            ),
            models.CheckConstraint(
                condition=models.Q(valid_to__isnull=True) | models.Q(valid_to__gte=models.F("valid_from")),
                name="ref_delais_douaniers_validite_ok",
            ),
        ]
        indexes = [models.Index(fields=["code_transport", "juridiction", "valid_from", "valid_to"])]

    def __str__(self):
        return f"{self.code_transport} — {self.delai_heures} h"


class Score(models.Model):
    """Résultat du moteur MariTrust pour un connaissement importé."""

    class Couleur(models.TextChoices):
        VERT = "vert", "Vert"
        JAUNE = "jaune", "Jaune"
        ORANGE = "orange", "Orange"
        ROUGE = "rouge", "Rouge"

    class VoieDouaniere(models.TextChoices):
        VERTE = "verte", "Voie Verte"
        JAUNE = "jaune", "Voie Jaune"
        ORANGE = "orange", "Voie Orange"
        ROUGE = "rouge", "Voie Rouge"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    declaration = models.OneToOneField(
        Declaration,
        on_delete=models.CASCADE,
        related_name="score_historique",
        null=True,
        blank=True,
        help_text="Lien historique avec une déclaration saisie manuellement.",
    )
    connaissement = models.OneToOneField(
        "declarations.Connaissement",
        on_delete=models.CASCADE,
        related_name="score",
        null=True,
        blank=True,
    )
    score_total = models.PositiveSmallIntegerField(
        default=0, validators=[MaxValueValidator(100)]
    )
    couleur = models.CharField(max_length=10, choices=Couleur.choices, default=Couleur.VERT)
    voie_douaniere = models.CharField(
        max_length=10, choices=VoieDouaniere.choices, default=VoieDouaniere.VERTE
    )
    actions_recommandees = models.JSONField(default=list, blank=True)
    calcule_le = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "scoring_score"
        verbose_name = "Score MariTrust"
        verbose_name_plural = "Scores MariTrust"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(score_total__gte=0) & models.Q(score_total__lte=100),
                name="scoring_score_total_0_100",
            )
        ]

    def __str__(self):
        cible = self.connaissement_id or self.declaration_id
        return f"{cible} — {self.score_total}/100"


class EvaluationBL(models.Model):
    """Évaluation historique du moteur pour un connaissement importé."""

    class Niveau(models.TextChoices):
        FAIBLE = "faible", "Faible"
        MOYEN = "moyen", "Moyen (historique)"
        MODERE = "modere", "Modéré"
        ELEVE = "eleve", "Élevé"
        CRITIQUE = "critique", "Critique"
        NON_CALCULABLE = "non_calculable", "Non calculable"

    class Couleur(models.TextChoices):
        VERT = "vert", "Vert"
        JAUNE = "jaune", "Jaune"
        ORANGE = "orange", "Orange"
        ROUGE = "rouge", "Rouge"

    class Voie(models.TextChoices):
        VERTE = "verte", "Voie Verte"
        JAUNE = "jaune", "Voie Jaune"
        ORANGE = "orange", "Voie Orange"
        ROUGE = "rouge", "Voie Rouge"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bl = models.ForeignKey(
        "declarations.Connaissement",
        on_delete=models.CASCADE,
        related_name="evaluations",
    )
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    niveau = models.CharField(max_length=20, choices=Niveau.choices)
    couleur = models.CharField(max_length=10, choices=Couleur.choices, null=True, blank=True)
    voie = models.CharField(max_length=10, choices=Voie.choices, null=True, blank=True)
    actions_recommandees = models.JSONField(default=list, blank=True)
    synergies = models.JSONField(default=list, blank=True)
    nb_evalues = models.PositiveIntegerField(default=0)
    nb_total = models.PositiveIntegerField(default=0)
    plafonne = models.BooleanField(default=False)
    calculee_le = models.DateTimeField(auto_now_add=True)
    version_moteur = models.CharField(max_length=40, default="1.0")

    class Meta:
        verbose_name = "Évaluation de connaissement"
        verbose_name_plural = "Évaluations de connaissements"
        ordering = ["-calculee_le"]
        indexes = [models.Index(fields=["bl", "-calculee_le"])]

    def __str__(self):
        return f"{self.bl} — {self.niveau}"


class AlertePrioritaire(models.Model):
    """Alerte durable créée pour une nouvelle évaluation orange ou rouge.

    L'alerte est attachée à une version précise de l'évaluation, ce qui évite
    les doublons lors d'une simple consultation et conserve son contexte de
    scoring. La lecture est, elle, individuelle à chaque agent.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    evaluation = models.OneToOneField(
        EvaluationBL,
        on_delete=models.CASCADE,
        related_name="alerte_prioritaire",
    )
    couleur = models.CharField(max_length=10, choices=EvaluationBL.Couleur.choices)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Alerte prioritaire"
        verbose_name_plural = "Alertes prioritaires"
        ordering = ["-cree_le"]
        indexes = [models.Index(fields=["couleur", "-cree_le"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    couleur__in=[EvaluationBL.Couleur.ORANGE, EvaluationBL.Couleur.ROUGE]
                ),
                name="alerte_prioritaire_couleur_eligible",
            )
        ]

    def __str__(self):
        return f"{self.evaluation.bl} — {self.get_couleur_display()}"


class LectureAlertePrioritaire(models.Model):
    """Accusé de lecture individuel d'une alerte par un agent."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    alerte = models.ForeignKey(
        AlertePrioritaire,
        on_delete=models.CASCADE,
        related_name="lectures",
    )
    agent = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="lectures_alertes_prioritaires",
    )
    lue_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Lecture d'alerte prioritaire"
        verbose_name_plural = "Lectures d'alertes prioritaires"
        constraints = [
            models.UniqueConstraint(
                fields=["alerte", "agent"],
                name="lecture_alerte_prioritaire_agent_uniq",
            )
        ]
        ordering = ["-lue_le"]

    def __str__(self):
        return f"{self.agent} — {self.alerte}"


class ResultatCritere(models.Model):
    """Résultat d'un critère au sein d'une évaluation donnée."""

    class Etat(models.TextChoices):
        DECLENCHE = "declenche", "Déclenché"
        NON_DECLENCHE = "non_declenche", "Non déclenché"
        NON_EVALUABLE = "non_evaluable", "Non évaluable"
        NON_APPLICABLE = "non_applicable", "Non applicable"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    evaluation = models.ForeignKey(
        EvaluationBL, on_delete=models.CASCADE, related_name="resultats"
    )
    critere = models.ForeignKey(
        Critere, on_delete=models.PROTECT, related_name="resultats_moteur"
    )
    etat = models.CharField(max_length=20, choices=Etat.choices)
    points = models.PositiveIntegerField(default=0)
    decisionnel = models.BooleanField(default=True)
    observation = models.TextField(blank=True)
    motif = models.TextField(blank=True)
    details = models.JSONField(default=dict, blank=True)
    reference_nom = models.CharField(max_length=255, blank=True)
    reference_version = models.CharField(max_length=255, blank=True)

    class Meta:
        verbose_name = "Résultat de critère"
        verbose_name_plural = "Résultats de critères"
        constraints = [
            models.UniqueConstraint(
                fields=["evaluation", "critere"],
                name="resultat_critere_evaluation_uniq",
            )
        ]
        ordering = ["critere__code"]

    def __str__(self):
        return f"{self.critere.code} — {self.etat}"
