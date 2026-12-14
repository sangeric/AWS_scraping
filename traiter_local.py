"""Simule AWS en local : copie une collecte dans data/raw/ puis lance la même
logique que la Lambda, qui écrit dans data/processed/.

    python traiter_local.py collectes/avis_XXXX.json [--nom copie.json]
Puis : $env:DATA_DIR="data"; streamlit run dashboard.py
"""
import argparse
import os

import lambda_function as lf


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("fichier", help="collecte JSON produite par main.py")
    parser.add_argument("--nom", help="nom sous lequel déposer le fichier dans raw/ (défaut : le même)")
    parser.add_argument("--dossier", default="data", help="dossier qui joue le rôle du bucket")
    args = parser.parse_args()

    stockage = lf.StockageLocal(args.dossier)
    cle = f"raw/{args.nom or os.path.basename(args.fichier)}"
    with open(args.fichier, "rb") as f:
        stockage.ecrire(cle, f.read())
    lf.traiter_fichier(stockage, cle)


if __name__ == "__main__":
    main()
