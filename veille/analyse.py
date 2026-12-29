"""Repérage des anomalies et rédaction des alertes."""
import re
import statistics
import unicodedata


def normaliser(nom):
    s = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", s))


def ean(valeur):
    return (valeur or "").lstrip("0") or None


def exclu(offre, cfg):
    nom = unicodedata.normalize("NFKD", offre["nom"]).encode("ascii", "ignore").decode().lower()
    return offre["prix"] < cfg["prix_minimum"] or any(m in nom for m in cfg["mots_exclus"])


def baisse(prix, reference):
    return round(100 * (1 - prix / reference), 1) if reference else 0.0


def index_marche(offres):
    """Prix par produit identique (EAN, sinon nom normalisé strictement égal) et par site."""
    idx = {}
    for o in offres:
        for cle in {ean(o["ean"]), normaliser(o["nom"])} - {None, ""}:
            idx.setdefault(cle, {}).setdefault(o["site"], []).append(o["prix"])
    return idx


def evaluer(offre, passe, marche, cfg):
    """passe : prix des jours précédents. Renvoie les signaux déclenchés et les références."""
    prix, signaux = offre["prix"], []
    mediane = statistics.median(passe) if passe else None
    b = baisse(prix, mediane)
    if len(passe) >= cfg["jours_historique_min"]:
        if b >= cfg["baisse_mediane_pct"]:
            signaux.append(f"{b:.0f} % sous la médiane de {len(passe)} jours")
    elif b >= 50:
        signaux.append(f"{b:.0f} % sous un historique encore court ({len(passe)} j)")
    autres = {}
    for cle in {ean(offre["ean"]), normaliser(offre["nom"])} - {None, ""}:
        for site, lst in marche.get(cle, {}).items():
            if site != offre["site"]:
                autres[site] = min(lst + ([autres[site]] if site in autres else []))
    croise = statistics.median(autres.values()) if autres else None
    if baisse(prix, croise) >= cfg["ecart_marche_pct"]:
        signaux.append(f"{baisse(prix, croise):.0f} % sous {', '.join(sorted(autres))}")
    # Un prix barré est peu fiable : compté seulement si l'enseigne vend elle-même.
    if offre["vendeur"] == offre["nom_site"] and baisse(prix, offre["barre"]) >= cfg["prix_barre_pct"]:
        signaux.append(f"{baisse(prix, offre['barre']):.0f} % sous le prix barré")
    return {"signaux": signaux, "mediane": mediane, "jours": len(passe), "croise": croise, "sources": sorted(autres)}


def verifier(offre, fiche):
    """Motif de rejet après relecture de la fiche, ou None. Une fiche illisible n'est pas un rejet."""
    if fiche is None:
        return None
    if fiche["devise"] != "EUR":
        return "devise autre que l'euro"
    if fiche["etat"] and fiche["etat"] != "NewCondition":
        return "produit non neuf"
    if fiche["stock"] and fiche["stock"] not in ("InStock", "LimitedAvailability", "OnlineOnly"):
        return "pas en stock"
    if abs(fiche["prix"] - offre["prix"]) > 0.1 * offre["prix"]:
        return f"la fiche affiche {fiche['prix']} €"
    return None


def alerte(offre, ev, fiche, horodatage):
    ecart = max(baisse(offre["prix"], ev["mediane"]), baisse(offre["prix"], ev["croise"]))
    if not ecart:
        ecart = baisse(offre["prix"], offre["barre"])
    score = 30 + 15 * len(ev["signaux"]) + min(ev["jours"], 30) // 2 + (15 if ecart >= 60 else 0)
    score += 10 if fiche else -20
    promo = baisse(offre["prix"], offre["barre"]) >= 20
    if promo:
        score -= 15  # l'enseigne annonce elle-même une promotion
    score = max(5, min(score, 90))
    forte = score >= 75 and fiche is not None and not promo
    raison = " ; ".join(ev["signaux"])
    if promo:
        raison += " ; une promotion est affichée, ce n'est peut-être pas une erreur"
    if not fiche:
        raison += " ; fiche produit illisible, prix non confirmé"
    f = fiche or {}
    return {
        "site": offre["nom_site"], "produit": offre["nom"], "marque": f.get("marque", ""), "modele": offre["nom"],
        "reference": f.get("reference") or offre["ean"] or "", "url": offre["url"], "prix_observe": offre["prix"],
        "devise": "EUR", "prix_reference_median_30j": ev["mediane"], "prix_marche_croise": ev["croise"],
        "ecart_pct": ecart, "vendeur": f.get("vendeur") or offre["vendeur"], "stock": f.get("stock") or "inconnu",
        "livraison": "à vérifier", "etat": "neuf" if f.get("etat") == "NewCondition" else "inconnu",
        "confiance": score, "severite": "forte" if forte else "a_verifier",
        "preuves": [horodatage, f"prix relevé : {offre['prix']} €",
                    "comparaison : " + (", ".join(ev["sources"]) or f"historique {offre['nom_site']}, {ev['jours']} j")],
        "raison": raison, "action_recommandee": "verifier manuellement",
    }
