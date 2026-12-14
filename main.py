import re
import time
from tqdm import tqdm
import requests
from bs4 import BeautifulSoup
import json
import os
import argparse
from datetime import datetime, timezone


BUCKET = os.environ.get("BUCKET", "avis-projet-groupe-XX")
PRODUIT = "Spider-Man: Brand New Day (AlloCiné, critiques spectateurs)"


BASE = "https://www.allocine.fr"

EN_TETES = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
}

MOIS = {"janvier": 1, "février": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6,
        "juillet": 7, "août": 8, "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12}


def get_page(url):
    """Télécharge la page. Renvoie la réponse, ou None en cas d'erreur."""
    try:
        response = requests.get(url, headers=EN_TETES, timeout=20)
        response.raise_for_status()
        return response
    except requests.exceptions.RequestException as e:
        print(f"Erreur sur {url} : {e}")
        return None


def date_iso(texte):
    """'Publiée le 1 août 2026' -> '2026-08-01' (renvoie le texte tel quel si on ne comprend pas)"""
    m = re.search(r"(\d{1,2})\s+([a-zéû]+)\s+(\d{4})", (texte or "").lower())
    if not m or m.group(2) not in MOIS:
        return texte
    return f"{m.group(3)}-{MOIS[m.group(2)]:02d}-{int(m.group(1)):02d}"

def text_of(bloc, selector):
    """Texte d'un élément, ou None s'il n'existe pas."""
    el = bloc.select_one(selector)
    return el.get_text(strip=True) if el else None


def to_int(s):
    """'103 abonnés' -> 103"""
    m = re.search(r"\d+", s or "")
    return int(m.group()) if m else None

def get_stats(bloc):
    """Renvoie (nb_abonnes, nb_critiques) d'un bloc, que ce soit des <a> ou des <span>."""
    nb_abonnes = None
    nb_critiques = None
    for el in bloc.select("p.meta-content .item-profil"):
        texte = el.get_text(strip=True)
        if "abonné" in texte:
            nb_abonnes = to_int(texte)
        elif "critique" in texte:
            nb_critiques = to_int(texte)
    return nb_abonnes, nb_critiques


def other_page(url_base, pages_max=None, pause=2):
    critics = {}
    page = 1
    with tqdm(desc="Pages", unit="page", total=pages_max) as bar:
        while pages_max is None or page <= pages_max:
            url = url_base if page == 1 else f"{url_base}?page={page}"
            response = get_page(url)
            if response is None:
                break

            soup = BeautifulSoup(response.text, "html.parser")
            blocs = soup.select("div.review-card")
            if not blocs: 
                break

            nb_avant = len(critics) 
            for bloc in blocs:
                id_critique = bloc.get("id")        
                if not id_critique:
                    continue
                note = text_of(bloc, "span.stareval-note")
                date = text_of(bloc, "span.review-card-meta-date")
                nb_abonnes, nb_critiques = get_stats(bloc)
                critics[id_critique] = {
                    "id_allocine": id_critique,
                    "auteur": text_of(bloc, "div.meta-title"),
                    "note": float(note.replace(",", ".")) if note else None,
                    "date": date_iso(date),
                    "texte": text_of(bloc, "div.review-card-content"),
                    "nb_abonnes": nb_abonnes,
                    "nb_critiques": nb_critiques,
                }
            if len(critics) == nb_avant:                 
                break
            page += 1
            bar.update(1)
            time.sleep(pause)

    return critics

def sauvegarder_json(critics, dossier="collectes"):
    """Écrit les critiques dans un fichier JSON daté. Renvoie le chemin du fichier."""
    maintenant = datetime.now(timezone.utc)
    nom_fichier = f"avis_{maintenant:%Y%m%d_%H%M%S}.json"
    contenu = {
        "produit": PRODUIT,
        "collecte_le": maintenant.isoformat(),
        "nombre_avis": len(critics),
        "avis": list(critics.values()),  
    }
    os.makedirs(dossier, exist_ok=True)
    chemin = os.path.join(dossier, nom_fichier)
    with open(chemin, "w", encoding="utf-8") as f:
        json.dump(contenu, f, ensure_ascii=False, indent=2)
    print(f"Fichier écrit : {chemin}")
    return chemin


def envoyer_s3(chemin):
    """Envoie le fichier dans s3://BUCKET/raw/ (ce dépôt déclenche la Lambda)."""
    import boto3
    cle = f"raw/{os.path.basename(chemin)}"
    boto3.client("s3").upload_file(chemin, BUCKET, cle)
    print(f"Envoyé dans s3://{BUCKET}/{cle}")


def main():
    url = "https://www.allocine.fr/film/fichefilm-276608/critiques/spectateurs/"
    parser = argparse.ArgumentParser(description="Collecte des critiques spectateurs AlloCiné")
    parser.add_argument("--local", action="store_true",
                        help="écrit seulement le JSON en local, sans envoi vers S3")
    parser.add_argument("--pages", type=int, default=None,
                        help="nombre maximum de pages à parcourir (par défaut : toutes)")
    args = parser.parse_args()

    critics = other_page(url, pages_max=args.pages)
    print(f"{len(critics)} critiques récupérées")
    if not critics:
        return
    chemin = sauvegarder_json(critics)
    if not args.local:
        envoyer_s3(chemin)

if __name__ == "__main__":
    main()