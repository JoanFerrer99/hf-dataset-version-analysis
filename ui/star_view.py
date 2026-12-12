"""
Les peces de les pàgines Versions i Datasets, les mateixes per a les dues
estrelles: els filtres (un per dimensió), la taula de fets, els gràfics
temporals i els gràfics per dimensió. Què hi surt ho diu el model (`star.py`).
"""

import streamlit as st

import charts
import data
import palette
from fmt import measure as format_measure
from fmt import num, table
from star import Dimension, Star

PILLS = 6  # fins a quants valors es veuen tots; si n'hi ha més, en una llista desplegable


def _key(star: Star, attribute: str) -> str:
    return f"filter_{star.key}_{attribute}"


def current(star: Star) -> dict:
    """
    :param star: l'estrella.
    :return: els filtres triats ara: clau de l'atribut -> valors (o el text que es cerca).
    """
    chosen = {key: st.session_state.get(_key(star, key)) for key in star.attributes}
    return {key: value if isinstance(value, str) else tuple(value) for key, value in chosen.items() if value}


def _clear(star: Star) -> None:
    for key, attribute in star.attributes.items():
        st.session_state[_key(star, key)] = "" if attribute.kind == "text" else []


def _dimension_filter(star: Star, dimension: Dimension, selection: dict) -> None:
    """El filtre d'una dimensió: un botó que obre els seus atributs, i que diu quants n'hi ha de triats."""
    active = sum(a.key in selection for a in dimension.attributes)
    label = f"{dimension.label} · {active}" if active else dimension.label
    with st.popover(label, icon=dimension.icon, type="primary" if active else "secondary",
                    key=f"popover_{star.key}_{dimension.label}"):
        for attribute in dimension.attributes:
            key = _key(star, attribute.key)
            if attribute.kind == "text":
                st.text_input(attribute.label, key=key, placeholder="Contains…", persist_state="session")
                continue
            options = data.star_options(star, attribute.key)
            if len(options) <= PILLS:
                st.pills(attribute.label, options, selection_mode="multi", format_func=attribute.text, key=key,
                         persist_state="session")
            else:
                st.multiselect(attribute.label, options, format_func=attribute.text, key=key, placeholder="All",
                               persist_state="session")


def filters(star: Star) -> dict:
    """
    Dibuixa els filtres: un per dimensió. Els atributs triats es combinen amb
    `and`; els valors d'un mateix atribut, amb `or`.

    :param star: l'estrella.
    :return: els filtres triats (`current`).
    """
    selection = current(star)
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        for dimension in star.dimensions:
            _dimension_filter(star, dimension, selection)
        if selection:
            st.button("Clear all", icon=":material/close:", type="tertiary", on_click=_clear, args=(star,),
                      key=f"clear_{star.key}")
    total, found = data.star_count(star, {}), data.star_count(star, selection)
    if selection:
        parts = []
        for key, value in selection.items():
            attribute = star.attributes[key]
            values = f"contains “{value}”" if attribute.kind == "text" else " or ".join(map(attribute.text, value))
            parts.append(f"**{attribute.label}** {values}")
        st.caption(f"{num(found)} of {num(total)} {star.noun}: " + " :blue[AND] ".join(parts))
    else:
        st.caption(f"All {num(total)} {star.noun}. Pick values in one or more dimensions; they combine with AND.")
    return selection


def fact_table(star: Star, selection: dict) -> None:
    """Dibuixa la taula de fets, agregada: les mesures que es poden sumar i, a sota, la mitjana de les grans."""
    values = data.star_measures(star, selection)
    for agg, title in (("sum", "Totals"), ("avg", "Averages")):
        st.markdown(f"**{title}**")
        measures = [m for m in star.measures if m.agg == agg]
        with st.container(horizontal=True):
            if agg == "sum":
                st.metric(star.noun.capitalize(), num(data.star_count(star, selection)), border=True)
            for m in measures:
                found = values[m.key]
                help_ = f"From {num(found['n'])} {star.noun} with a value."
                if agg == "avg":
                    help_ += f" Median: {format_measure(found['median'], m.unit)}."
                st.metric(m.label, format_measure(found["value"], m.unit), border=True, help=help_)


def over_time(star: Star, selection: dict) -> None:
    """
    Dibuixa els gràfics temporals: quantes files hi ha per trimestre i, per a cada mesura triada (per
    defecte, les files i les columnes), un punt per fet.
    """
    date = next(iter(star.dates))
    labels = {m.key: m.label for m in star.measures}
    with st.container(horizontal=True, gap="large"):
        if len(star.dates) > 1:
            date = st.segmented_control("Date", list(star.dates), format_func=star.dates.get, default=date,
                                        required=True, key=f"date_{star.key}", persist_state="session")
        measures = st.pills("Measures", list(labels), format_func=labels.get, selection_mode="multi",
                            default=star.over_time, key=f"over_time_{star.key}", persist_state="session")
    colors = palette.current()
    title = star.dates[date]
    attribute = star.attributes[star.color]
    quarters = data.star_by_quarter(star, selection, date)
    if quarters.empty:
        st.info(f"No {star.noun} with a known date for these filters.")
        return
    with st.container(border=True):
        st.markdown(f"**{star.noun.capitalize()} per quarter** ({title.lower()})")
        st.altair_chart(charts.columns(quarters, star.noun.capitalize(), colors), width="stretch")
        st.caption(f"{num(quarters['n'].sum())} of {num(data.star_count(star, selection))} {star.noun} have a known "
                   "date.")
    grid = []
    for i, key in enumerate(measures):
        if i % 2 == 0:
            grid = st.columns(2)
        m = star.measure(key)
        df = data.star_points(star, selection, date, key)
        with grid[i % 2], st.container(border=True, height="stretch"):
            st.markdown(f"**{m.label} over time**")
            if df.empty:
                st.info(f"No {star.noun} with this measure for these filters.")
                continue
            log = bool(df["value"].max() > 1000)
            df = df.assign(color=df["color"].map(attribute.text), text=[format_measure(v, m.unit) for v in df["value"]])
            st.altair_chart(charts.points(df, title, f"{m.label} (days)" if m.unit == "days" else m.label,
                                          attribute.label, list(attribute.labels.values()), colors, m.unit,
                                          joined=date == "commit_at", log=log), width="stretch")
            notes = [f"{num(len(df))} {star.noun} with a known value"] + ["logarithmic scale"] * log
            if date == "commit_at":
                notes.append("a line joins the versions of a dataset")
            st.caption("; ".join(notes) + ".")


@st.fragment
def by_dimension(star: Star, selection: dict) -> None:
    """Dibuixa una mesura segons qualsevol atribut de qualsevol dimensió, i la taula amb totes les mesures."""
    grouped = {f"{d.label}: {a.label}" if len(d.attributes) > 1 else d.label: a
               for d in star.dimensions for a in d.attributes}
    measures = {f"Number of {star.noun}": None, **{m.title: m for m in star.measures}}
    with st.container(horizontal=True):
        dimension = st.selectbox("Group by", list(grouped), index=1, key=f"group_{star.key}", persist_state="session")
        chosen = st.selectbox("Measure", list(measures), key=f"measure_{star.key}", persist_state="session")
    attribute, m = grouped[dimension], measures[chosen]
    df = data.star_groups(star, selection, attribute.key)
    if df.empty:
        st.info("Nothing to show for these filters.")
        return
    df = df.assign(label=df["value"].map(attribute.text))
    column, unit = (m.key, m.unit) if m else ("n_rows_in_group", "count")
    drawn = df.dropna(subset=[column])
    if drawn.empty:
        st.info("This measure has no value in any group.")
    else:
        bars = drawn[["label"]].assign(value=drawn[column], text=[format_measure(v, unit) for v in drawn[column]])
        st.altair_chart(charts.bars(bars, chosen, palette.current()), width="stretch")
    notes = []
    if len(df) == data.TOP_GROUPS:
        notes.append(f"The {data.TOP_GROUPS} largest groups.")
    elif attribute.kind != "list" and (unknown := data.star_count(star, selection) - df["n_rows_in_group"].sum()):
        notes.append(f"{num(unknown)} {star.noun} without this value are not shown.")
    if attribute.kind == "list":
        notes.append("A version with several values counts in each of them.")
    if notes:
        st.caption(" ".join(notes))
    rows = df[["label"]].assign(**{star.noun: df["n_rows_in_group"]})
    for item in star.measures:
        rows[item.title] = [format_measure(v, item.unit) for v in df[item.key]]
    st.dataframe(table(rows), hide_index=True, column_config={"label": dimension, star.noun: star.noun.capitalize()})


def page(star: Star) -> None:
    """
    Dibuixa la pàgina sencera d'una estrella.

    :param star: l'estrella.
    """
    selection = filters(star)
    if data.star_count(star, selection) == 0:
        st.info(f"No {star.noun} match these filters.")
        return
    st.subheader("Fact table")
    fact_table(star, selection)
    st.subheader("Over time")
    over_time(star, selection)
    st.subheader("By dimension")
    by_dimension(star, selection)
