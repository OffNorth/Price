"""Un passage de veille : python -m veille [--rapide | --test-discord]"""
import argparse
import datetime as dt
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from . import analyse, discord, ebay, stockage
from .reseau import Client, SiteBloque
from .sites import SITES, lire_fiche
from .verrou import verrou


def scanner(cle, client, reglages, fin):
    """Toutes les offres d'un site. Première page de chaque rubrique d'abord."""
    site, offres, note = SITES[cle], {}, ""
    try:
        for p in range(1, reglages["pages"] + 1):
            for r in reglages["rubriques"]:
                if time.monotonic() > fin:
                    return offres, "temps écoulé"
                page = client.page(site["base"] + site["url"](r, p))
                for o in site["lire"](page) if page else []:
                    offres.setdefault(o["url"], {**o, "site": cle, "nom_site": site["nom"]})
    except SiteBloque as e:
        note = f"arrêt : {e}"
    return offres, note


def passage(cfg, etat, clients, maintenant, envoyer):
    jour, horodatage = maintenant.date().isoformat(), maintenant.strftime("%Y-%m-%dT%H:%M:%SZ")
    fin = time.monotonic() + cfg["duree_max_secondes"]
    with ThreadPoolExecutor(len(clients)) as ex:
        taches = {c: ex.submit(scanner, c, cl, cfg["sites"][c], fin) for c, cl in clients.items()}
        resultats = {c: t.result() for c, t in taches.items()}
    offres, vides = [], []
    for c, (trouvees, note) in resultats.items():
        print(f"{SITES[c]['nom']} : {len(trouvees)} offres {note}".rstrip())
        offres += trouvees.values()
        if not trouvees:
            vides.append(SITES[c]["nom"])

    marche, candidats = analyse.index_marche(offres), []
    for o in offres:
        if analyse.exclu(o, cfg):
            continue
        ev = analyse.evaluer(o, stockage.passe(etat, o["url"], jour), marche, cfg)
        if ev["signaux"] and not stockage.deja_signalee(etat, o["url"], o["prix"], jour):
            candidats.append((o, ev))
    candidats.sort(key=lambda c: (-len(c[1]["signaux"]), -max(
        analyse.baisse(c[0]["prix"], c[1]["mediane"]), analyse.baisse(c[0]["prix"], c[1]["croise"]))))

    alertes, rejetes = [], set()
    for o, ev in candidats:
        if len(alertes) >= cfg["alertes_max_par_passage"]:
            print("Limite d'alertes atteinte, le reste attendra le prochain passage")
            break
        try:
            page = clients[o["site"]].page(o["url"])
        except SiteBloque:
            page = None
        fiche = lire_fiche(page) if page else None
        motif = analyse.verifier(o, fiche)
        if motif:
            print(f"Écarté : {o['nom']} ({motif})")
            if motif.startswith("la fiche"):
                rejetes.add(o["url"])
            continue
        a = analyse.alerte(o, ev, fiche, horodatage)
        if envoyer(a):
            etat["alertes"][o["url"]] = {"prix": o["prix"], "jour": jour}
        alertes.append(a)

    for o in offres:
        if o["url"] not in rejetes:  # un prix démenti par la fiche ne doit pas fausser l'historique
            stockage.enregistrer(etat, o["url"], o, jour)
    stockage.purger(etat, jour)
    print(f"{len(alertes)} alerte(s), {len(etat['produits'])} produits suivis")
    return alertes, vides


def main():
    ap = argparse.ArgumentParser(prog="veille")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--data", default="data")
    ap.add_argument("--test-discord", action="store_true", help="envoie un message d'essai et s'arrête")
    ap.add_argument("--rapide", action="store_true", help="seulement les rubriques « rapide » de config.json")
    ap.add_argument("--test-ebay", action="store_true", help="vérifie les clés eBay et s'arrête")
    args = ap.parse_args()
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if args.test_discord:
        ok = bool(webhook) and discord.envoyer(webhook, {"content": "DealErrorBot est bien connecté à ce salon."})
        print("Message d'essai envoyé" if ok else "Échec : vérifiez le secret DISCORD_WEBHOOK_URL")
        return 0 if ok else 1
    if args.test_ebay:
        try:
            n = len(ebay.Ebay(os.environ.get("EBAY_CLIENT_ID", "").strip(),
                              os.environ.get("EBAY_CLIENT_SECRET", "").strip()).chercher("740617346602", 5000))
        except ebay.ErreurEbay as e:
            print(f"Échec eBay : {e}. Vérifiez EBAY_CLIENT_ID et EBAY_CLIENT_SECRET (clés Production)")
            return 1
        print(f"eBay répond : {n} annonce(s) trouvée(s) pour le produit d'essai")
        return 0
    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)
    if args.rapide:
        if not cfg.get("rapide"):
            print("Aucune rubrique dans la partie « rapide » de config.json")
            return 1
        cfg["sites"] = {c: {"pages": 1, "rubriques": r} for c, r in cfg["rapide"].items()}
    with verrou(args.data) as libre:
        if not libre:
            print("Un autre passage est déjà en cours, celui-ci est ignoré")
            return 0
        return lancer(cfg, args, webhook)


def lancer(cfg, args, webhook):
    if not webhook:
        print("DISCORD_WEBHOOK_URL absent : les alertes restent dans data/alertes.json")
    chemin = os.path.join(args.data, "historique.json.gz")
    etat = stockage.charger(chemin)
    clients = {c: Client(SITES[c]["base"], cfg["delai_secondes"]) for c in cfg["sites"]}
    envoyer = (lambda a: discord.envoyer(webhook, discord.message(a))) if webhook else (lambda a: True)
    maintenant = dt.datetime.now(dt.timezone.utc)
    alertes, vides = passage(cfg, etat, clients, maintenant, envoyer)
    stockage.sauver(chemin, etat)
    with open(os.path.join(args.data, "alertes.json"), "w", encoding="utf-8") as f:
        json.dump({"alertes": alertes}, f, ensure_ascii=False, indent=2)
    cles = [os.environ.get(v, "").strip() for v in ("EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET")]
    # eBay a besoin de Discord : ses alertes ne sont volontairement écrites dans aucun fichier.
    if all(cles) and webhook and not args.rapide:
        api = ebay.Ebay(*cles, delai={**ebay.DEFAUT, **cfg.get("ebay", {})}["delai_secondes"])
        jour_min = (maintenant.date() - dt.timedelta(days=7)).isoformat()
        ebay.passage(api, etat, cfg, maintenant, stockage.deja_signalee, envoyer, jour_min)
        stockage.sauver(chemin, etat)
    if vides:
        print("Aucune offre lue sur : " + ", ".join(vides) + ". Site bloqué ou page modifiée.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
