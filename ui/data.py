"""
Accés al magatzem per a la interfície. Una sola connexió DuckDB de només
lectura, compartida entre sessions, i una funció per consulta: cap pàgina no
escriu SQL, i només es llegeix de la capa gold (els marts i la taxonomia; són les taules de `export_star.APP_TABLES`). Les
consultes de les pàgines Versions i Datasets es construeixen a partir del model
de `star.py`; els valors dels filtres hi van sempre com a paràmetres.

El fitxer surt de `WAREHOUSE_PATH` (per defecte, `data/warehouse/hf_changes.duckdb`,
totes les execucions carregades; una ruta relativa ho és a l'arrel del repositori).
"""

import os
from dataclasses import dataclass

import duckdb
import pandas as pd
import streamlit as st

from star import BIN_SOURCES, MISSING, TAXONOMY, Attribute, Star

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
DEFAULT_WAREHOUSE = os.path.join("data", "warehouse", "hf_changes.duckdb")
HF = "https://huggingface.co/datasets/"
TOP_GROUPS = 15  # grups que es dibuixen d'un atribut amb molts valors (la taula els té tots)
MAX_GROUPS = 1000  # grups que es porten a la taula
MAX_OPTIONS = 200  # valors que es porten a un filtre
MIN_PER_QUARTER = 5  # files que ha de tenir un trimestre per sortir als gràfics temporals


def warehouse_path() -> str:
    """
    :return: la ruta absoluta del fitxer del magatzem.
    """
    path = os.environ.get("WAREHOUSE_PATH", DEFAULT_WAREHOUSE)
    return path if os.path.isabs(path) else os.path.join(REPO_ROOT, path)


def warehouse_exists() -> bool:
    """
    :return: si hi ha el fitxer del magatzem.
    """
    return os.path.exists(warehouse_path())


@st.cache_resource(max_entries=1)
def _connection(path: str, modified: float) -> duckdb.DuckDBPyConnection:
    """
    :param path: fitxer del magatzem.
    :param modified: quan es va escriure: si es torna a construir, s'obre de nou.
    :return: la connexió de només lectura (una per procés).
    """
    return duckdb.connect(path, read_only=True)


@st.cache_data(max_entries=300, show_spinner=False)
def _run(path: str, modified: float, sql: str, params: tuple) -> pd.DataFrame:
    """Executa una consulta amb un cursor propi (la connexió és compartida) i en guarda el resultat."""
    cursor = _connection(path, modified).cursor()
    try:
        return cursor.execute(sql, list(params)).df()
    finally:
        cursor.close()


def _query(sql: str, params: list | None = None) -> pd.DataFrame:
    """
    :param sql: la consulta.
    :param params: paràmetres (`?`) de la consulta.
    :return: el resultat.
    """
    path = warehouse_path()
    return _run(path, os.path.getmtime(path), sql, tuple(params or []))


# ---------------------------------------------------------------------------
# Pàgina d'inici
# ---------------------------------------------------------------------------

def run_info() -> dict:
    """
    :return: `n_runs` (de quantes execucions surten els datasets), `run_id` (la carpeta, si només n'hi ha
        una) i `run_date` (el dia de l'última).
    """
    run = _query("""
        select count(distinct run_id) as n_runs, max(run_id) as run_id, max(run_date) as run_date
        from mart_star_datasets
    """).iloc[0]
    return {"n_runs": int(run["n_runs"]), "run_id": run["run_id"], "run_date": run["run_date"]}


def key_figures() -> dict:
    """
    Les xifres de la pàgina d'inici.

    :return: datasets de la mostra, classificats i elegibles (amb la proporció dels classificats i l'interval de Wilson), versions,
        comparacions (fetes i totals) i comparacions amb algun canvi (amb la proporció i l'interval).
    """
    row = _query("""
        select
            (select n_datasets from mart_funnel where stage = 'sample') as sampled,
            (select n_datasets from mart_funnel where stage = 'classified') as classified,
            eligible.n_datasets as eligible,
            eligible.share_of_classified as eligible_share,
            eligible.share_low as eligible_low,
            eligible.share_high as eligible_high,
            (select count(*) from mart_star_versions) as versions,
            (select count(*) from mart_change_units) as units,
            coalesce(changed.n_compared_units, 0) as compared,
            coalesce(changed.n_units_with_change, 0) as changed,
            changed.share_with_change as changed_share,
            changed.share_with_change_low as changed_low,
            changed.share_with_change_high as changed_high
        from mart_funnel as eligible
        left join mart_change_share as changed on changed.criterion = 'all'
        where eligible.stage = 'eligible'
    """).iloc[0]
    whole = {k: int(row[k]) for k in ("sampled", "classified", "eligible", "versions", "units", "compared", "changed")}
    return {**whole, **{k: float(row[k]) for k in row.index if k not in whole}}


def code_counts() -> pd.DataFrame:
    """
    :return: tots els codis de la taxonomia, també els que no surten mai, dels que surten a més comparacions als
        que menys: `code`, `label`, `dimension` i `n_units`.
    """
    return _query("""
        select kinds.code, kinds.code || ' ' || kinds.name_en as label, kinds.dimension,
               coalesce(frequency.n_units, 0) as n_units
        from dim_kind_of_change as kinds
        left join mart_code_frequency as frequency on frequency.code = kinds.code
        order by n_units desc, kinds.code
    """)


# ---------------------------------------------------------------------------
# Estrelles (pàgines Versions i Datasets): filtres, agregats i gràfics
# ---------------------------------------------------------------------------

def like_pattern(text: str) -> str:
    """
    :param text: el que ha escrit l'usuari.
    :return: un patró `like` que el busca tal qual, a qualsevol posició (caràcter d'escapada: `!`).
    """
    for char in ("!", "%", "_"):
        text = text.replace(char, "!" + char)
    return f"%{text}%"


def _missing(value) -> bool:
    return isinstance(value, str) and value == MISSING


def _clean(value):
    """Un valor que torna DuckDB, a Python: `MISSING` si és buit, i sencer si ho és (pandas en fa `float`)."""
    if value is None or (isinstance(value, float) and value != value) or value is pd.NA:
        return MISSING
    if hasattr(value, "item"):
        value = value.item()
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _sort_key(attribute: Attribute):
    """L'ordre dels valors d'un atribut: el seu, o el natural; el de les files sense valor, l'últim."""
    position = {v: i for i, v in enumerate(attribute.order)}
    return lambda v: (_missing(v), position.get(v, len(position)), "" if _missing(v) else v)


def _grouped(attribute: Attribute) -> str:
    """L'expressió amb què s'agrupa: per a una llista, una fila per valor, i una de buida si no en té cap."""
    key = attribute.key
    if attribute.kind == "list":
        return f"unnest(case when len(coalesce({key}, [])) = 0 then [null] else {key} end)"
    return key


def star_conditions(star: Star, selection: dict) -> tuple[str, list]:
    """
    La condició dels filtres d'una estrella: un valor o un altre dins de cada
    atribut, i `and` entre atributs. `MISSING` són les files sense valor.

    :param star: l'estrella.
    :param selection: clau de l'atribut -> valors triats (o el text que es cerca).
    :return: `(condició, paràmetres)`; `true` si no hi ha cap filtre.
    """
    clauses, params = [], []
    for key, attribute in star.attributes.items():
        chosen = selection.get(key)
        if not chosen:
            continue
        if attribute.kind == "text":
            clauses.append(f"{key} ilike ? escape '!'")
            params.append(like_pattern(chosen))
            continue
        values = [v for v in chosen if not _missing(v)]
        parts = []
        if values:
            marks = ", ".join("?" * len(values))
            parts.append(f"list_has_any({key}, [{marks}])" if attribute.kind == "list" else f"{key} in ({marks})")
            params += values
        if len(values) < len(chosen):
            parts.append(f"len(coalesce({key}, [])) = 0" if attribute.kind == "list" else f"{key} is null")
        clauses.append(parts[0] if len(parts) == 1 else "(" + " or ".join(parts) + ")")
    return (" and ".join(clauses) or "true"), params


def _taxonomy_children(key: str, ancestor: str, chosen: tuple) -> set:
    """
    :return: els valors d'un nivell de la taxonomia que són a sota dels triats en un de superior (i
        `MISSING`, si s'hi han triat les files sense codis).
    """
    values = [v for v in chosen if not _missing(v)]
    found = set()
    if values:
        found = set(_query(f"""
            select distinct {TAXONOMY[key]} as value
            from dim_kind_of_change
            where {TAXONOMY[ancestor]} in ({", ".join("?" * len(values))})
        """, values)["value"])
    return found | ({MISSING} if len(values) < len(chosen) else set())


def star_options(star: Star, key: str, selection: dict | None = None) -> list:
    """
    :param star: l'estrella.
    :param key: un atribut que no sigui de text.
    :param selection: els filtres triats. Si n'hi ha en un atribut de sobre a la jerarquia (`Attribute.parent`),
        només es donen els valors que hi van a sota.
    :return: els valors que té, en l'ordre de l'atribut (o, si no en té, natural), i `MISSING` al final si hi ha
        files sense valor.
    """
    attribute = star.attributes[key]
    within = {a: selection[a] for a in star.ancestors(key) if selection and selection.get(a)}
    allowed = None
    if attribute.kind == "list" and key in TAXONOMY:
        nearest = next(iter(within), None)
        if nearest in TAXONOMY:
            allowed = _taxonomy_children(key, nearest, within[nearest])
        within = {}
    where, params = star_conditions(star, within)
    found = [_clean(v) for v in _query(f"""
        select value from (select {_grouped(attribute)} as value from ({star.rows}) where {where})
        group by value
        order by count(*) desc, value nulls last
        limit {MAX_OPTIONS}
    """, params)["value"]]
    if allowed is not None:
        found = [v for v in found if v in allowed]
    if key == "license":
        return found
    return sorted(found, key=_sort_key(attribute))


def bin_ranges() -> dict[str, dict]:
    """
    :return: per a cada interval k-means (`BIN_SOURCES`), el mínim i el màxim de la mesura de què surt a
        cada valor (p.e. `{"downloads_bin": {"Few": (0, 12), ...}}`).
    """
    parts = [f"""select '{key}' as bin, {key} as value, min({measure}) as low, max({measure}) as high
                 from mart_star_datasets where {key} is not null group by {key}"""
             for key, (measure, *_) in BIN_SOURCES.items()]
    ranges = {key: {} for key in BIN_SOURCES}
    for row in _query(" union all ".join(parts)).itertuples():
        ranges[row.bin][row.value] = (row.low, row.high)
    return ranges


def star_count(star: Star, selection: dict) -> int:
    """
    :param star: l'estrella.
    :param selection: els filtres.
    :return: quantes files compleixen els filtres.
    """
    where, params = star_conditions(star, selection)
    return int(_query(f"select count(*) as n from ({star.rows}) where {where}", params)["n"].iloc[0])


def star_eligible(star: Star, selection: dict) -> int:
    """
    :param star: l'estrella.
    :param selection: els filtres.
    :return: quantes de les files que compleixen els filtres són elegibles (`Star.eligible`).
    """
    where, params = star_conditions(star, selection)
    return int(_query(f"select count(*) as n from ({star.rows}) where {where} and {star.eligible or 'true'}",
                      params)["n"].iloc[0])


def star_measures(star: Star, selection: dict) -> dict[str, dict]:
    """
    La taula de fets, agregada: cada mesura amb la seva agregació.

    :param star: l'estrella.
    :param selection: els filtres.
    :return: clau de la mesura -> `value` (suma o mitjana), `mean`, `median`, `min`, `max`, `n` (files que en
        tenen valor) i `n_eligible` (les que, a més, són elegibles).
    """
    where, params = star_conditions(star, selection)
    parts = ("value", "mean", "median", "min", "max", "n", "n_eligible")
    columns = ",\n            ".join(
        f"{m.agg}({m.key}) as {m.key}__value, avg({m.key}) as {m.key}__mean, median({m.key}) as {m.key}__median, "
        f"min({m.key}) as {m.key}__min, max({m.key}) as {m.key}__max, count({m.key}) as {m.key}__n, "
        f"count({m.key}) filter (where {star.eligible or 'true'}) as {m.key}__n_eligible"
        for m in star.measures)
    row = _query(f"select {columns} from ({star.rows}) where {where}", params).iloc[0]
    return {m.key: {part: row[f"{m.key}__{part}"] for part in parts} for m in star.measures}


def star_groups(star: Star, selection: dict, key: str, by: str | None = None) -> pd.DataFrame:
    """
    Les files agrupades per un atribut, amb el nombre de files i totes les mesures. Si l'atribut és una
    llista, una fila compta a cada un dels seus valors.

    :param star: l'estrella.
    :param selection: els filtres.
    :param key: l'atribut.
    :param by: la mesura que es mira; si no se'n diu cap, el nombre de files.
    :return: `value` (`MISSING` per a les files sense valor), `n_rows_in_group` i una columna per mesura; com a
        molt `MAX_GROUPS` grups, els que tenen més valor de `by`, de més a menys. Els atributs amb un sol valor
        per fila (anys, mesos, intervals...) van en el seu ordre. A `attrs`, quants grups hi ha en total
        (`groups`), quants valen zero (`zero`) i quants no tenen valor (`empty`), també els que no s'han portat.
    """
    where, params = star_conditions(star, selection)
    attribute = star.attributes[key]
    columns = ", ".join(f"{m.agg}({m.key}) as {m.key}" for m in star.measures)
    shown = star.measure(by).key if by else "n_rows_in_group"
    # Sense funcions de finestra: al navegador, `count(*) over ()` amb els 24.456 propietaris trigava 29 s (T-75).
    df = _query(f"""
        with grouped as (
            select *, {_grouped(attribute)} as group_value from ({star.rows}) where {where}
        ),
        totals as materialized (
            select group_value as value, count(*) as n_rows_in_group, {columns}
            from grouped
            group by group_value
        ),
        counts as (
            select count(*) as "groups", count(*) filter (where {shown} = 0) as "zero",
                   count(*) filter (where {shown} is null) as "empty"
            from totals
        )
        select totals.*, counts.*
        from totals cross join counts
        order by {shown} desc nulls last, value nulls last
        limit {MAX_GROUPS}
    """, params)
    counts = {name: int(df[name].iloc[0]) if len(df) else 0 for name in ("groups", "zero", "empty")}
    df = df.drop(columns=list(counts))
    df["value"] = [_clean(v) for v in df["value"]]
    if attribute.kind == "choice":
        order = _sort_key(attribute)
        df = df.iloc[sorted(range(len(df)), key=lambda i: order(df["value"].iloc[i]))].reset_index(drop=True)
    df.attrs = counts
    return df


def star_quarter_stats(star: Star, selection: dict, date: str, measure: str) -> pd.DataFrame:
    """
    La mesura per trimestre i color, una fila per trimestre i color i no una per fet: el navegador rep
    desenes de files i no desenes de milers (decisió T-67).

    La línia és la mediana; per a les mesures que se sumen (`agg="sum"`: etiquetes, branques, commits...)
    és la mitjana, perquè la majoria valen 0 o 1 i la mediana seria plana. Els trimestres amb menys de
    `MIN_PER_QUARTER` files no hi surten.

    :param star: l'estrella.
    :param selection: atribut -> valors triats.
    :param date: columna de data.
    :param measure: clau de la mesura.
    :return: `quarter`, `color`, `low` (P25), `mid` (mediana o mitjana), `high` (P75) i `n`.
    """
    where, params = star_conditions(star, selection)
    mid = "avg" if star.measure(measure).agg == "sum" else "median"
    return _query(f"""
        select cast(date_trunc('quarter', {date}) as date) as quarter, coalesce({star.color}, '{MISSING}') as color,
               quantile_cont({measure}, 0.25) as low, {mid}({measure}) as mid,
               quantile_cont({measure}, 0.75) as high, count(*) as n
        from ({star.rows})
        where {where} and {date} is not null and {measure} is not null
        group by all
        having count(*) >= {MIN_PER_QUARTER}
        order by all
    """, params)


def star_by_quarter(star: Star, selection: dict, date: str) -> pd.DataFrame:
    """
    :param star: l'estrella.
    :param selection: els filtres.
    :param date: columna de data (`Star.dates`).
    :return: quantes files hi ha a cada trimestre, també els que no en tenen cap entre el primer i l'últim:
        `quarter` (p.e. `2025 Q1`) i `n`.
    """
    where, params = star_conditions(star, selection)
    df = _query(f"""
        select cast(date_trunc('quarter', {date}) as date) as quarter, count(*) as n
        from ({star.rows})
        where {where} and {date} is not null
        group by 1
        order by 1
    """, params)
    if df.empty:
        return df
    quarters = pd.date_range(df["quarter"].min(), df["quarter"].max(), freq="QS")
    df = df.set_index("quarter").reindex(quarters, fill_value=0).rename_axis("quarter").reset_index()
    return df.assign(quarter=[f"{q.year} Q{q.quarter}" for q in df["quarter"]])


# ---------------------------------------------------------------------------
# Explorador: cerca paginada al magatzem i tot el que se sap d'un dataset
# ---------------------------------------------------------------------------

# Com es pot ordenar la cerca: columna i sentit per defecte (de més a menys, i el nom de la A a la Z).
SORTS = {"Differences": ("p.n_changes", "desc"), "Versions": ("p.n_versions", "desc"), "Downloads": ("d.downloads", "desc"),
         "Name": ("d.dataset_id", "asc")}
PAGE_SIZES = (10, 20, 50, 100)


@dataclass(frozen=True)
class Page:
    """
    Una pàgina de resultats.

    :ivar rows: les files d'aquesta pàgina.
    :ivar total: quantes files hi ha en total.
    """

    rows: pd.DataFrame
    total: int


def search_datasets(text: str = "", only_eligible: bool = True, sort: str = "Differences", page: int = 1,
                    page_size: int = 10, reverse: bool = False) -> Page:
    """
    Cerca datasets pel nom. El magatzem filtra, ordena i pagina: la interfície
    només rep una pàgina, i no depèn de quants datasets hi hagi.

    :param text: part del nom (o del propietari).
    :param only_eligible: només els elegibles, els que tenen versions.
    :param sort: una clau de `SORTS`.
    :param page: pàgina, des d'1.
    :param page_size: files per pàgina.
    :param reverse: l'ordre al revés (els que no tenen valor, sempre al final).
    :return: la pàgina.
    """
    clauses, params = ["true"], []
    if text.strip():
        clauses.append("d.dataset_id ilike ? escape '!'")
        params.append(like_pattern(text.strip()))
    if only_eligible:
        clauses.append("d.eligibility = 'Si'")
    where = " and ".join(clauses)
    column, direction = SORTS[sort]
    if reverse:
        direction = "asc" if direction == "desc" else "desc"
    total = int(_query(f"select count(*) as n from mart_star_datasets as d where {where}", params)["n"].iloc[0])
    rows = _query(f"""
        select d.dataset_id, d.eligibility, d.eligibility_criterion, d.downloads, p.n_versions, p.n_units,
               p.n_compared_units, p.n_changes, p.codes
        from mart_star_datasets as d
        left join mart_dataset_profile as p on p.dataset_id = d.dataset_id
        where {where}
        order by {column} {direction} nulls last, d.dataset_id
        limit ? offset ?
    """, params + [page_size, (max(page, 1) - 1) * page_size])
    return Page(rows, total)


def dataset_detail(dataset_id: str) -> dict | None:
    """
    :param dataset_id: el dataset.
    :return: els seus atributs i mesures (`mart_star_datasets` i `mart_dataset_profile`), o
        `None` si no és a la mostra.
    """
    df = _query("""
        select d.* exclude (license, dimensions, level_1, level_2, codes, n_versions),
               nullif(array_to_string(d.license, ','), 'Unknown') as license, p.n_versions, p.n_units,
               p.n_compared_units, p.n_units_with_change, p.n_changes, p.codes
        from mart_star_datasets as d
        left join mart_dataset_profile as p on p.dataset_id = d.dataset_id
        where d.dataset_id = ?
    """, [dataset_id])
    return None if df.empty else {k: (None if pd.isna(v) else v) for k, v in df.iloc[0].items()}


def dataset_versions(dataset_id: str) -> pd.DataFrame:
    """
    :param dataset_id: el dataset.
    :return: les seves versions (`mart_star_versions`), amb l'enllaç al commit.
    """
    return _query(f"""
        select i.version_label, v.version_kind, v.version_position, i.commit_date, v.differences, v.lifespan_days,
               v.conception_days, v.n_rows, v.n_columns, v.data_size_bytes, v.metadata_size_bytes, v.n_data_files,
               v.n_metadata_files, v.session_commit_count,
               '{HF}' || i.dataset_id || '/commit/' || i.commit_sha as commit_url
        from mart_star_versions as v
        inner join mart_version_detail as i on i.version_key = v.version_key
        where i.dataset_id = ?
        order by i.version_order
    """, [dataset_id])


COMPARISON_STATUSES = {
    "ok": "Compared",
    "identical_content": "Same content (no need to download it)",
    "absent_old": "The old version has no data files",
    "absent_new": "The new version has no data files",
    "no_data": "Neither version has data files",
    "too_large": "Too large to compare",
    "memory_error": "Needed too much memory to compare",
    "parse_failed": "A file could not be read",
    "download_failed": "A file could not be downloaded",
    "mixed_columns": "Files with different columns (not one table)",
}
UNIT_STATUSES = {"failed": "The comparison failed for this dataset", "not_run": "Not run"}


def dataset_comparisons(dataset_id: str) -> pd.DataFrame:
    """
    :param dataset_id: el dataset.
    :return: les seves comparacions (una versió contra la següent), amb l'estat i els codis (`codes`).
    """
    df = _query("""
        with codes as (
            select dataset_id, commit_sha, list_sort(list(code)) as codes
            from mart_version_codes
            group by dataset_id, commit_sha
        )
        select u.label_from, u.label_to, u.date_to, u.unit_status, u.comparison_status, u.format_to, u.n_files_from,
               u.n_files_to, u.size_bytes, u.is_compared, array_to_string(c.codes, ', ') as codes
        from mart_change_units as u
        left join codes as c on c.dataset_id = u.dataset_id and c.commit_sha = u.version_to
        where u.dataset_id = ?
        order by u.date_to, u.label_to
    """, [dataset_id])
    df["status_label"] = [COMPARISON_STATUSES.get(status) or UNIT_STATUSES.get(unit, unit)
                          for status, unit in zip(df["comparison_status"], df["unit_status"])]
    return df


def dataset_changes(dataset_id: str) -> pd.DataFrame:
    """
    :param dataset_id: el dataset.
    :return: cada codi detectat, amb la versió on surt (`version_label`), la dimensió, el nom i, si és de
        metadades, d'on surt (`evidence`, T-48; buit per als del motor).
    """
    return _query("""
        with evidence as (
            select dataset_id, version_to, code, string_agg(evidence, ' · ' order by evidence) as evidence
            from mart_change_evidence
            where counts and dataset_id = ?
            group by dataset_id, version_to, code
        )
        select v.version_label, kinds.dimension, c.code, kinds.name_en, e.evidence
        from mart_version_codes as c
        inner join mart_version_detail as v on v.version_key = c.version_key
        inner join dim_kind_of_change as kinds on kinds.code = c.code
        left join evidence as e on e.dataset_id = c.dataset_id and e.version_to = v.commit_sha and e.code = c.code
        where c.dataset_id = ?
        order by v.version_order, c.code
    """, [dataset_id, dataset_id])


def dataset_evidence(dataset_id: str) -> pd.DataFrame:
    """
    :param dataset_id: el dataset.
    :return: els canvis que ha trobat l'eina de MLEvol (T-48), comptin o no (`counts`), amb la versió, el codi,
        l'element, la descripció, l'evidència, el fitxer i l'interès (per què compta o no). Buit si no n'hi ha.
    """
    return _query("""
        select e.label_to, e.code, e.element, e.description, e.evidence, e.file, e.counts, e.interest
        from mart_change_evidence as e
        where e.dataset_id = ?
        order by (select min(v.version_order) from mart_version_detail as v
                  where v.dataset_id = e.dataset_id and v.commit_sha = e.version_to), e.code, e.element
    """, [dataset_id])
