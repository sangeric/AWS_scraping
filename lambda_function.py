"""Lambda déclenchée par chaque dépôt de fichier sous raw/ dans S3.

Elle nettoie les avis, élimine les doublons entre les collectes et calcule
les résultats (nombre d'avis uniques, note moyenne...) qu'elle écrit sous processed/.
Pour chaque fichier traité, elle écrit une ligne de log JSON (visible dans CloudWatch).
"""
import json
import os
import re
import urllib.parse

FICHIER_UNIQUES = "processed/avis_uniques.json"     # tous les avis déjà vus (mémoire entre collectes)
FICHIER_RESULTATS = "processed/resultats.json"      # ce que lit le tableau de bord


# ---------- Stockage : S3 en production, dossier local pour les tests ----------

class StockageS3:
    def __init__(self, bucket):
        import boto3
        self.bucket = bucket
        self.s3 = boto3.client("s3")

    def lire(self, cle):
        """Contenu de l'objet, ou None s'il n'existe pas."""
        try:
            return self.s3.get_object(Bucket=self.bucket, Key=cle)["Body"].read()
        except self.s3.exceptions.NoSuchKey:
            return None

    def ecrire(self, cle, contenu):
        self.s3.put_object(Bucket=self.bucket, Key=cle, Body=contenu,
                           ContentType="application/json")


class StockageLocal:
    """Même interface que StockageS3, mais dans un dossier du disque."""
    def __init__(self, dossier):
        self.dossier = dossier

    def lire(self, cle):
        chemin = os.path.join(self.dossier, cle)
        if not os.path.exists(chemin):
            return None
        with open(chemin, "rb") as f:
            return f.read()

    def ecrire(self, cle, contenu):
        chemin = os.path.join(self.dossier, cle)
        os.makedirs(os.path.dirname(chemin), exist_ok=True)
        with open(chemin, "wb") as f:
            f.write(contenu if isinstance(contenu, bytes) else contenu.encode("utf-8"))


# ---------- Traitement ----------

def _propre(texte):
    """Enlève les espaces en trop (début, fin, et multiples à l'intérieur)."""
    if not isinstance(texte, str):
        return None
    texte = re.sub(r"\s+", " ", texte).strip()
    return texte or None


def nettoyer_avis(avis_bruts):
    """Renvoie (avis_propres, nb_ecartes). Un avis est écarté s'il n'a pas
    d'identifiant ou si sa note n'est pas un nombre entre 0 et 5."""
    propres, ecartes = [], 0
    for avis in avis_bruts:
        if not isinstance(avis, dict):
            ecartes += 1
            continue
        identifiant = _propre(str(avis.get("id_allocine") or ""))
        note = avis.get("note")
        if not identifiant or isinstance(note, bool) or not isinstance(note, (int, float)) \
                or not 0 <= note <= 5:
            ecartes += 1
            continue
        propres.append({
            "id_allocine": identifiant,
            "auteur": _propre(avis.get("auteur")),
            "note": float(note),
            "date": _propre(avis.get("date")),
            "texte": _propre(avis.get("texte")),
            "nb_abonnes": avis.get("nb_abonnes"),
            "nb_critiques": avis.get("nb_critiques"),
        })
    return propres, ecartes


def fusionner(uniques, avis_propres):
    """Ajoute dans `uniques` (dict id -> avis) les avis jamais vus. Renvoie le nombre ajouté."""
    nouveaux = 0
    for avis in avis_propres:
        if avis["id_allocine"] not in uniques:
            uniques[avis["id_allocine"]] = avis
            nouveaux += 1
    return nouveaux


def calculer_resultats(uniques, produit=None):
    notes = [a["note"] for a in uniques.values()]
    repartition = {}
    for n in sorted(notes):
        repartition[str(n)] = repartition.get(str(n), 0) + 1
    total = len(notes)
    return {
        "produit": produit,
        "total_avis_uniques": total,
        "note_moyenne": round(sum(notes) / total, 2) if total else None,
        "pourcentage_satisfaits": round(100 * sum(n >= 4 for n in notes) / total, 1) if total else None,
        "repartition_notes": repartition,
    }


def traiter_fichier(stockage, cle):
    """Traite un fichier déposé sous raw/. Renvoie la ligne de log (dict) et l'affiche."""
    log = {"fichier": cle, "avis_lus": 0, "nouveaux_avis": 0, "avis_ecartes": 0, "erreurs": []}
    try:
        donnees = json.loads(stockage.lire(cle))
        avis_bruts = donnees["avis"] if isinstance(donnees, dict) else donnees
        log["avis_lus"] = len(avis_bruts)

        propres, log["avis_ecartes"] = nettoyer_avis(avis_bruts)

        deja = stockage.lire(FICHIER_UNIQUES)
        uniques = {a["id_allocine"]: a for a in json.loads(deja)} if deja else {}
        log["nouveaux_avis"] = fusionner(uniques, propres)

        ancien = stockage.lire(FICHIER_RESULTATS)
        produit = (donnees.get("produit") if isinstance(donnees, dict) else None) \
            or (json.loads(ancien).get("produit") if ancien else None)
        resultats = calculer_resultats(uniques, produit)

        stockage.ecrire(FICHIER_UNIQUES,
                        json.dumps(list(uniques.values()), ensure_ascii=False).encode("utf-8"))
        stockage.ecrire(FICHIER_RESULTATS,
                        json.dumps(resultats, ensure_ascii=False, indent=2).encode("utf-8"))
        log["total_avis_uniques"] = resultats["total_avis_uniques"]
    except Exception as e:  # on journalise l'erreur au lieu de planter
        log["erreurs"].append(f"{type(e).__name__}: {e}")

    print(json.dumps(log, ensure_ascii=False))   # print -> CloudWatch Logs
    return log


def _stockage_pour(bucket):
    return StockageS3(bucket)


def lambda_handler(event, context):
    """Point d'entrée AWS : un événement S3 peut contenir plusieurs fichiers."""
    logs = []
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        cle = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
        if not cle.startswith("raw/") or not cle.endswith(".json"):
            continue
        logs.append(traiter_fichier(_stockage_pour(bucket), cle))
    return {"fichiers_traites": logs}
