"""Tests locaux de la Lambda (sans AWS). Lancer : python -m unittest discover tests"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import lambda_function as lf  # noqa: E402


def avis(i, note=4.0, texte="Super film"):
    return {"id_allocine": f"review_{i}", "auteur": f"Auteur {i}", "note": note,
            "date": "2026-08-01", "texte": texte, "nb_abonnes": 1, "nb_critiques": 2}


def collecte(liste):
    return json.dumps({"produit": "Film test", "nombre_avis": len(liste), "avis": liste}).encode("utf-8")


class TestLambda(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.mkdtemp()
        self.stockage = lf.StockageLocal(self.dossier)

    def tearDown(self):
        shutil.rmtree(self.dossier)

    def deposer(self, nom, contenu):
        cle = f"raw/{nom}"
        self.stockage.ecrire(cle, contenu)
        with contextlib.redirect_stdout(io.StringIO()) as sortie:
            log = lf.traiter_fichier(self.stockage, cle)
        return log, sortie.getvalue()

    def resultats(self):
        return json.loads(self.stockage.lire(lf.FICHIER_RESULTATS))

    def test_nettoyage_espaces_et_avis_invalides(self):
        propres, ecartes = lf.nettoyer_avis([
            avis(1, texte="  Très   bon\n film  "),
            {"auteur": "sans id", "note": 3.0},
            avis(2, note=None),
            avis(3, note=7),
            avis(4, note="4"),
        ])
        self.assertEqual(ecartes, 4)
        self.assertEqual(len(propres), 1)
        self.assertEqual(propres[0]["texte"], "Très bon film")

    def test_premiere_collecte(self):
        log, _ = self.deposer("a.json", collecte([avis(1, 5.0), avis(2, 3.0), avis(2, 3.0)]))
        self.assertEqual(log["avis_lus"], 3)
        self.assertEqual(log["nouveaux_avis"], 2)      # doublon dans le même fichier
        self.assertEqual(log["erreurs"], [])
        r = self.resultats()
        self.assertEqual(r["total_avis_uniques"], 2)
        self.assertEqual(r["note_moyenne"], 4.0)
        self.assertEqual(r["repartition_notes"], {"3.0": 1, "5.0": 1})

    def test_copie_du_meme_fichier_sous_un_autre_nom(self):
        contenu = collecte([avis(1, 5.0), avis(2, 2.0), avis(3, 4.0)])
        self.deposer("avis_1.json", contenu)
        avant = self.resultats()
        log, _ = self.deposer("copie_avis_1.json", contenu)
        self.assertEqual(log["avis_lus"], 3)
        self.assertEqual(log["nouveaux_avis"], 0)
        self.assertEqual(self.resultats(), avant)

    def test_nouvelle_collecte_ajoute_seulement_les_nouveaux(self):
        self.deposer("j1.json", collecte([avis(1, 5.0), avis(2, 5.0)]))
        log, _ = self.deposer("j2.json", collecte([avis(2, 5.0), avis(3, 2.0)]))
        self.assertEqual(log["nouveaux_avis"], 1)
        self.assertEqual(self.resultats()["total_avis_uniques"], 3)
        self.assertEqual(self.resultats()["note_moyenne"], 4.0)

    def test_log_ecrit_une_ligne_json(self):
        _, sortie = self.deposer("a.json", collecte([avis(1)]))
        ligne = json.loads(sortie.strip())
        for champ in ("fichier", "avis_lus", "nouveaux_avis", "erreurs"):
            self.assertIn(champ, ligne)

    def test_fichier_invalide_journalise_une_erreur(self):
        log, _ = self.deposer("casse.json", b"ceci n'est pas du json")
        self.assertEqual(len(log["erreurs"]), 1)
        self.assertIsNone(self.stockage.lire(lf.FICHIER_RESULTATS))

    def test_lambda_handler_evenement_s3(self):
        self.stockage.ecrire("raw/avis%20test.json", b"")  # nom brut, ne doit pas etre lu
        self.stockage.ecrire("raw/avis test.json", collecte([avis(1), avis(2)]))
        ancien = lf._stockage_pour
        lf._stockage_pour = lambda bucket: self.stockage
        try:
            evenement = {"Records": [
                {"s3": {"bucket": {"name": "b"}, "object": {"key": "raw/avis+test.json"}}},
                {"s3": {"bucket": {"name": "b"}, "object": {"key": "processed/resultats.json"}}},
            ]}
            with contextlib.redirect_stdout(io.StringIO()):
                reponse = lf.lambda_handler(evenement, None)
        finally:
            lf._stockage_pour = ancien
        self.assertEqual(len(reponse["fichiers_traites"]), 1)
        self.assertEqual(reponse["fichiers_traites"][0]["nouveaux_avis"], 2)


if __name__ == "__main__":
    unittest.main()
