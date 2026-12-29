"""Empêche deux passages simultanés d'écraser l'historique l'un de l'autre."""
import contextlib
import os
import time


@contextlib.contextmanager
def verrou(dossier, perime=1800):
    """Donne True si la place est libre. Un verrou de plus de 30 min vient d'un passage interrompu."""
    os.makedirs(dossier, exist_ok=True)
    chemin = os.path.join(dossier, "passage.lock")
    with contextlib.suppress(FileNotFoundError):
        if time.time() - os.path.getmtime(chemin) > perime:
            os.remove(chemin)
    try:
        os.close(os.open(chemin, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        yield False
        return
    try:
        yield True
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.remove(chemin)
