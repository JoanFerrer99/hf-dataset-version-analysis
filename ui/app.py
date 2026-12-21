"""
Interfície de consulta del magatzem (Fase 3), en quatre pàgines i en anglès.

La navegació nativa de Streamlit està amagada (`position="hidden"`): la fa la
barra de `shell.nav_bar`, un component HTML amb Tailwind que envia la pàgina
triada a Python. Sota, la capçalera de la pàgina.

Ús (des de l'arrel del repositori):
  streamlit run ui/app.py                                              # totes les execucions
  WAREHOUSE_PATH=data/warehouse/run_1.duckdb streamlit run ui/app.py  # una de sola
"""

import streamlit as st

import data
import shell

st.set_page_config(page_title=shell.BRAND, page_icon=":material/query_stats:", layout="wide")

if not data.warehouse_exists():
    st.error(f"There is no warehouse at `{data.warehouse_path()}`. Build it with "
             "`python src/build_warehouse.py --rebuild`, or load one run with `--run-dir data/run_<id>`.")
    st.stop()

pages = {entry["title"]: st.Page(entry["path"], title=entry["title"], default=i == 0)
         for i, entry in enumerate(shell.PAGES)}
current = st.navigation(list(pages.values()), position="hidden")

run = data.run_info()
source = f"{run['n_runs']} runs" if run["n_runs"] > 1 else run["run_id"]
if len(run["by_origin"]) > 1:
    source += " (" + ", ".join(f"{n} by {origin}" for origin, n in run["by_origin"].items()) + ")"
badge = f"{source} · updated {run['run_date']:%d %b %Y}" if run["run_date"] is not None else source
clicked = shell.nav_bar(shell.PAGES, current.title, badge)
if clicked and clicked in pages:
    st.switch_page(pages[clicked])

entry = shell.page(current.title)
shell.page_header(entry["eyebrow"], entry["title"], entry["subtitle"])
current.run()
