"""
Colors de la interfície (i de les figures de la memòria), validats amb les
comprovacions de daltonisme, contrast i separació: 6 categories en gràfics de
barres, 2 en els de punts. El tema fosc té els seus propis tons, no una
inversió del clar.

El color segueix l'entitat, no la posició: cada dimensió de la taxonomia té
sempre el mateix color, encara que un filtre en tregui alguna.
"""

LIGHT = {
    "surface": "#ffffff",
    "text": "#0b0b0b",
    "muted": "#898781",
    "grid": "#e1e0d9",
    "axis": "#c3c2b7",
    "deemphasis": "#c3c2b7",
    "series": ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#6a4ce2", "#ee7fac"],
    "ordinal": ["#86b6ef", "#5598e7", "#2a78d6", "#1c5cab", "#104281"],
}

DARK = {
    "surface": "#0e1117",
    "text": "#f0efec",
    "muted": "#898781",
    "grid": "#2c2c2a",
    "axis": "#383835",
    "deemphasis": "#52514e",
    "series": ["#3987e5", "#d95926", "#199e70", "#c98500", "#9887ef", "#e24d8b"],
    "ordinal": ["#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95"],
}

# Ordre fix de les dimensions de la taxonomia v0.2 (T-69) i el seu nom en català, el de les figures de la memòria.
DIMENSIONS = ["Schema", "Instances", "Related Information", "Storage"]
DIMENSION_LABELS = {"Schema": "Esquema", "Instances": "Instàncies", "Related Information": "Informació relacionada",
                    "Storage": "Emmagatzematge"}
# Les categories de nivell 1 (l'antiga perspectiva), en l'ordre dels codis, amb el nom en català.
LEVEL_1 = {"C000": "Informació de context", "C100": "Informació de contingut", "C200": "Conjunt de columnes",
           "C300": "Característiques de les columnes", "C400": "Conjunt de files", "C500": "Valors de les dades",
           "C600": "Característiques de l'emmagatzematge", "C700": "Fragmentació"}


def current() -> dict:
    """
    :return: la paleta del tema actiu de Streamlit (clar si no se sap).
    """
    import streamlit as st

    theme = getattr(getattr(st.context, "theme", None), "type", None)
    return DARK if theme == "dark" else LIGHT


def dimension_scale(palette: dict) -> tuple[list[str], list[str]]:
    """
    :param palette: `LIGHT` o `DARK`.
    :return: `(noms en anglès, colors)` per a una escala de color per dimensió de la taxonomia.
    """
    return DIMENSIONS, palette["series"][:len(DIMENSIONS)]
