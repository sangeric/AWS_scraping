"""Tableau de bord : lit les résultats calculés par la Lambda dans processed/.

Sur AWS (EC2) :   $env:BUCKET="mon-bucket"; streamlit run dashboard.py
En local (test) : $env:DATA_DIR="data";     streamlit run dashboard.py
"""
import json
import os

import pandas as pd
import streamlit as st

BUCKET = os.environ.get("BUCKET", "avis-projet-groupe-XX")
DATA_DIR = os.environ.get("DATA_DIR")       # si défini : lecture dans un dossier local


@st.cache_data(ttl=30)                      # relit processed/ au plus toutes les 30 s
def lire(cle):
    if DATA_DIR:
        chemin = os.path.join(DATA_DIR, cle)
        if not os.path.exists(chemin):
            return None
        with open(chemin, encoding="utf-8") as f:
            return json.load(f)
    import boto3
    s3 = boto3.client("s3")
    try:
        return json.loads(s3.get_object(Bucket=BUCKET, Key=cle)["Body"].read())
    except s3.exceptions.NoSuchKey:
        return None


st.set_page_config(page_title="Analyse d'avis", layout="wide")
st.title("Analyse des avis consommateurs")
st.caption(f"Source : {'dossier local ' + DATA_DIR if DATA_DIR else 's3://' + BUCKET}/processed/")

resultats = lire("processed/resultats.json")
if not resultats:
    st.warning("Aucun résultat dans processed/ pour l'instant : lancez une collecte.")
    st.stop()

if resultats.get("produit"):
    st.subheader(resultats["produit"])

c1, c2, c3 = st.columns(3)
c1.metric("Avis uniques", resultats["total_avis_uniques"])
c2.metric("Note moyenne", f"{resultats['note_moyenne']} / 5")
c3.metric("Avis satisfaits (note ≥ 4)", f"{resultats['pourcentage_satisfaits']} %")

st.markdown("#### Répartition des notes")
repartition = pd.DataFrame(
    {"Nombre avis": list(resultats["repartition_notes"].values())},
    index=pd.Index(list(resultats["repartition_notes"].keys()), name="Note"),
)
st.bar_chart(repartition)

avis = lire("processed/avis_uniques.json")
if avis:
    st.markdown("#### Derniers avis")
    df = pd.DataFrame(avis)[["date", "auteur", "note", "texte"]]
    st.dataframe(df.sort_values("date", ascending=False).head(50),
                 use_container_width=True, hide_index=True)

if st.button("Rafraîchir"):
    st.cache_data.clear()
    st.rerun()
