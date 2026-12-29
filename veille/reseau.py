"""Accès réseau poli : robots.txt, délai par site, arrêt au premier refus."""
import gzip
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

AGENT = "DealErrorBot/1.0"
SIGNES_BLOCAGE = ("_____tmd_____", "Enable JavaScript and cookies to continue", "cf-challenge", "captcha-delivery.com")


class SiteBloque(Exception):
    """Le site refuse les robots ou ne répond plus : on n'insiste pas."""


def _telecharger(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": AGENT, "Accept-Encoding": "gzip", "Accept-Language": "fr-FR,fr;q=0.9"})
    with urllib.request.urlopen(req, timeout=20) as rep:
        brut = rep.read()
        if rep.headers.get("Content-Encoding") == "gzip":
            brut = gzip.decompress(brut)
        return brut.decode("utf-8", "replace")


class Robots:
    """robots.txt avec jokers (* et $), la règle la plus longue l'emporte."""

    def __init__(self, texte, agent="dealerrorbot"):
        groupes, agents, regles = [], [], []
        for ligne in texte.splitlines():
            ligne = ligne.split("#")[0].strip()
            if ":" not in ligne:
                continue
            cle, val = (x.strip() for x in ligne.split(":", 1))
            cle = cle.lower()
            if cle == "user-agent":
                if regles:
                    groupes.append((agents, regles))
                    agents, regles = [], []
                agents.append(val.lower())
            elif cle in ("allow", "disallow") and agents:
                regles.append((cle == "allow", val))
        groupes.append((agents, regles))
        noms = agent if any(agent in a for a, _ in groupes) else "*"
        self.regles = [r for a, rs in groupes if noms in a for r in rs if r[1]]

    def autorise(self, url):
        p = urlsplit(url)
        chemin = (p.path or "/") + ("?" + p.query if p.query else "")
        meilleur = (-1, True)
        for permis, motif in self.regles:
            rx = "".join(".*" if c == "*" else re.escape(c) for c in motif.removesuffix("$"))
            if re.match(rx + ("$" if motif.endswith("$") else ""), chemin):
                meilleur = max(meilleur, (len(motif), permis))
        return meilleur[1]


class Client:
    """Un client par site, utilisé par un seul fil d'exécution."""

    def __init__(self, base, delai, telecharger=_telecharger, dormir=time.sleep):
        self.base, self.delai = base, delai
        self._dl, self._dormir = telecharger, dormir
        self._robots, self._dernier, self.bloque, self._pannes = None, 0.0, False, 0

    def _get(self, url):
        if self.bloque:
            raise SiteBloque("site déjà écarté pour ce passage")
        attente = self.delai - (time.monotonic() - self._dernier)
        if self._dernier and attente > 0:
            self._dormir(attente)
        try:
            page = self._dl(url)
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return None
            # Une page en panne est sautée ; à la troisième, on laisse le site tranquille.
            if e.code in (500, 502, 504) and self._robots is not None and self._pannes < 2:
                self._pannes += 1
                return None
            self.bloque = True
            raise SiteBloque(f"HTTP {e.code}") from e
        except (OSError, EOFError) as e:
            self.bloque = True
            raise SiteBloque(f"pas de réponse ({type(e).__name__})") from e
        finally:
            self._dernier = time.monotonic()
        if any(s in page for s in SIGNES_BLOCAGE):
            self.bloque = True
            raise SiteBloque("page anti-robot")
        return page

    def page(self, url):
        """Renvoie le HTML, ou None si la page est absente ou interdite par robots.txt."""
        if self._robots is None:
            texte = self._get(self.base + "/robots.txt")
            self._robots = Robots(texte or "")
        return self._get(url) if self._robots.autorise(url) else None
