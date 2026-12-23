"""
L'estructura comuna de la interfície: la barra de navegació, la capçalera de
cada pàgina i les targetes de xifres. Són components HTML (`ui/components/*.js`)
amb Tailwind (`ui/static/tailwind.css`), que envien els clics a Python amb
`st.components.v2` (CCv2): sense iframes ni dependències noves. Cada component
viu dins d'un shadow root, de manera que el seu CSS no toca els elements natius
de Streamlit.

Les funcions `*_data` construeixen el que rep cada component; són pures, i es
poden provar sense navegador.
"""

import os

import streamlit as st

HERE = os.path.dirname(os.path.abspath(__file__))
BRAND = "How Hugging Face datasets change"

# Les pàgines, en l'ordre de la navegació: el títol és també l'identificador. La carpeta és
# app_pages/ i no pages/: Streamlit tracta pages/ com una aplicació antiga de diverses pàgines, i un
# enllaç directe (p.e. /versions) obriria la pàgina sola, sense app.py (ni navegació ni capçalera).
PAGES = [
    {"path": "app_pages/home.py", "title": "Home", "eyebrow": "Overview",
     "subtitle": "How do tabular datasets on Hugging Face change from one version to the next?"},
    {"path": "app_pages/datasets.py", "title": "Datasets", "eyebrow": "Star schema: datasets",
     "subtitle": "Every sampled dataset: its measures, over time and by any dimension."},
    {"path": "app_pages/versions.py", "title": "Versions", "eyebrow": "Star schema: versions",
     "subtitle": "Every version of the eligible datasets: its measures, over time and by any dimension."},
    {"path": "app_pages/explorer.py", "title": "Explorer", "eyebrow": "Dataset detail",
     "subtitle": "Find a dataset and see its versions, its comparisons and their differences."},
]


def page(title: str) -> dict:
    """
    :param title: títol (identificador) de la pàgina.
    :return: la seva entrada a `PAGES`.
    :raises KeyError: si no és cap pàgina.
    """
    for entry in PAGES:
        if entry["title"] == title:
            return entry
    raise KeyError(title)


def _read(*parts: str) -> str:
    with open(os.path.join(HERE, *parts), encoding="utf-8") as f:
        return f.read()


# El CSS compilat és d'una sola línia: amb un comentari a sobre, CCv2 el llegeix
# com a CSS i no com la ruta d'un fitxer.
_TAILWIND = "/* Tailwind compilat: ui/static/tailwind.css */\n" + _read("static", "tailwind.css") + "\n"
_ROOT = "<div data-root></div>"

_NAV = st.components.v2.component("hf_nav", html=_ROOT, css=_TAILWIND, js=_read("components", "nav.js"))
_HEADER = st.components.v2.component("hf_header", html=_ROOT, css=_TAILWIND, js=_read("components", "header.js"))
_CARDS = st.components.v2.component("hf_cards", html=_ROOT, css=_TAILWIND, js=_read("components", "cards.js"))


def nav_data(pages: list[dict], active: str, badge: str) -> dict:
    """
    :param pages: `PAGES` (el títol fa d'identificador).
    :param active: títol de la pàgina oberta.
    :param badge: text petit sota la marca (p.e. les execucions i la data).
    :return: el que rep la barra de navegació.
    """
    return {"brand": BRAND, "badge": badge, "active": active,
            "pages": [{"id": page["title"], "title": page["title"]} for page in pages]}


def nav_bar(pages: list[dict], active: str, badge: str, key: str = "shell_nav") -> str | None:
    """
    Dibuixa la barra de navegació.

    :return: títol de la pàgina on s'ha fet clic en aquesta execució, o `None`.
    """
    result = _NAV(data=nav_data(pages, active, badge), key=key, on_page_change=lambda: None)
    return result.page


def page_header(eyebrow: str, title: str, subtitle: str, key: str = "shell_header") -> None:
    """Dibuixa la capçalera de la pàgina: la secció, el títol i una frase."""
    _HEADER(data={"eyebrow": eyebrow, "title": title, "subtitle": subtitle}, key=key)


def figure_cards_data(figures: dict, num, pct) -> list[dict]:
    """
    Les targetes de la pàgina d'inici.

    :param figures: `data.key_figures()`.
    :param num: funció de format dels números (`fmt.num`).
    :param pct: funció de format dels percentatges (`fmt.pct`).
    :return: una targeta per xifra, amb on porta (`target`: la pàgina i, després de `:`, els filtres que
        s'hi trien; vegeu `PRESETS`).
    """
    changed = "No comparison yet"
    if figures["compared"]:
        changed = (f"{pct(figures['changed_share'], 0)} of the comparisons made (95% CI "
                   f"{pct(figures['changed_low'], 0)} to {pct(figures['changed_high'], 0)})")
    return [
        {"label": "Datasets sampled", "value": num(figures["sampled"]), "hint": "Uniform random samples of the Hub",
         "target": "Datasets", "action": "See datasets"},
        {"label": "Eligible datasets", "value": num(figures["eligible"]),
         "hint": f"{pct(figures['eligible_share'])} have two or more versions whose tabular data changes (95% CI "
                 f"{pct(figures['eligible_low'])} to {pct(figures['eligible_high'])})",
         "target": "Explorer", "action": "Explore datasets"},
        {"label": "Versions", "value": num(figures["versions"]),
         "hint": f"{num(figures['compared'])} of {num(figures['units'])} pairs could be compared",
         "target": "Versions:all", "action": "See versions"},
        {"label": "Pair-wise comparisons with differences", "value": num(figures["changed"]), "hint": changed,
         "target": "Versions:changed", "action": "See versions with differences"},
    ]


# Els filtres que porta cada enllaç de les targetes (clau de `st.session_state` -> valors). "Versions with
# differences" són les versions amb diferències d'una comparació feta: tantes com comparacions amb diferències.
PRESETS = {
    "all": {"filter_versions_differences_status": [], "filter_versions_comparison_made": []},
    "changed": {"filter_versions_differences_status": ["changed"], "filter_versions_comparison_made": ["made"]},
}


def open_target(target: str) -> str:
    """
    Tria els filtres d'un enllaç de les targetes.

    :param target: el `target` d'una targeta (p.e. `Versions:changed`).
    :return: el títol de la pàgina on porta.
    """
    title, _, preset = target.partition(":")
    for key, value in PRESETS.get(preset, {}).items():
        st.session_state[key] = value
    return title


def figure_cards(cards: list[dict], key: str = "shell_cards") -> str | None:
    """
    Dibuixa les targetes de xifres.

    :return: la pàgina del botó on s'ha fet clic en aquesta execució, o `None`.
    """
    result = _CARDS(data={"cards": cards}, key=key, on_open_change=lambda: None)
    return result.open
