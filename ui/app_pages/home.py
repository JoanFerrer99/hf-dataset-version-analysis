"""Pàgina d'inici: les xifres clau, les diferències més freqüents i la descàrrega de les dades."""

import streamlit as st

import charts
import data
import downloads
import palette
import shell
from fmt import num, pct

target = shell.figure_cards(shell.figure_cards_data(data.key_figures(), num, pct))
if target:
    st.switch_page(shell.page(shell.open_target(target))["path"])

codes = data.top_codes()
if not codes.empty:
    st.subheader("Most common differences between versions")
    st.altair_chart(charts.code_bars(codes, palette.current()), width="stretch")
    st.caption("Schema and Instances differences come from this project's comparison engine; Related Information and "
               "Storage ones, from the MLEvol tool.")

st.subheader("Get the data")
downloads.buttons()
