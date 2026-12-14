# MariTrust — socle technique (semaine 2)

## Lancer le projet
```bash
python -m venv venv
source venv/bin/activate        # Windows : venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo --allow-demo  # comptes, ports, critères de démo
python manage.py runserver      # http://127.0.0.1:8000
```

Pour le serveur local HTTP, configurez `DEBUG=True` et `FORCE_HTTPS=False`
dans `.env`. Définissez-y une valeur persistante pour `DJANGO_SECRET_KEY` :
générez-la une seule fois, conservez-la entre les redémarrages et ne la
commitez jamais. L'application refuse maintenant de démarrer sans cette clé,
même en mode DEBUG, afin d'éviter l'invalidation imprévisible des sessions.
En production, gardez `DEBUG=False` et terminez HTTPS avec un serveur ou proxy
TLS.

Les données et comptes créés par `seed_demo` sont uniquement destinés à la
démonstration locale. La commande refuse de s'exécuter si `DEBUG=False` ou
sans le drapeau explicite `--allow-demo`.

Après une rotation de clé, les sessions précédentes ne sont plus valides.
MariTrust utilise un nouveau nom de cookie de session pour ignorer les anciens
cookies navigateur; reconnectez-vous une fois après le redémarrage.

## Référentiels de scoring

Les données versionnées de la Phase 1 sont dans
`scoring/data/referentiels/initial/`. Après les migrations, chargez-les avec :

```bash
python manage.py import_referentiels
python manage.py import_referentiels --dry-run  # validation sans écriture
```

La commande est idempotente : une même version inchangée ne crée pas de
doublon. Une différence de contenu sous une `source_version` déjà utilisée est
refusée ; publiez une nouvelle `source_version` pour préserver l'historique.
Les périodes de validité et les sources restent consultables dans
l'administration, où une version existante ne peut pas être modifiée ou
supprimée.

## Import asynchrone des manifestes

Le dépôt web enregistre d'abord le fichier XML et son empreinte, puis place le
parsing et le scoring dans une tâche persistée. Le déclarant est donc redirigé
immédiatement vers « Mes manifestes » et peut suivre les phases du traitement
sans laisser son navigateur bloqué.

Avec `DEBUG=True` ou en lançant `manage.py runserver`, un worker local unique
traite automatiquement la file, même si `DEBUG=False`. Pour une utilisation en
production ou avec plusieurs processus web, gardez le worker local désactivé et
exécutez le worker dans un processus dédié (en plus du serveur web) :

```bash
python manage.py traiter_imports
```

Pour traiter une seule tâche en attente, par exemple en maintenance :

```bash
python manage.py traiter_imports --once
```

Définissez `IMPORT_WORKER_LOCAL=0` pour désactiver explicitement le worker local
ou `IMPORT_WORKER_LOCAL=1` pour l'activer hors de `runserver`. Ne combinez pas le
worker local avec un worker dédié.

Le worker actualise son heartbeat pendant le parsing et après chaque BL. Si un
traitement reste sans heartbeat pendant cinq minutes, il est remis en file par
le worker au cycle suivant. La reprise rejoue le parsing de manière idempotente
et reprend le scoring au dernier BL validé. Un BL dont le scoring échoue est
conservé comme « non calculable », journalisé comme anomalie et n'empêche pas
les autres BL d'être évalués ; le manifeste est alors affiché en import partiel.

## Évaluation des connaissements

Après l'import ANTASER, chaque BL est évalué par la tâche d'import.
L'historique est conservé dans `EvaluationBL` et `ResultatCritere`. Pour évaluer
les BL sans évaluation, puis recalculer tous les BL (par exemple après un
changement de poids), utilisez :

```bash
python manage.py evaluer_bl
python manage.py evaluer_bl --tous
```

Les critères évalués et les orientations sont versionnés dans l'historique.
Le signal de délai de transmission avant ETA est actuellement informatif et
exclu du score, la date de transmission ANTASER n'étant pas confirmée comme
date de dépôt par le GUCE. Les évaluations historiques ne sont pas modifiées ;
les nouvelles évaluations utilisent le moteur 1.1.
Après migration, `python manage.py evaluer_bl --tous` recalcule les BL avec
cette version tout en conservant les évaluations précédentes.
Les agents et administrateurs peuvent consigner manuellement des observations
PSC après consultation d'Equasis, depuis le détail d'un BL. Le formulaire
conserve la correspondance IMO, le constat, l'autorité source, les dates,
l'auteur et l'horodatage. Ces informations sont historiques et informatives :
elles n'entrent pas dans le calcul du score ou de l'orientation. Aucune
récupération automatisée ni copie de fiche Equasis n'est réalisée.

Comptes de démo (mot de passe : `demo1234`) : `declarant1`, `agent1`, `admin1`.
Interface d'administration Django : `/django-admin/` (compte `admin1`).

## Création et réinitialisation des comptes

Lorsqu'un superadministrateur crée un compte dans `/django-admin/`, aucun champ
de mot de passe n'est présenté. MariTrust génère un mot de passe provisoire
cryptographiquement aléatoire et l'affiche une seule fois dans une réponse
administrateur non mise en cache. Il faut le transmettre à l'utilisateur par
un canal sûr; il n'est pas conservé en clair. À sa première connexion,
l'utilisateur doit choisir un mot de passe différent qui respecte les
validateurs Django avant d'accéder au reste de l'application.

Le superadministrateur peut réinitialiser un compte depuis sa fiche. Un nouveau
mot de passe provisoire est alors affiché une seule fois, le changement est
tracé et les sessions précédentes du compte deviennent invalides. Les
créations, réinitialisations et changements sont enregistrés dans le journal
en lecture seule « Événements d’authentification » de l'administration; aucun
mot de passe n'y figure. L'administrateur ne connaît donc jamais le mot de
passe définitif choisi par l'utilisateur, mais conserve la capacité de
réinitialiser le compte.

Le seed de démonstration reste réservé à `DEBUG=True` avec `--allow-demo` et
exempte explicitement ses comptes du changement forcé pour préserver le
parcours local. Les identifiants de démonstration ne doivent jamais être
réutilisés en production. Pour un déploiement réel, une piste d'amélioration
est un lien d'activation à usage unique envoyé par e-mail, avec une durée de
validité limitée.

## Protection contre les tentatives de connexion

Après 5 échecs, django-axes bloque temporairement la combinaison du compte et
de l'adresse IP pendant 15 minutes. Un autre compte utilisé depuis la même
machine reste donc accessible. Pour débloquer immédiatement tous les comptes
lors d'une démo locale :

```bash
python manage.py axes_reset
```

Pour débloquer uniquement un nom d'utilisateur ou une adresse IP :

```bash
python manage.py axes_reset_username <nom_utilisateur>
python manage.py axes_reset_ip <adresse_ip>
```

Après un changement de configuration d'Axes, redémarrez le serveur pour le
prendre en compte. Un blocage déjà enregistré pour le compte concerné reste
actif jusqu'à la fin du délai; en local, `axes_reset_ip 127.0.0.1` permet de
réinitialiser les tentatives de cette adresse.

## Scénario de démonstration Agent

Après `migrate`, chargez les données de démonstration et les référentiels, puis
préparez un manifeste fictif de quatre BL évalués :

```bash
python manage.py seed_demo --allow-demo
python manage.py import_referentiels
python manage.py preparer_scenario_demo
```

Cette commande utilise le pipeline ANTASER normal et est idempotente : relancez-la
sans créer de doublon. Elle n'efface ni ne modifie les autres manifestes. Le BL
`DEMO-BL-001` est vert, `DEMO-BL-002` jaune, `DEMO-BL-003` orange et
`DEMO-BL-004` rouge. Connectez-vous avec `agent1`, ouvrez
`/agent/manifestes/`, recherchez `DEMO-BL-004`, consignez un commentaire pour
le passer « En examen », puis une conclusion pour le passer « Analysé ». Cela
montre le scoring, la priorisation, le détail explicable et la traçabilité du
parcours Agent.

## Base de données
L'environnement actuel est configuré pour utiliser PostgreSQL. Renseignez
`DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST` et `DB_PORT` dans l'environnement
du processus (ou dans `.env`) pour sélectionner cette base.

Si `DB_NAME` n'est pas défini, MariTrust utilise SQLite dans `db.sqlite3`, ce qui
reste pratique pour un développement local simple. Pour une instance de
démonstration hébergée ou un déploiement avec plusieurs processus, utilisez
PostgreSQL.

## Temps réel
Sans Redis, Channels utilise une couche en mémoire (suffisant pour développer).
Avec Redis : définir `REDIS_URL=redis://localhost:6379`.

## Structure
- `accounts` : utilisateurs, rôles, société de rattachement
- `declarations` : navires, opérateurs, ports, déclarations, historique
- `scoring` : critères et détail du score
- `dashboard` : espaces déclarant / agent / admin
- `templates/` : base Bootstrap, connexion, pages d'espace
