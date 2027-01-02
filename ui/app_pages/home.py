"""Pàgina d'inici: el resum del projecte, les xifres clau, les diferències més freqüents i la descàrrega de les dades."""

import streamlit as st

import charts
import data
import downloads
import palette
import shell
from fmt import num, pct

TEXT_WIDTH = 820  # px: línies d'uns 110 caràcters, que es llegeixen bé

figures, codes = data.key_figures(), data.code_counts()
st.markdown(shell.abstract(figures, codes, num, pct), width=TEXT_WIDTH)
st.subheader("Main results")
target = shell.figure_cards(shell.figure_cards_data(figures, num, pct))
if target:
    st.switch_page(shell.page(shell.open_target(target))["path"])

st.subheader("What you can do here")
st.markdown(shell.GUIDE, width=TEXT_WIDTH)

if not codes.empty:
    st.subheader("Most common differences between versions")
    st.altair_chart(charts.code_bars(codes, palette.current()), width="stretch")
    absent = codes.loc[codes["n_units"] == 0, "code"].sort_values().tolist()
    if absent:
        listed = " and ".join(filter(None, [", ".join(absent[:-1]), absent[-1]]))
        st.caption(f"{listed} {'were' if len(absent) > 1 else 'was'} looked for and not found.")
    st.caption("Schema and Instances differences come from this project's comparison engine; Related Information and "
               "Storage ones, from the MLEvol tool.")

st.subheader("Get the data")
downloads.buttons()
