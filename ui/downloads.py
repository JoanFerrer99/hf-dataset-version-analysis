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
from fmt import file_size

DUCKDB, CSVS = "hf_star_schema.duckdb", ("versions.csv", "datasets.csv")
FILES = {"DuckDB file": f"data/{DUCKDB}", "CSV files": "data/hf_star_schema_csv.zip"}
SIZES = os.path.join(data.REPO_ROOT, "web", "data", "sizes.json")  # nom del fitxer -> bytes (`src/export_star.py`)


def file_sizes() -> dict[str, int]:
    """
    :return: els bytes de cada fitxer publicat, els CSV un cop extrets; buit si no se sap.
    """
    if not os.path.exists(SIZES):
        return {}
    with open(SIZES, encoding="utf-8") as f:
        return json.load(f)


def labels(sizes: dict[str, int]) -> dict[str, str]:
    """
    :param sizes: `file_sizes()`.
    :return: el text de cada botó (clau de `FILES`): el zip hi diu el que ocupa un cop extret (T-78).
    """
    texts = dict.fromkeys(FILES, "")
    if DUCKDB in sizes:
        texts["DuckDB file"] = f" ({file_size(sizes[DUCKDB])})"
    if all(name in sizes for name in CSVS):
        texts["CSV files"] = f" ({file_size(sum(sizes[name] for name in CSVS))} unzipped)"
    return {name: name + text for name, text in texts.items()}


def is_published() -> bool:
    """
    :return: si la interfície s'executa al navegador.
    """
    return sys.platform == "emscripten"


def buttons() -> None:
    """Dibuixa els botons de descàrrega."""
    sizes = file_sizes()
    csvs = " and ".join(f"`{name}`" + (f" ({file_size(sizes[name])})" if name in sizes else "") for name in CSVS)
    st.markdown("**DuckDB file:** the full star schema (the two fact tables, their dimensions and the analysis "
                f"marts). **CSV files:** a zip with one flat table per star, {csvs}, with every attribute of its "
                "dimensions.")
    with st.container(horizontal=True):
        if is_published():
            for name, label in labels(sizes).items():
                st.link_button(label, FILES[name], icon=":material/download:")
        else:
            path = data.warehouse_path()
            st.download_button(f"DuckDB file ({file_size(os.path.getsize(path))})", data=lambda: open(path, "rb"),
                               file_name=os.path.basename(path), icon=":material/download:")
