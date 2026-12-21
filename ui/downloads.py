"""
La descàrrega de les dades (l'esquema en estrella). A la versió publicada, que
s'executa al navegador (stlite), els fitxers són al mateix lloc web; en local,
es dona el fitxer del magatzem.
"""

import os
import sys

import streamlit as st

import data

FILES = {"DuckDB file": "data/hf_star_schema.duckdb", "CSV files (zip)": "data/hf_star_schema_csv.zip"}


def is_published() -> bool:
    """
    :return: si la interfície s'executa al navegador.
    """
    return sys.platform == "emscripten"


def buttons() -> None:
    """Dibuixa els botons de descàrrega."""
    st.markdown("**DuckDB file:** the full star schema (the two fact tables, their dimensions and the analysis "
                "marts). **CSV files:** one flat table per star, `versions.csv` and `datasets.csv`, with every "
                "attribute of its dimensions.")
    with st.container(horizontal=True):
        if is_published():
            for label, path in FILES.items():
                st.link_button(label, path, icon=":material/download:")
        else:
            st.download_button("DuckDB file", data=lambda: open(data.warehouse_path(), "rb"),
                               file_name=os.path.basename(data.warehouse_path()), icon=":material/download:")
