"""Envoi des alertes sur Discord. L'URL du webhook ne doit jamais apparaître dans les journaux."""
import json
import time
import urllib.error
import urllib.request

from .reseau import AGENT


def message(a):
    forte = a["severite"] == "forte"
    euro = lambda v: f"{v:.2f} €".replace(".", ",") if v else "inconnu"
    champs = [("Prix relevé", euro(a["prix_observe"])), ("Médiane 30 j", euro(a["prix_reference_median_30j"])),
              ("Autres sites", euro(a["prix_marche_croise"])), ("Vendeur", a["vendeur"]), ("Stock", a["stock"]),
              ("Confiance", f"{a['confiance']}/100")]
    return {"allowed_mentions": {"parse": []}, "embeds": [{
        "title": (("Forte probabilité d'erreur : " if forte else "À vérifier : ") + a["produit"])[:250],
        "url": a["url"], "color": 0xD93025 if forte else 0xF9AB00, "description": (f"{a['site']} · " + a["raison"])[:2000],
        "fields": [{"name": n, "value": str(v)[:200] or "inconnu", "inline": True} for n, v in champs],
        "footer": {"text": "Erreur possible, pas certaine. Le prix peut changer et le vendeur annuler. " + a["preuves"][0]},
    }]}


def envoyer(webhook, contenu, ouvrir=urllib.request.urlopen, dormir=time.sleep):
    """Renvoie True si Discord a accepté le message."""
    try:
        req = urllib.request.Request(webhook, json.dumps(contenu).encode(),
                                     {"Content-Type": "application/json", "User-Agent": AGENT})
    except ValueError:
        print("Discord : l'adresse du webhook est invalide")
        return False
    for _ in range(3):
        try:
            with ouvrir(req, timeout=15):
                return True
        except urllib.error.HTTPError as e:
            if e.code != 429:
                print(f"Discord : refus HTTP {e.code}")
                return False
            try:
                attente = float(e.headers.get("Retry-After") or 2)
            except ValueError:
                attente = 2
            dormir(min(attente, 30))
        except OSError as e:
            print(f"Discord : pas de réponse ({type(e).__name__})")
            return False
    return False
