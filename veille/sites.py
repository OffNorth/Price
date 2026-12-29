"""Extraction des offres. Chaque carte produit est lue dans ses propres limites."""
import html
import json
import re

MONTANT = r"([\d\s\u202f\xa0]+(?:,\d\d)?)\s*€"


def _nombre(texte):
    return float(re.sub(r"[^\d,]", "", texte).replace(",", "."))


def _texte(bloc):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", bloc))).strip()


def _un(motif, texte):
    m = re.search(motif, texte, re.S)
    return m[1] if m else None


def lire_topachat(page):
    debut = page.find("products:[{ref:")
    offres = []
    if debut < 0:
        return offres
    for bloc in re.split(r'\{ref:(?=")', page[debut:])[1:]:
        # Les champs utiles précèdent toujours url_product, qui clôt la carte.
        m = re.search(r'url_product:"([^"]*)"', bloc)
        if not m:
            continue
        bloc, url = bloc[:m.start()], m[1].replace("\\u002F", "/")
        nom = _un(r'label:"((?:[^"\\]|\\.)*)"', bloc)
        prix = _un(r"price_final:([\d.]+)", bloc)
        if nom and prix:
            offres.append({"nom": nom.replace('\\"', '"').replace("\\u002F", "/"), "prix": float(prix), "barre": None,
                           "ean": None, "vendeur": "TopAchat", "url": "https://www.topachat.com" + url})
    return offres


def lire_materiel(page):
    offres = []
    for bloc in page.split('class="c-product-block"')[1:]:
        nom, url = _un(r"c-product__title[^>]*>([^<]*)", bloc), _un(r'href="([^"]*/produit/[^"]*)"', bloc)
        # Le premier bloc de prix seulement : la dernière carte contient tout le reste de la page.
        zone = _un(r'<div class="o-product__prices[^"]*">(.*?)</div>', bloc)
        prix = re.findall(r'o-product__price[^"]*">([^<€]*)€(?:<sup>(\d+))?', zone or "")
        if not (nom and url and prix):
            continue
        prix = [_nombre(html.unescape(e) + "," + (c or "00")) for e, c in prix]
        offres.append({"nom": html.unescape(nom).strip(), "prix": prix[-1], "barre": prix[0] if len(prix) > 1 else None,
                       "ean": None, "vendeur": "Materiel.net", "url": url})
    return offres


def lire_leclerc(page):
    offres = []
    for bloc in re.findall(r"<article\b[^>]*data-product-card.*?</article>", page, re.S):
        nom, url = _un(r'data-product-card-title title="([^"]*)"', bloc), _un(r'href="(/fp/[^"#]*)"', bloc)
        texte = _texte(bloc)
        promo = re.search("Prix barré " + MONTANT + ", nouveau prix " + MONTANT, texte)
        simple = re.search("Prix " + MONTANT, texte)
        if not (nom and url and (promo or simple)):
            continue  # « Vérifier la disponibilité » : aucun prix affiché
        vendeur = _un(r"Vendu par\s*<span[^>]*>([^<]*)", bloc)
        offres.append({"nom": html.unescape(nom).strip(), "prix": _nombre(promo[2] if promo else simple[1]),
                       "barre": _nombre(promo[1]) if promo else None, "ean": _un(r'data-ean="(\d+)"', bloc),
                       "vendeur": (html.unescape(vendeur).strip() if vendeur else "") or "inconnu",
                       "url": "https://www.e.leclerc" + html.unescape(url)})
    return offres


SITES = {
    "topachat": {"nom": "TopAchat", "base": "https://www.topachat.com", "lire": lire_topachat,
                 "url": lambda r, p: f"/pages/produits_cat_est_{r}" + (f"_puis_page_est_{p}" if p > 1 else "") + ".html"},
    "materiel": {"nom": "Materiel.net", "base": "https://www.materiel.net", "lire": lire_materiel,
                 "url": lambda r, p: f"/{r}/"},
    "leclerc": {"nom": "E.Leclerc", "base": "https://www.e.leclerc", "lire": lire_leclerc,
                "url": lambda r, p: f"/cat/{r}" + (f"?page={p}" if p > 1 else "")},
}


def lire_fiche(page):
    """Offre principale décrite dans le JSON-LD de la fiche, ou None."""
    for brut in re.findall(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", page, re.S):
        try:
            data = json.loads(brut, strict=False)
        except ValueError:
            continue
        for obj in data if isinstance(data, list) else [data]:
            if not isinstance(obj, dict) or obj.get("@type") != "Product":
                continue
            offres = obj.get("offers") or []
            for o in offres if isinstance(offres, list) else [offres]:
                if o.get("@type") != "Offer" or o.get("price") in (None, ""):
                    continue
                fin = lambda c: str(o.get(c) or "").rsplit("/", 1)[-1]
                marque, vendeur = obj.get("brand"), o.get("seller")
                return {"prix": float(o["price"]), "devise": o.get("priceCurrency"), "etat": fin("itemCondition"),
                        "stock": fin("availability"), "ean": str(obj.get("gtin13") or "") or None,
                        "reference": str(obj.get("mpn") or obj.get("sku") or ""),
                        "marque": marque.get("name", "") if isinstance(marque, dict) else str(marque or ""),
                        "vendeur": vendeur.get("name") if isinstance(vendeur, dict) else None}
    return None
