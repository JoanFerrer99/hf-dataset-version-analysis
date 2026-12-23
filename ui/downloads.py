"""
La descàrrega de les dades (l'esquema en estrella). A la versió publicada, que
s'executa al navegador (stlite), els fitxers són al mateix lloc web; en local,
es dona el fitxer del magatzem.
"""

import json
import os
import sys

import streamlit as st

import data
from fmt import size

FILES = {"DuckDB file": "data/hf_star_schema.duckdb", "CSV files (zip)": "data/hf_star_schema_csv.zip"}
SIZES = os.path.join(data.REPO_ROOT, "web", "data", "sizes.json")  # nom del fitxer -> bytes (`src/export_star.py`)


def file_sizes() -> dict[str, int]:
    """
    :return: els bytes de cada fitxer publicat; buit si no se sap.
    """
    if not os.path.exists(SIZES):
        return {}
    with open(SIZES, encoding="utf-8") as f:
        return json.load(f)


def _label(name: str, n_bytes: int | None) -> str:
    return f"{name} ({size(n_bytes)})" if n_bytes else name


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
            sizes = file_sizes()
            for name, path in FILES.items():
                st.link_button(_label(name, sizes.get(os.path.basename(path))), path, icon=":material/download:")
        else:
            st.download_button(_label("DuckDB file", os.path.getsize(data.warehouse_path())), data=lambda: open(data.warehouse_path(), "rb"),
                               file_name=os.path.basename(data.warehouse_path()), icon=":material/download:")
