import datetime as dt
import io
import json
import os
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout

from veille import analyse, discord, ebay, stockage
from veille.__main__ import passage
from veille.reseau import Client, Robots, SiteBloque
from veille.verrou import verrou
from veille.sites import lire_fiche, lire_leclerc, lire_materiel, lire_topachat

CFG = json.load(open(os.path.join(os.path.dirname(__file__), "..", "config.json"), encoding="utf-8"))
JOUR = dt.datetime(2026, 12, 29, 12, tzinfo=dt.timezone.utc)


def carte_materiel(nom, prix, num):
    return (f'<div class="c-product-block"><a href="https://www.materiel.net/produit/{num}.html">'
            f'<span class="c-product__title x">{nom}</span></a><div class="o-product__prices ">{prix}</div></div>')


def fiche(prix, etat="NewCondition", stock="InStock", devise="EUR"):
    return '<script type="application/ld+json">' + json.dumps({
        "@type": "Product", "mpn": "REF1", "gtin13": "0123", "brand": {"name": "Marque"},
        "offers": {"@type": "Offer", "price": str(prix), "priceCurrency": devise,
                   "itemCondition": "https://schema.org/" + etat, "availability": "https://schema.org/" + stock,
                   "seller": {"name": "Materiel.net"}}}) + "</script>"


def offre(**k):
    return {"nom": "SSD Test 1 To", "prix": 50.0, "barre": None, "ean": None, "vendeur": "Materiel.net",
            "url": "u", "site": "materiel", "nom_site": "Materiel.net", **k}


class Extraction(unittest.TestCase):
    def test_materiel_derniere_carte_ne_deborde_pas(self):
        p = '<span class="o-product__price">549€<sup>95</sup></span>'
        page = carte_materiel("NV3 - 4 To", p, 1) + '<aside><span class="o-product__price">179€<sup>95</sup></span></aside>'
        self.assertEqual([(o["prix"], o["barre"]) for o in lire_materiel(page)], [(549.95, None)])

    def test_materiel_promo_et_milliers(self):
        p = '<span class="o-product__price">1 299€<sup>95</sup></span><span class="o-product__price x--promo">999€</span>'
        self.assertEqual([(o["prix"], o["barre"]) for o in lire_materiel(carte_materiel("X", p, 1))], [(999.0, 1299.95)])

    def test_leclerc_normal_promo_et_sans_prix(self):
        c = lambda n, t: (f'<article data-ean="012" data-product-card class="a"><a href="/fp/{n}" data-product-card-title '
                          f'title="{n} 24&quot;">x</a><span>{t}</span> Vendu par <span class="b">E.Leclerc</span></article>')
        page = (c("a", "Prix 1 089,10€ </span><span>1089") + c("b", "Prix barré 119,00€, nouveau prix 85,00€, remise 29 %")
                + c("c", "Vérifier la disponibilité Autres offres dispo dès 155,64€"))
        r = lire_leclerc(page)
        self.assertEqual([(o["prix"], o["barre"]) for o in r], [(1089.10, None), (85.0, 119.0)])
        self.assertEqual((r[0]["nom"], r[0]["vendeur"], r[0]["ean"]), ('a 24"', "E.Leclerc", "012"))

    def test_topachat(self):
        page = ('products:[{ref:"in1",label:"SSD 2.5\\" A",sublabel:"s",offer:{price:{price_final:180.49}},'
                'url_product:"\\u002Fpages\\u002Fa.html"},{ref:"in2",label:"Sans prix",url_product:"/b"}]')
        r = lire_topachat(page)
        self.assertEqual([(o["nom"], o["prix"], o["url"]) for o in r],
                         [('SSD 2.5" A', 180.49, "https://www.topachat.com/pages/a.html")])

    def test_fiche(self):
        self.assertEqual(lire_fiche(fiche(12.5))["prix"], 12.5)
        self.assertIsNone(lire_fiche("<html></html>"))


class Reseau(unittest.TestCase):
    def test_robots(self):
        r = Robots("User-agent: Autre\nDisallow: /\n\nUser-agent: *\nDisallow: /recherche\nDisallow: /*?tri=\n"
                   "Disallow: /a/\nAllow: /a/b\nDisallow: /fin$")
        ok = lambda c: r.autorise("https://x.fr" + c)
        self.assertEqual([ok(c) for c in ("/cat/tv", "/recherche?q=1", "/c?tri=p", "/a/c", "/a/b", "/fin", "/fin2")],
                         [True, False, False, False, True, False, True])

    def test_robots_nous_nomme(self):
        self.assertFalse(Robots("User-agent: DealErrorBot\nDisallow: /\n\nUser-agent: *\nAllow: /").autorise("https://x.fr/a"))

    def test_arret_au_premier_refus(self):
        appels = []

        def dl(url):
            appels.append(url)
            raise urllib.error.HTTPError(url, 403, "non", {}, None)
        c = Client("https://x.fr", 0, dl)
        for _ in range(3):
            with self.assertRaises(SiteBloque):
                c.page("https://x.fr/a")
        self.assertEqual(len(appels), 1)


    def test_pannes_isolees_puis_arret(self):
        def dl(url):
            if url.endswith("robots.txt"):
                return ""
            raise urllib.error.HTTPError(url, 500, "panne", {}, None)
        c = Client("https://x.fr", 0, dl)
        self.assertEqual([c.page("https://x.fr/a"), c.page("https://x.fr/b")], [None, None])
        with self.assertRaises(SiteBloque):
            c.page("https://x.fr/c")


class Analyse(unittest.TestCase):
    def signaux(self, o, passe=(), autres=()):
        return analyse.evaluer(o, list(passe), analyse.index_marche([o, *autres]), CFG)["signaux"]

    def test_mediane(self):
        self.assertTrue(self.signaux(offre(prix=60.0), [100] * 7))
        self.assertFalse(self.signaux(offre(prix=61.0), [100] * 7))
        self.assertFalse(self.signaux(offre(prix=60.0), [100] * 6))

    def test_marche_croise(self):
        autre = lambda p: [offre(nom="SSD Test - 1 To", prix=p, site="topachat", nom_site="TopAchat")]
        self.assertTrue(self.signaux(offre(prix=40.0), autres=autre(100.0)))
        self.assertFalse(self.signaux(offre(prix=41.0), autres=autre(100.0)))
        self.assertFalse(self.signaux(offre(prix=40.0), autres=[offre(nom="SSD Test 2 To", prix=100.0, site="topachat")]))

    def test_prix_barre_ignore_pour_un_vendeur_tiers(self):
        self.assertFalse(self.signaux(offre(barre=500.0, vendeur="Tiers")))
        self.assertTrue(self.signaux(offre(barre=500.0)))

    def test_verification(self):
        v = lambda **k: analyse.verifier(offre(), lire_fiche(fiche(**{"prix": 50, **k})))
        self.assertIsNone(v())
        for k in ({"prix": 90}, {"etat": "RefurbishedCondition"}, {"stock": "OutOfStock"}, {"devise": "USD"}):
            self.assertIsNotNone(v(**k), k)

    def test_exclusions(self):
        self.assertTrue(analyse.exclu(offre(nom="iPhone 15 Reconditionné"), CFG))
        self.assertTrue(analyse.exclu(offre(prix=5.0), CFG))
        self.assertFalse(analyse.exclu(offre(), CFG))


class Stockage(unittest.TestCase):
    def test_aller_retour_et_purge(self):
        etat = {"produits": {}, "alertes": {}}
        for j in ("2026-10-01", "2026-12-20", "2026-12-29"):
            stockage.enregistrer(etat, "u", offre(), j)
        stockage.purger(etat, "2026-12-29")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s", "h.gz")
            stockage.sauver(p, etat)
            etat = stockage.charger(p)
        self.assertEqual(list(etat["produits"]["u"]["h"]), ["2026-12-20", "2026-12-29"])
        self.assertEqual(stockage.passe(etat, "u", "2026-12-29"), [50.0])


class Discord(unittest.TestCase):
    def test_erreur_sans_fuite_du_webhook(self):
        def refuse(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 401, "non", {}, None)
        for adresse in ("https://discord.test/SECRET", "SECRET"):
            s = io.StringIO()
            with redirect_stdout(s):
                self.assertFalse(discord.envoyer(adresse, {}, refuse))
            self.assertNotIn("SECRET", s.getvalue())


class Passage(unittest.TestCase):
    def lancer(self, etat, prix_liste, prix_fiche, quand=JOUR, envoi=True):
        envois = []

        def dl(url):
            if url.endswith("robots.txt"):
                return ""
            if "/produit/" in url:
                return fiche(prix_fiche)
            return carte_materiel("SSD Test 1 To", f'<span class="o-product__price">{prix_liste}€</span>', 1)
        cfg = {**CFG, "sites": {"materiel": {"pages": 1, "rubriques": ["ssd/l1"]}}}
        with redirect_stdout(io.StringIO()):
            alertes, vides = passage(cfg, etat, {"materiel": Client("https://www.materiel.net", 0, dl)}, quand,
                                     lambda a: envois.append(a) or envoi)
        for a in envois:
            json.dumps(discord.message(a))
        return envois

    def etat(self):
        e = {"produits": {}, "alertes": {}}
        for i in range(1, 21):
            stockage.enregistrer(e, "https://www.materiel.net/produit/1.html", offre(prix=200.0),
                                 (JOUR.date() - dt.timedelta(days=i)).isoformat())
        return e

    def test_alerte_puis_pas_de_doublon(self):
        e = self.etat()
        r = self.lancer(e, 50, 50)
        self.assertEqual((len(r), r[0]["ecart_pct"], r[0]["severite"], r[0]["prix_reference_median_30j"]), (1, 75.0, "forte", 200.0))
        self.assertEqual(self.lancer(e, 50, 50), [])
        self.assertEqual(len(self.lancer(e, 40, 40)), 1)

    def test_prix_dementi_par_la_fiche(self):
        e = self.etat()
        self.assertEqual(self.lancer(e, 50, 200), [])
        self.assertNotIn("2026-12-29", e["produits"]["https://www.materiel.net/produit/1.html"]["h"])

    def test_envoi_rate_retente_au_passage_suivant(self):
        e = self.etat()
        self.lancer(e, 50, 50, envoi=False)
        self.assertEqual(len(self.lancer(e, 50, 50)), 1)


class Verrou(unittest.TestCase):
    def test_un_seul_passage_et_verrou_perime(self):
        with tempfile.TemporaryDirectory() as d:
            with verrou(d) as a, verrou(d) as b:
                self.assertEqual((a, b), (True, False))
            chemin = os.path.join(d, "passage.lock")
            self.assertFalse(os.path.exists(chemin))
            open(chemin, "w").close()
            os.utime(chemin, (0, 0))
            with verrou(d) as c:
                self.assertTrue(c)


class EbayTest(unittest.TestCase):
    REF = {"nom": "Ecran MSI MAG 275CQF E18", "ean": "4711377289573", "prix": 200.0, "jours": 10, "url": "u"}

    def annonce(self, prix="60.00", **k):
        return {"title": "MSI MAG 275CQF E18 27 pouces neuf", "itemWebUrl": "https://www.ebay.fr/itm/1?hash=x",
                "conditionId": "1000", "price": {"value": prix, "currency": "EUR"},
                "seller": {"username": "jean", "feedbackScore": 500, "feedbackPercentage": "99.5"},
                "shippingOptions": [{"shippingCost": {"value": "10.00", "currency": "EUR"}}], **k}

    def examiner(self, a):
        return ebay.examiner(a, self.REF, CFG, ebay.DEFAUT, "t")

    def test_annonce_retenue_livraison_comprise_sans_nom_de_vendeur(self):
        a = self.examiner(self.annonce())
        self.assertEqual((a["prix_observe"], a["ecart_pct"], a["severite"]), (70.0, 65.0, "a_verifier"))
        self.assertNotIn("jean", json.dumps(a) + json.dumps(discord.message(a)))

    def test_annonces_ecartees(self):
        for k in ({"prix": "75.00"}, {"title": "Pied pour ecran MSI"}, {"title": "Housse MSI MAG 275CQF"},
                  {"conditionId": "3000"}, {"seller": {"feedbackScore": 3, "feedbackPercentage": "100"}},
                  {"seller": {}}, {"price": {"value": "60", "currency": "USD"}}):
            self.assertIsNone(self.examiner(self.annonce(**k)), k)

    def test_requete(self):
        urls = []

        def ouvrir(req, timeout):
            urls.append(req.full_url)
            corps = {"access_token": "J"} if "oauth2" in req.full_url else {"total": 0}
            return io.BytesIO(json.dumps(corps).encode())
        api = ebay.Ebay("a", "b", 0, ouvrir)
        self.assertEqual(api.chercher("4711377289573", 80), [])
        api.chercher("0740617346602", 80)
        self.assertEqual(len(urls), 3)
        self.assertIn("q=4711377289573", urls[1])
        self.assertIn("gtin=740617346602", urls[2])

    def test_passage_rotation_doublons_et_panne(self):
        etat = {"produits": {}, "alertes": {}}
        for i in range(3):
            stockage.enregistrer(etat, f"u{i}", offre(nom=self.REF["nom"], prix=200.0, ean=f"471137728957{i}"), "2026-12-29")
        stockage.enregistrer(etat, "tiers", offre(prix=200.0, ean="4711377289999", vendeur="Tiers"), "2026-12-29")
        cherches, envois, soi = [], [], self

        class Api:
            def chercher(self, ean, prix_max):
                cherches.append(ean[-1])
                if len(cherches) == 4:
                    raise ebay.ErreurEbay("HTTP 429")
                return [soi.annonce()]
        cfg = {**CFG, "ebay": {"produits_par_passage": 2}}
        with redirect_stdout(io.StringIO()):
            for _ in range(2):
                ebay.passage(Api(), etat, cfg, JOUR, stockage.deja_signalee, lambda a: envois.append(a) or True, "2026-12-22")
        self.assertEqual((cherches, len(envois), etat["ebay_curseur"]), (["0", "1", "2", "0"], 1, 0))
        self.assertNotIn("https://www.ebay.fr/itm/1", etat["produits"])


if __name__ == "__main__":
    unittest.main()
