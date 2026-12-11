# Kotiz — cotisations

## Installer

```powershell
pip install -r requirements.txt
python manage.py migrate
```

## Lancer sur son ordinateur

```powershell
$env:DJANGO_DEBUG = "1"
python manage.py runserver
```

`DJANGO_DEBUG` vaut `0` par défaut. Sans lui, `runserver` ne sert pas les fichiers statiques : l'application s'affiche normalement (son style est intégré aux pages) mais `/admin/` n'a plus de mise en forme.

## Mettre en ligne

Garder `DJANGO_DEBUG` à `0` et définir :

| Variable | Rôle |
|---|---|
| `DJANGO_ALLOWED_HOSTS` | noms de domaine autorisés, séparés par des virgules |
| `DJANGO_SECRET_KEY` | clé secrète ; sans elle, une clé est créée dans `.secret_key` |
| `DJANGO_DB_PATH` | autre emplacement pour la base SQLite |

Les justificatifs de dépense sont enregistrés dans `media/`. Ne pas exposer ce dossier : l'application les sert elle-même, aux gestionnaires uniquement.

## À sauvegarder

`db.sqlite3` et `media/`.

## Accès

- **Code PIN gestionnaire** : saisir et modifier. À changer dans Réglages.
- **Code membre** (facultatif) : consulter. Sans lui, toute personne qui a le lien peut lire la cotisation.

Les codes sont enregistrés hachés : un code oublié ne se relit pas, il se remplace (par un gestionnaire dans Réglages, ou avec `python manage.py shell`).

## Tests

```powershell
python manage.py test cotisation
```
