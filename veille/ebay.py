"""Recherche sur eBay.fr par l'API officielle Browse, à partir de produits déjà connus chez les enseignes.

Aucun prix eBay n'entre dans l'historique, et aucun nom de vendeur n'est conservé.
"""
import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import analyse
from .reseau import AGENT

API = "https://api.ebay.com"
DEFAUT = {"produits_par_passage": 60, "prix_reference_min": 50, "ecart_pct": 60, "avis_vendeur_min": 100,
          "note_vendeur_min": 98, "delai_secondes": 0.5}


class ErreurEbay(Exception):
    pass


class Ebay:
    def __init__(self, identifiant, secret, delai=0.5, ouvrir=urllib.request.urlopen, dormir=time.sleep):
        self._cle = base64.b64encode(f"{identifiant}:{secret}".encode()).decode()
        self._delai, self._ouvrir, self._dormir, self._jeton = delai, ouvrir, dormir, None

    def _json(self, req):
        try:
            with self._ouvrir(req, timeout=20) as rep:
                return json.loads(rep.read())
        except urllib.error.HTTPError as e:
            raise ErreurEbay(f"HTTP {e.code}") from e
        except (OSError, ValueError) as e:
            raise ErreurEbay(type(e).__name__) from e

    def _authentifier(self):
        corps = urllib.parse.urlencode({"grant_type": "client_credentials", "scope": API + "/oauth/api_scope"}).encode()
        try:
            self._jeton = self._json(urllib.request.Request(API + "/identity/v1/oauth2/token", corps, {
                "Authorization": "Basic " + self._cle, "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": AGENT}))["access_token"]
        except KeyError as e:
            raise ErreurEbay("réponse d'authentification inattendue") from e

    def chercher(self, ean, prix_max):
        if not self._jeton:
            self._authentifier()
        code = ean.lstrip("0")
        params = {"limit": "20", "sort": "price", "filter": ",".join([
            "buyingOptions:{FIXED_PRICE}", "conditionIds:{1000}", f"price:[..{prix_max:.2f}]", "priceCurrency:EUR"])}
        # eBay n'accepte que les UPC (12 chiffres) dans gtin ; les autres codes passent en mot-clé.
        params["gtin" if len(code) <= 12 else "q"] = code.zfill(12) if len(code) <= 12 else code
        self._dormir(self._delai)
        rep = self._json(urllib.request.Request(
            API + "/buy/browse/v1/item_summary/search?" + urllib.parse.urlencode(params),
            headers={"Authorization": "Bearer " + self._jeton, "X-EBAY-C-MARKETPLACE-ID": "EBAY_FR", "User-Agent": AGENT}))
        return rep.get("itemSummaries") or []


def references(etat, jour_min, cfg, reglages):
    """Produits vendus par l'enseigne elle-même, avec code-barres et vus récemment."""
    res = []
    for url, p in sorted(etat["produits"].items()):
        jours = [j for j in p["h"] if j >= jour_min]
        if not (p.get("e") and p.get("m") and jours):
            continue
        prix = analyse.statistics.median(p["h"].values())
        if prix >= reglages["prix_reference_min"] and not analyse.exclu({"nom": p["n"], "prix": prix}, cfg):
            res.append({"nom": p["n"], "ean": p["e"], "prix": prix, "jours": len(p["h"]), "url": url})
    return res


def meme_produit(reference, titre):
    """Le titre doit reprendre une référence de modèle, sinon une bonne part des mots."""
    a, b = analyse.normaliser(reference).split(), analyse.normaliser(titre).split()
    unites = re.compile(r"\d+(go|to|gb|tb|hz|mhz|ms|cm|mm|w|k|p|mah|g|x\d+)$")
    modeles = [m for m in a if len(m) >= 4 and re.search(r"\d", m) and re.search(r"[a-z]", m) and not unites.match(m)]
    if modeles:
        return any(m in "".join(b) for m in modeles)
    mots = {m for m in a if len(m) >= 2}
    return bool(mots) and len(mots & set(b)) >= 0.6 * len(mots)


def examiner(annonce, ref, cfg, reglages, horodatage):
    """Alerte si l'annonce est crédible et assez basse, sinon None."""
    prix = annonce.get("price") or {}
    vendeur = annonce.get("seller") or {}
    titre, lien = annonce.get("title") or "", annonce.get("itemWebUrl") or ""
    if prix.get("currency") != "EUR" or annonce.get("conditionId") != "1000" or not lien.startswith("https://www.ebay."):
        return None
    livraisons = [o["shippingCost"] for o in annonce.get("shippingOptions") or [] if o.get("shippingCost")]
    frais = min((float(f["value"]) for f in livraisons if f.get("currency") == "EUR"), default=None)
    total = round(float(prix["value"]) + (frais or 0), 2)
    avis, note = int(vendeur.get("feedbackScore") or 0), float(vendeur.get("feedbackPercentage") or 0)
    ecart = analyse.baisse(total, ref["prix"])
    if (ecart < reglages["ecart_pct"] or avis < reglages["avis_vendeur_min"] or note < reglages["note_vendeur_min"]
            or analyse.exclu({"nom": titre, "prix": total}, cfg) or not meme_produit(ref["nom"], titre)):
        return None
    return {
        "site": "eBay.fr", "produit": titre, "marque": "", "modele": ref["nom"], "reference": ref["ean"],
        "url": lien.split("?")[0], "prix_observe": total, "devise": "EUR", "prix_reference_median_30j": None,
        "prix_marche_croise": ref["prix"], "ecart_pct": ecart, "vendeur": f"{note:g} % positif, {avis} avis",
        "stock": "annonce active", "livraison": "à vérifier" if frais is None else f"{frais:.2f} € (comprise)",
        "etat": "neuf", "confiance": 45 if ref["jours"] >= 7 else 35, "severite": "a_verifier",
        "preuves": [horodatage, f"prix relevé : {total} €", "comparaison : " + ref["url"]],
        "raison": f"{ecart:.0f} % sous le prix en enseigne ; sur eBay, un prix très bas peut aussi cacher une arnaque "
                  "ou un accessoire", "action_recommandee": "verifier manuellement",
    }


def passage(api, etat, cfg, maintenant, deja_signalee, envoyer, jour_min):
    """Interroge eBay pour une tranche de produits ; la suivante sera traitée au prochain passage."""
    reglages = {**DEFAUT, **cfg.get("ebay", {})}
    refs, jour = references(etat, jour_min, cfg, reglages), maintenant.date().isoformat()
    if not refs:
        print("eBay : aucun produit de référence pour l'instant")
        return 0
    debut, n = etat.get("ebay_curseur", 0) % len(refs), min(reglages["produits_par_passage"], len(refs))
    faits = alertes = 0
    vus = set()
    try:
        for i in range(n):
            ref = refs[(debut + i) % len(refs)]
            annonces = api.chercher(ref["ean"], ref["prix"] * (1 - reglages["ecart_pct"] / 100))
            faits += 1
            for annonce in annonces:
                a = examiner(annonce, ref, cfg, reglages, maintenant.strftime("%Y-%m-%dT%H:%M:%SZ"))
                if not a or a["url"] in vus or deja_signalee(etat, a["url"], a["prix_observe"], jour):
                    continue
                if alertes >= cfg["alertes_max_par_passage"]:
                    break
                vus.add(a["url"])
                alertes += 1
                if envoyer(a):
                    etat["alertes"][a["url"]] = {"prix": a["prix_observe"], "jour": jour}
    except ErreurEbay as e:
        print(f"eBay : arrêt ({e})")
    etat["ebay_curseur"] = (debut + faits) % len(refs)
    print(f"eBay : {faits} produits cherchés sur {len(refs)}, {alertes} alerte(s)")
    return alertes
