"""
Gràfics de la interfície (Altair), amb les mateixes regles a tots: barres
primes (màxim 24 px) amb l'extrem arrodonit i el valor al costat, línies de
quadrícula fines, el color segons l'entitat i sempre amb llegenda, etiqueta o
taula al costat, de manera que el color no és mai l'única manera de llegir una
categoria.
"""

import altair as alt
import pandas as pd

import palette as palettes

BAR = 18  # gruix de les barres (px)
# Vega escriu totes les marques d'un eix amb el prefix de la més gran (el zero, "0k"): es formaten una per una.
SHORT_LABELS = "replace(format(datum.value, '~s'), 'G', 'B')"
SIZE_LABELS = "datum.value ? format(datum.value, '~s') + 'B' : '0'"
# L'eix del temps diu sempre l'any (p.e. "Apr 2025"), no només el mes.
DATE_AXIS = alt.Axis(format="%b %Y", labelOverlap="greedy")


def _axes(chart: alt.Chart, palette: dict) -> alt.Chart:
    """Eixos i quadrícula discrets, del color del text secundari."""
    # L'amplada s'ajusta al contenidor; l'alçada dels gràfics amb una fila per categoria surt de les files (alt.Step).
    # Ha d'anar al nivell de dalt de l'especificació: si no hi és, Streamlit hi posa "fit", que encabeix
    # tot el gràfic (llegenda i eixos inclosos) dins l'alçada i aixafa les files.
    return (chart
            .properties(autosize=alt.AutoSizeParams(type="fit-x", contains="padding"))
            .configure_axis(gridColor=palette["grid"], gridWidth=1, domainColor=palette["axis"],
                            tickColor=palette["axis"], labelColor=palette["muted"], titleColor=palette["muted"],
                            labelFontSize=12, titleFontSize=12)
            .configure_legend(labelColor=palette["text"], titleColor=palette["muted"], orient="top", labelLimit=0)
            .configure_view(stroke=None))


def _value_axis(values: pd.Series, title: str, unit: str, log: bool, ticks: int) -> alt.Y:
    """L'eix dels valors, des de zero; si és logarítmic, amb una marca a cada potència de 10."""
    axis = {"labelExpr": SIZE_LABELS if unit == "size" else SHORT_LABELS}
    if not log:
        return alt.Y("value:Q", title=title, axis=alt.Axis(tickCount=ticks, **axis), scale=alt.Scale(zero=True))
    top = float(values.max())
    step = 1 if top < 10**7 else 3  # amb valors molt grans, una marca cada mil
    powers = [0] + [10**n for n in range(0, len(str(int(top))), step)]
    return alt.Y("value:Q", title=title, axis=alt.Axis(values=powers, labelOverlap=False, **axis),
                 scale=alt.Scale(type="symlog", domain=[0, top * 2]))


def bars(df: pd.DataFrame, title: str, palette: dict, log: bool = False) -> alt.Chart:
    """
    Una barra horitzontal per categoria, en l'ordre de les files, amb el valor
    a l'extrem.

    :param df: `label`, `value` i `text` (el valor, formatat).
    :param title: què és el valor.
    :param log: escala logarítmica, perquè un grup molt gran no aixafi els altres.
    """
    top = max(float(df["value"].max()), 1e-9)
    scale = (alt.Scale(type="symlog", domainMin=0, domainMax=top * 3) if log
             else alt.Scale(domainMin=0, domainMax=top * 1.15))
    base = alt.Chart(df).encode(
        y=alt.Y("label:N", sort=list(df["label"]), title=None, axis=alt.Axis(labelLimit=300)),
        # El valor ja és a l'etiqueta: sense marques a l'eix, i amb lloc a la dreta per al text.
        x=alt.X("value:Q", title=f"{title} (logarithmic scale)" if log else title,
                axis=alt.Axis(labels=False, ticks=False, grid=False), scale=scale),
        tooltip=[alt.Tooltip("label:N", title="Group"), alt.Tooltip("text:N", title=title)],
    )
    marks = base.mark_bar(size=BAR, cornerRadiusEnd=4, color=palette["series"][0])
    labels = base.mark_text(align="left", dx=6, color=palette["text"]).encode(text="text:N")
    return _axes((marks + labels).properties(height=alt.Step(30)), palette)


def code_bars(df: pd.DataFrame, palette: dict) -> alt.Chart:
    """
    Una barra horitzontal per codi, del color de la seva dimensió de la taxonomia.

    :param df: `data.top_codes` (label, dimension, n_units).
    """
    domain, colors = palettes.dimension_scale(palette)
    present = [(d, c) for d, c in zip(domain, colors) if d in set(df["dimension"])]
    base = alt.Chart(df).encode(
        y=alt.Y("label:N", sort=list(df["label"]), title=None, axis=alt.Axis(labelLimit=300)),
        x=alt.X("n_units:Q", title="Pair-wise comparisons with the change",
                axis=alt.Axis(labels=False, ticks=False, grid=False)),
        tooltip=[alt.Tooltip("label:N", title="Change"), alt.Tooltip("dimension:N", title="Dimension"),
                 alt.Tooltip("n_units:Q", title="Pair-wise comparisons", format=",d")],
    )
    marks = base.mark_bar(size=BAR, cornerRadiusEnd=4).encode(color=alt.Color(
        "dimension:N", title="Dimension",
        scale=alt.Scale(domain=[d for d, _ in present], range=[c for _, c in present])))
    labels = base.mark_text(align="left", dx=6, color=palette["text"]).encode(text=alt.Text("n_units:Q", format=",d"))
    return _axes((marks + labels).properties(height=alt.Step(30)), palette)


def columns(df: pd.DataFrame, title: str, palette: dict) -> alt.Chart:
    """
    Una columna per trimestre.

    :param df: `data.star_by_quarter` (quarter, n).
    :param title: què es compta.
    """
    return _axes(alt.Chart(df).mark_bar(size=BAR, cornerRadiusEnd=4, color=palette["series"][0]).encode(
        x=alt.X("quarter:O", title=None, axis=alt.Axis(labelAngle=0, labelOverlap="greedy")),
        y=alt.Y("n:Q", title=title, axis=alt.Axis(format=",d", tickMinStep=1)),
        tooltip=[alt.Tooltip("quarter:O", title="Quarter"), alt.Tooltip("n:Q", title=title, format=",d")],
    ).properties(height=200), palette)


def points(df: pd.DataFrame, date_title: str, value_title: str, color_title: str, colors: list[str], palette: dict,
           unit: str = "count", joined: bool = False, log: bool = False) -> alt.Chart:
    """
    Un punt per fet al llarg del temps.

    :param df: `dataset_id`, `date`, `value`, `text` (el valor, formatat) i `color` (el text de la llegenda).
    :param colors: els valors possibles de `color`, en ordre: cada un té sempre el mateix color i forma.
    :param unit: unitat dels valors (`star.Measure.unit`).
    :param joined: uneix els punts d'un mateix dataset.
    :param log: escala logarítmica (amb el zero, per als valors molt diferents).
    """
    present = [c for c in colors if c in set(df["color"])]
    shapes = ["circle", "square", "triangle-up"]
    base = alt.Chart(df).encode(
        x=alt.X("date:T", title=date_title, scale=alt.Scale(padding=14), axis=DATE_AXIS),
        y=_value_axis(df["value"], value_title, unit, log, ticks=5),
    )
    marks = base.mark_point(filled=True, size=70, opacity=0.9, stroke=palette["surface"], strokeWidth=1).encode(
        color=alt.Color("color:N", title=color_title,
                        scale=alt.Scale(domain=present, range=[palette["series"][colors.index(p)] for p in present])),
        shape=alt.Shape("color:N", title=color_title,
                        scale=alt.Scale(domain=present, range=[shapes[colors.index(p)] for p in present])),
        tooltip=[alt.Tooltip("dataset_id:N", title="Dataset"), alt.Tooltip("date:T", title=date_title),
                 alt.Tooltip("text:N", title=value_title), alt.Tooltip("color:N", title=color_title)],
    )
    if joined:
        lines = base.mark_line(strokeWidth=1, color=palette["deemphasis"]).encode(detail="dataset_id:N")
        marks = lines + marks
    return _axes(marks.properties(height=280), palette)


def history(df: pd.DataFrame, value_title: str, unit: str, palette: dict) -> alt.Chart:
    """
    Una mesura al llarg de les versions d'un dataset: una línia amb un punt per versió.

    :param df: `version_label`, `date`, `value` i `text` (el valor, formatat).
    :param unit: unitat dels valors (`star.Measure.unit`).
    """
    base = alt.Chart(df).encode(
        x=alt.X("date:T", title=None, scale=alt.Scale(padding=14), axis=DATE_AXIS),
        y=_value_axis(df["value"], value_title, unit, log=False, ticks=4),
        tooltip=[alt.Tooltip("version_label:N", title="Version"), alt.Tooltip("date:T", title="Date"),
                 alt.Tooltip("text:N", title=value_title)],
    )
    return _axes((base.mark_line(strokeWidth=2, color=palette["series"][0])
                  + base.mark_point(filled=True, size=70, color=palette["series"][0], stroke=palette["surface"],
                                    strokeWidth=2)).properties(height=200), palette)
