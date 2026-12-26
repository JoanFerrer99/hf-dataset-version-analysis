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
from star import BIN_SOURCES, HOW_VERSIONS, LEVEL_KEYS, LEVELS_HELP, MISSING, Attribute, Dimension, Measure, Star

SKELETON = 300  # alçada (px) de l'espai que es reserva per a cada gràfic mentre es calcula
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


def _prune(star: Star) -> None:
    """
    Treu dels filtres els valors que ja no són a sota del que s'ha triat al pare (p.e. un trimestre si
    s'ha canviat l'any, o una categoria de nivell 2 d'una altra de nivell 1). Els pares van abans que els
    fills a `star.attributes`.
    """
    for key, attribute in star.attributes.items():
        chosen = st.session_state.get(_key(star, key))
        if attribute.parent and chosen:
            options = data.star_options(star, key, current(star))
            kept = [v for v in chosen if v in options]
            if len(kept) < len(chosen):
                st.session_state[_key(star, key)] = kept


def text_of(attribute: Attribute):
    """
    :return: com es veu cada valor d'un atribut; els intervals k-means, amb el mínim i el màxim de la mesura.
    """
    if attribute.key not in BIN_SOURCES:
        return attribute.text
    ranges, unit = data.bin_ranges()[attribute.key], BIN_SOURCES[attribute.key][2]

    def text(value) -> str:
        if value not in ranges:
            return attribute.text(value)
        low, high = ranges[value]
        return f"{attribute.text(value)} ({format_measure(low, unit)} to {format_measure(high, unit)})"
    return text


def help_of(attribute: Attribute) -> str | None:
    """:return: l'explicació d'un filtre; la dels intervals k-means diu de què surten i com es calculen."""
    if attribute.key not in BIN_SOURCES:
        return attribute.help or None
    _, name, _, population = BIN_SOURCES[attribute.key]
    shown = "Each group shows the smallest and the largest value in it. Unknown: no value."
    if "last version" in name:
        return (f"Groups of the {name}, with the limits of the groups of the first version. Pick Low there and "
                f"Medium or High here to find the datasets that have grown. {shown}")
    return (f"Groups of the {name}, made with k-means: 3 clusters on log(1 + value), over {population}, named "
            f"by the order of their centres. {shown}")


def _dimension_filter(star: Star, dimension: Dimension, selection: dict) -> None:
    """
    El filtre d'una dimensió: un botó que obre els seus atributs, i que diu quants n'hi ha de triats. Un
    atribut amb pare només ofereix els valors que són a sota dels triats al pare. Les opcions es calculen
    quan s'obre (T-68); els valors triats es conserven tancat (`persist_state`). Mentre és obert, el botó no
    canvia: per a Streamlit, amb un altre text o color és un altre botó, i es tancaria.
    """
    key = f"popover_{star.key}_{dimension.label}"
    if not st.session_state.get(key):
        st.session_state[f"shown_{key}"] = sum(a.key in selection for a in dimension.attributes)
    active = st.session_state.setdefault(f"shown_{key}", 0)
    label = f"{dimension.label} · {active}" if active else dimension.label
    popover = st.popover(label, icon=dimension.icon, type="primary" if active else "secondary", key=key,
                         on_change="rerun")
    if not popover.open:
        return
    with popover:
        for attribute in dimension.attributes:
            key = _key(star, attribute.key)
            if attribute.kind == "text":
                st.text_input(attribute.label, key=key, placeholder="Contains…", help=help_of(attribute),
                              persist_state="session")
                continue
            options = data.star_options(star, attribute.key, selection)
            text = text_of(attribute)
            if len(options) <= PILLS:
                st.pills(attribute.label, options, selection_mode="multi", format_func=text, key=key,
                         help=help_of(attribute), persist_state="session")
            else:
                st.multiselect(attribute.label, options, format_func=text, key=key, placeholder="All",
                               help=help_of(attribute), persist_state="session")


def filters(star: Star) -> dict:
    """
    Dibuixa els filtres: un per dimensió. Els atributs triats es combinen amb
    `and`; els valors d'un mateix atribut, amb `or`.

    :param star: l'estrella.
    :return: els filtres triats (`current`).
    """
    _prune(star)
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


def _metric_help(star: Star, m: Measure, found: dict) -> str:
    """:return: què és una mesura, com s'agrega i de quantes files surt (el "?" de la seva targeta)."""
    if not found["n"]:
        return f"{m.help}\n\nNo {star.noun} with a value."
    spread = ", ".join(f"{part} {format_measure(found[part], m.unit)}" for part in ("min", "median", "max"))
    return (f"{m.help}\n\n{m.title} per {star.noun[:-1]}, over the" if m.agg == "avg" else
            f"{m.help}\n\n{m.title} of the") + f" {num(found['n'])} {star.noun} whose value is known ({spread})."


def fact_table(star: Star, selection: dict) -> None:
    """
    Dibuixa la taula de fets, agregada: les mesures que es poden sumar i, a sota, la mitjana de les grans, amb la
    mediana i de quantes files surt (poques files enormes arrosseguen la mitjana).
    """
    values = data.star_measures(star, selection)
    count, one = data.star_count(star, selection), star.noun[:-1]
    for agg, title in (("sum", f"Totals of the {num(count)} {star.noun} selected"), ("avg", f"Average per {one}")):
        st.markdown(f"**{title}**")
        measures = [m for m in star.measures if m.agg == agg]
        with st.container(horizontal=True):
            if agg == "sum":
                st.metric(star.noun.capitalize(), num(count), border=True)
            for m in measures:
                found = values[m.key]
                note = (f"Median {format_measure(found['median'], m.unit)} · {num(found['n'])} {star.noun}"
                        if agg == "avg" and found["n"] else None)
                st.metric(m.label, format_measure(found["value"], m.unit), delta=note, delta_color="off",
                          delta_arrow="off", border=True, help=_metric_help(star, m, found))


@st.fragment
def over_time(star: Star, selection: dict) -> None:
    """
    Dibuixa els gràfics temporals: quantes files hi ha per trimestre i, per a cada mesura triada (per
    defecte, les files i les columnes), la mediana o la mitjana de cada trimestre (T-67).
    """
    date = next(iter(star.dates))
    labels = {m.key: m.label for m in star.measures}
    if len(star.dates) > 1:
        date = st.segmented_control("Date", list(star.dates), format_func=star.dates.get, default=date,
                                    required=True, key=f"date_{star.key}", persist_state="session")
    colors = palette.current()
    title = star.dates[date]
    attribute = star.attributes[star.color]
    slot = st.skeleton(height=SKELETON)
    quarters = data.star_by_quarter(star, selection, date)
    if quarters.empty:
        slot.info(f"No {star.noun} with a known date for these filters.")
        return
    with slot.container(border=True):
        st.markdown(f"**{star.noun.capitalize()} per quarter** ({title.lower()})")
        st.altair_chart(charts.columns(quarters, star.noun.capitalize(), colors), width="stretch")
        st.caption(f"{num(quarters['n'].sum())} of {num(data.star_count(star, selection))} {star.noun} have a known "
                   "date.")
    measures = st.pills("Each measure adds a chart below", list(labels), format_func=labels.get,
                        help=f"The color of each line is the kind of version. {HOW_VERSIONS}",
                        selection_mode="multi", default=star.over_time, key=f"over_time_{star.key}",
                        persist_state="session")
    grid = []
    for i, key in enumerate(measures):
        if i % 2 == 0:
            grid = st.columns(2)
        m = star.measure(key)
        slot = grid[i % 2].skeleton(height=SKELETON)
        df = data.star_quarter_stats(star, selection, date, key)
        with slot.container(border=True, height="stretch"):
            st.markdown(f"**{m.label} per quarter**")
            if df.empty:
                st.info(f"No {star.noun} with this measure for these filters.")
                continue
            mean = m.agg == "sum"  # la majoria valen 0 o 1: la mediana seria plana
            log = st.checkbox("Logarithmic scale", value=bool(df["mid" if mean else "high"].max() > 1000),
                              key=f"log_{star.key}_{key}", persist_state="session")
            muted = star.color_missing or attribute.missing
            df = df.assign(color=[muted if c == MISSING else attribute.text(c) for c in df["color"]],
                           text=[format_measure(v, m.unit) for v in df["mid"]],
                           range=[f"{format_measure(a, m.unit)} to {format_measure(b, m.unit)}"
                                  for a, b in zip(df["low"], df["high"])])
            value_title = f"{m.label} (days)" if m.unit == "days" else m.label
            st.altair_chart(charts.quarters(df, value_title, attribute.label, [*attribute.labels.values(), muted], colors,
                                            m.unit, log, band=not mean, muted=muted,
                                            stat="Mean" if mean else "Median"), width="stretch")
            what = (f"Mean of the {star.noun} of each quarter" if mean else
                    f"Median of the {star.noun} of each quarter, and the middle 50% of the values (band)")
            st.caption(f"{what}. Quarters with fewer than {data.MIN_PER_QUARTER} {star.noun} are not drawn"
                       + ("; logarithmic scale." if log else "."))


@st.fragment
def by_dimension(star: Star, selection: dict) -> None:
    """
    Dibuixa una mesura segons qualsevol atribut de qualsevol dimensió (*roll-up*), i la taula amb tots els grups
    i totes les mesures. El gràfic només té els grups amb més valor de la mesura triada, i cap que valgui zero.
    """
    grouped = {f"{d.label}: {a.label}" if len(d.attributes) > 1 else d.label: a
               for d in star.dimensions for a in d.attributes}
    measures = {f"Number of {star.noun}": None, **{m.title: m for m in star.measures}}
    with st.container(horizontal=True, vertical_alignment="bottom"):
        dimension = st.selectbox("Roll-up", list(grouped), index=1, key=f"group_{star.key}", persist_state="session")
        chosen = st.selectbox("Measure", list(measures), key=f"measure_{star.key}", persist_state="session")
        log = st.checkbox("Logarithmic scale", key=f"log_{star.key}_groups", persist_state="session")
    attribute, m = grouped[dimension], measures[chosen]
    slot = st.skeleton(height=SKELETON)
    df = data.star_groups(star, selection, attribute.key, m.key if m else None)
    slot.empty()
    if df.empty:
        st.info("Nothing to show for these filters.")
        return
    counts = df.attrs
    df = df.assign(label=df["value"].map(text_of(attribute)))
    column, unit = (m.key, m.unit) if m else ("n_rows_in_group", "count")
    drawn = df[df[column].notna() & (df[column] != 0)]
    if len(drawn) > data.TOP_GROUPS:
        drawn = drawn[drawn.index.isin(drawn[column].astype(float).nlargest(data.TOP_GROUPS, keep="first").index)]
    if drawn.empty:
        st.info("This measure is zero or has no value in every group.")
    else:
        bars = drawn[["label"]].assign(value=drawn[column], text=[format_measure(v, unit) for v in drawn[column]])
        st.altair_chart(charts.bars(bars, chosen, palette.current(), log=log), width="stretch")
    notes = []
    if counts["groups"] - counts["zero"] - counts["empty"] > len(drawn):
        table_has = "all of them" if len(df) == counts["groups"] else f"the first {num(len(df))}"
        notes.append(f"The chart shows the {len(drawn)} groups with the highest value, of {num(counts['groups'])}; the "
                     f"table has {table_has}.")
    if counts["zero"]:
        notes.append(f"Not drawn, because they are 0: {num(counts['zero'])}.")
    if counts["empty"]:
        notes.append(f"Not drawn, because they have no value: {num(counts['empty'])}.")
    if attribute.key in LEVEL_KEYS:
        notes.append(LEVELS_HELP)
    if attribute.kind == "list":
        notes.append(f"A {star.noun[:-1]} with several values counts in each of them.")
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
    st.subheader("Summary")
    fact_table(star, selection)
    st.subheader("Over time")
    over_time(star, selection)
    st.subheader("By dimension")
    by_dimension(star, selection)
