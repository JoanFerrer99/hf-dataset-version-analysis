"""Pàgina Versions: l'estrella de les versions (`fact_version`), amb un filtre per dimensió."""

import streamlit as st

import star
import star_view

# Només aquí: a Datasets ho diu el "?" del tipus de versió (T-78).
with st.expander("How versions are found", icon=":material/help:"):
    st.markdown(star.HOW_VERSIONS)
star_view.page(star.VERSIONS)
