# Price : veille d'erreurs de prix

Un bot lit les prix de TopAchat, Materiel.net et E.Leclerc toutes les 2 heures, garde 30 jours d'historique et
signale sur Discord les prix anormalement bas. Il n'achète rien. Une alerte signale une erreur **possible**.

## Mise en route

1. **Discord** : paramètres d'un salon > Intégrations > Webhooks > Nouveau webhook, puis copier l'URL.
2. **GitHub** : Settings > Secrets and variables > Actions > New repository secret.
   Nom : `DISCORD_WEBHOOK_URL`. Valeur : l'URL copiée. Ne la mettez jamais dans le code.
3. **Fusionner ce code dans `main`** : GitHub ne lance les tâches programmées que depuis la branche par défaut.
4. **Tester** : onglet Actions > Veille des prix > Run workflow, en cochant le message d'essai.

## Quand une alerte part

| Signal | Condition |
|---|---|
| Historique | au moins 40 % sous la médiane des 30 derniers jours (dès 7 jours de données) |
| Historique court | au moins 50 % sous la médiane, avec 1 à 6 jours de données |
| Autres sites | au moins 60 % sous le prix du même produit (code-barres, sinon nom identique) |
| Prix barré | au moins 70 % sous le prix barré, si l'enseigne vend elle-même |

Avant d'alerter, le bot rouvre la fiche : si le prix diffère, ou si le produit n'est pas neuf ou pas en stock,
l'alerte est annulée. Un produit déjà signalé ne l'est plus pendant 7 jours, sauf nouvelle baisse de 10 %.

## Réglages

Tout est dans `config.json` : seuils, rubriques, mots exclus, délai entre deux pages.

## Règles suivies

Le bot s'annonce sous son nom (`DealErrorBot`), respecte robots.txt, attend 2 secondes entre deux pages d'un même
site et s'arrête dès qu'un site le refuse.

## À savoir

- L'historique est dans la branche `prix-data`, réécrite à chaque passage. Ne la supprimez pas.
- Si un site ne renvoie plus aucune offre, le passage est marqué en échec dans l'onglet Actions.
- Les frais de livraison ne sont pas lus.
- Sur Materiel.net, seule une quinzaine de prix par rubrique est visible.
- Dans un dépôt public, GitHub suspend les tâches programmées après 60 jours sans activité.

## Sur un PC Windows

Créer `lancer.bat` (ignoré par git, il contient vos secrets ; ne le partagez pas) :

    @echo off
    cd /d C:\Price
    set PYTHONUTF8=1
    set "DISCORD_WEBHOOK_URL=..."
    set "EBAY_CLIENT_ID=..."
    set "EBAY_CLIENT_SECRET=..."
    python -m veille %*

| Commande | Effet |
|---|---|
| `lancer.bat` | passage complet, puis eBay si ses clés sont présentes |
| `lancer.bat --rapide` | seulement les rubriques `rapide` de `config.json` |
| `lancer.bat --test-discord` | message d'essai |
| `lancer.bat --test-ebay` | vérifie les clés eBay |

Deux passages ne tournent jamais en même temps : le second est ignoré.

## eBay

Le bot cherche sur eBay.fr, par code-barres, les produits vendus par les enseignes elles-mêmes, et signale les annonces
neuves en achat immédiat au moins 60 % moins chères, livraison comprise si elle est connue. Les petits vendeurs et les
titres qui ne correspondent pas sont écartés. Une alerte eBay reste toujours « à vérifier ».

- Il faut des clés **Production** d'un compte développeur eBay. Limite par défaut : 5 000 appels par jour.
- Aucun prix eBay n'entre dans l'historique. eBay n'est pas branché sur GitHub Actions, car le dépôt publie ses résultats.
- 60 produits par passage, à tour de rôle. Seuls ceux dont le code-barres est affiché en liste (E.Leclerc) sont cherchés.

## Tests

    python -m unittest
