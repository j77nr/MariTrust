# Synthèse jury — sécurité de l'authentification

MariTrust utilise l'authentification native de Django avec sessions serveur,
vérification CSRF, rôles applicatifs et hachage des mots de passe. Les comptes
administrateurs, agents et déclarants peuvent être authentifiés sans dépendance
à un fournisseur tiers.

Pour la démonstration, un mode MFA n'est pas implémenté : ce risque est
explicitement accepté dans le périmètre pédagogique/local. Pour une future
exposition réelle, un second facteur avec `django-otp` devra être appliqué aux
comptes à privilège avant mise en production.

Avant la soutenance, les garde-fous locaux ont été vérifiés : secret requis hors
DEBUG, blocage temporaire après 5 échecs, cookies durcis, session de 2 heures
et seed de démonstration explicitement autorisé. Une validation locale de
23 tests et une connexion HTTP de démonstration ont réussi.

Les comptes créés par un superadministrateur reçoivent un mot de passe
provisoire cryptographiquement aléatoire, affiché une seule fois. L'utilisateur
doit le remplacer par un mot de passe conforme aux validateurs Django avant
d'accéder à l'application. L'administrateur ne connaît jamais le mot de passe
définitif; il peut toutefois déclencher une réinitialisation, qui invalide les
sessions existantes et est tracée dans un journal d'audit sans mot de passe.
Les comptes de seed restent explicitement exemptés en mode DEBUG pour la
démonstration locale. Pour une future mise en production, un lien d'activation
à usage unique, envoyé par e-mail et à durée limitée, serait préférable.
