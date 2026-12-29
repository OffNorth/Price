"""Historique des prix : un prix (le plus bas) par produit et par jour, 31 jours glissants."""
import datetime as dt
import gzip
import json
import os

JOURS = 31


def charger(chemin):
    if not os.path.exists(chemin):
        return {"produits": {}, "alertes": {}}
    with gzip.open(chemin, "rt", encoding="utf-8") as f:
        return json.load(f)


def sauver(chemin, etat):
    os.makedirs(os.path.dirname(chemin) or ".", exist_ok=True)
    tmp = chemin + ".tmp"
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(etat, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    os.replace(tmp, chemin)


def passe(etat, cle, jour):
    """Prix des 30 jours précédents, jour courant exclu."""
    debut = (dt.date.fromisoformat(jour) - dt.timedelta(days=30)).isoformat()
    return [p for j, p in etat["produits"].get(cle, {}).get("h", {}).items() if debut <= j < jour]


def enregistrer(etat, cle, offre, jour):
    p = etat["produits"].setdefault(cle, {"h": {}})
    p["n"] = offre["nom"]
    if offre.get("ean"):
        p["e"] = offre["ean"]
    p["m"] = int(offre["vendeur"] == offre["nom_site"])  # vendu par l'enseigne elle-même
    p["h"][jour] = min(offre["prix"], p["h"].get(jour, offre["prix"]))


def purger(etat, jour):
    limite = (dt.date.fromisoformat(jour) - dt.timedelta(days=JOURS)).isoformat()
    for cle, p in list(etat["produits"].items()):
        p["h"] = {j: v for j, v in p["h"].items() if j >= limite}
        if not p["h"]:
            del etat["produits"][cle]
    etat["alertes"] = {c: a for c, a in etat["alertes"].items() if a["jour"] >= limite}


def deja_signalee(etat, cle, prix, jour):
    """Même produit : pas de nouvelle alerte avant 7 jours, sauf nouvelle baisse d'au moins 10 %."""
    a = etat["alertes"].get(cle)
    if not a:
        return False
    recent = (dt.date.fromisoformat(jour) - dt.date.fromisoformat(a["jour"])).days < 7
    return recent and prix > 0.9 * a["prix"]
