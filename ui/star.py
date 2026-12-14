"""
El model de les dues estrelles per a la interfície: quines dimensions (amb els
seus atributs) i quines mesures té cada una. Les pàgines i les consultes surten
d'aquí: un atribut o una mesura nous es declaren en aquest fitxer i ja tenen
filtre, gràfic i taula. Els textos són els que es veuen, en anglès.
"""

from dataclasses import dataclass, field

BANDS = ("Low", "Medium", "High")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")


@dataclass(frozen=True)
class Attribute:
    """
    Un atribut d'una dimensió: un filtre i una manera d'agrupar.

    :ivar key: columna de les files de l'estrella (`Star.rows`).
    :ivar label: el nom que es veu.
    :ivar kind: `choice` (un valor per fila), `list` (una llista per fila) o `text` (es cerca, té massa valors).
    :ivar labels: valor -> text que es veu.
    :ivar order: ordre dels valors; si és buit, l'ordre natural.
    """

    key: str
    label: str
    kind: str = "choice"
    labels: dict = field(default_factory=dict, hash=False)
    order: tuple = ()

    def text(self, value) -> str:
        """
        :param value: un valor de l'atribut.
        :return: com es veu.
        """
        return str(self.labels.get(value, value))


@dataclass(frozen=True)
class Dimension:
    """
    :ivar label: el nom que es veu.
    :ivar icon: icona Material del seu filtre.
    :ivar attributes: els seus atributs.
    """

    label: str
    icon: str
    attributes: tuple[Attribute, ...]


@dataclass(frozen=True)
class Measure:
    """
    :ivar key: columna de les files de l'estrella.
    :ivar label: el nom que es veu.
    :ivar agg: com s'agrega: `sum` (les que es poden sumar) o `avg` (les grans: mides, files, durades).
    :ivar unit: `count`, `size` (bytes) o `days`.
    """

    key: str
    label: str
    agg: str
    unit: str = "count"

    @property
    def title(self) -> str:
        """
        :return: el nom amb l'agregació (p.e. `Average rows`).
        """
        return f"{'Total' if self.agg == 'sum' else 'Average'} {self.label[0].lower()}{self.label[1:]}"


@dataclass(frozen=True)
class Star:
    """
    :ivar key: identificador (va a les claus dels widgets).
    :ivar noun: què és una fila (`versions`, `datasets`).
    :ivar rows: consulta amb una fila per fet i una columna per atribut, mesura i data.
    :ivar dates: columna de data -> text; la primera és la de defecte.
    :ivar over_time: les mesures dels gràfics temporals.
    :ivar color: atribut (2 valors) que dona color als punts.
    """

    key: str
    noun: str
    rows: str
    dimensions: tuple[Dimension, ...]
    measures: tuple[Measure, ...]
    dates: dict = field(hash=False)
    over_time: tuple[str, ...] = ()
    color: str = ""

    @property
    def attributes(self) -> dict[str, Attribute]:
        """
        :return: clau -> atribut, de totes les dimensions.
        """
        return {a.key: a for d in self.dimensions for a in d.attributes}

    def measure(self, key: str) -> Measure:
        """
        :param key: clau d'una mesura.
        :return: la mesura.
        """
        return next(m for m in self.measures if m.key == key)


CRITERIA = {"A": "A: tags", "B": "B: commit sessions"}
ELIGIBILITY = {"Si": "Eligible", "NoElegible": "Not eligible", "Restringit": "Restricted (403)"}
# On s'atura cada dataset a la Fase 0 (`dim_dataset.exclusion_reason`), en l'ordre dels filtres.
EXCLUSION = {
    "eligible": "Eligible",
    "no_tabular_files": "No tabular files",
    "too_many_commits": "More than 500 commits",
    "one_session": "All commits within 24 hours",
    "no_tabular_commits": "Too few tabular commits",
    "no_tabular_change": "Tabular data never changes",
    "no_version_marks": "Fewer than 2 tags and branches (old runs)",
    "no_tags": "Fewer than 2 tags (tags only)",
    "restricted": "Restricted (403)",
    "error": "Error",
}
DOWNLOADS = Attribute("downloads_band", "Downloads", order=("Few", "Medium", "Many"))
LICENSE = Attribute("license", "License")
OWNER = Attribute("owner", "Author", kind="text")
CREATED = (Attribute("created_year", "Year"), Attribute("created_quarter", "Quarter"),
           Attribute("created_month", "Month", labels=dict(enumerate(MONTHS, 1)), order=tuple(range(1, 13))))

VERSIONS = Star(
    key="versions",
    noun="versions",
    rows="""
        select
            v.version_key,
            v.dataset_id,
            v.version_label,
            v.version_order,
            v.commit_sha,
            v.commit_date as commit_at,
            d.created_at,
            d.owner,
            coalesce(d.license, 'Not declared') as license,
            d.eligibility_criterion,
            d.downloads_band,
            d.initial_size_band,
            d.initial_rows_band,
            d.initial_columns_band,
            d.n_versions_band,
            d.n_tabular_commits_band,
            year(d.created_at) as created_year,
            year(d.created_at) || ' Q' || quarter(d.created_at) as created_quarter,
            month(d.created_at) as created_month,
            t.year as commit_year,
            t.year || ' Q' || t.quarter as commit_quarter,
            t.month as commit_month,
            t.day as commit_day,
            t.hour as commit_hour,
            k.version_kind,
            o.version_position,
            x.differences,
            x.differences_status,
            c.perspectives,
            c.groups,
            c.codes,
            v.lifespan_days,
            v.conception_days,
            v.data_size_bytes,
            v.metadata_size_bytes,
            v.n_data_files,
            v.n_metadata_files,
            v.session_commit_count,
            v.n_rows,
            v.n_columns
        from fact_version as v
        inner join dim_dataset as d on d.dataset_key = v.dataset_key
        inner join dim_version_kind as k on k.version_kind_key = v.version_kind_key
        inner join dim_version_order as o on o.version_order_key = v.version_order_key
        inner join dim_differences as x on x.differences_key = v.differences_key
        left join dim_time as t on t.time_key = v.commit_time_key
        left join (
            select
                listed.differences_key,
                list_sort(list(distinct kinds.perspective)) as perspectives,
                list_sort(list(distinct left(kinds.code, 3) || ' ' || kinds.level_2_en)) as groups,
                list_sort(list(distinct kinds.code || ' ' || kinds.name_en)) as codes
            from (select differences_key, unnest(string_split(differences, '+')) as code from dim_differences) as listed
            inner join dim_kind_of_change as kinds on kinds.code = listed.code
            group by listed.differences_key
        ) as c on c.differences_key = v.differences_key
    """,
    dimensions=(
        Dimension("Dataset", ":material/database:", (
            OWNER,
            Attribute("created_year", "Creation year"),
            Attribute("eligibility_criterion", "Eligibility criterion", labels=CRITERIA),
            LICENSE,
            DOWNLOADS,
            Attribute("initial_size_band", "Initial size", order=BANDS),
            Attribute("initial_rows_band", "Initial rows", order=BANDS),
            Attribute("initial_columns_band", "Initial columns", order=BANDS),
            Attribute("n_versions_band", "Number of versions", order=BANDS),
            Attribute("n_tabular_commits_band", "Tabular commits", order=BANDS),
        )),
        Dimension("Differences", ":material/difference:", (
            Attribute("differences_status", "Result", labels={
                "changed": "Changed", "no_changes": "No changes", "first_version": "First version",
                "not_compared": "Not compared"}, order=("changed", "no_changes", "first_version", "not_compared")),
            Attribute("perspectives", "Level 1: perspective", kind="list"),
            Attribute("groups", "Level 2: group", kind="list"),
            Attribute("codes", "Level 3: code", kind="list"),
        )),
        Dimension("Commit time", ":material/calendar_month:", (
            Attribute("commit_year", "Year"),
            Attribute("commit_quarter", "Quarter"),
            Attribute("commit_month", "Month", labels=dict(enumerate(MONTHS, 1)), order=tuple(range(1, 13))),
            Attribute("commit_day", "Day of the month"),
            Attribute("commit_hour", "Hour (UTC)"),
        )),
        Dimension("Kind", ":material/sell:", (
            Attribute("version_kind", "Kind of version", labels={"tag": "Tag", "commit": "Commit session"}),)),
        Dimension("Order", ":material/format_list_numbered:", (
            Attribute("version_position", "Position in the history", order=("First", "Intermediate", "Last")),)),
    ),
    measures=(
        Measure("n_data_files", "Data files", "sum"),
        Measure("n_metadata_files", "Metadata files", "sum"),
        Measure("session_commit_count", "Session commits", "sum"),
        Measure("n_rows", "Rows", "avg"),
        Measure("n_columns", "Columns", "avg"),
        Measure("data_size_bytes", "Data size", "avg", "size"),
        Measure("metadata_size_bytes", "Metadata size", "avg", "size"),
        Measure("lifespan_days", "Lifespan", "avg", "days"),
        Measure("conception_days", "Conception time", "avg", "days"),
    ),
    dates={"created_at": "Dataset creation", "commit_at": "Version commit"},
    over_time=("n_rows", "n_columns"),
    color="version_kind",
)

DATASETS = Star(
    key="datasets",
    noun="datasets",
    rows="""
        select
            f.dataset_key,
            f.dataset_id,
            d.created_at,
            w.owner,
            t.year as created_year,
            t.year || ' Q' || t.quarter as created_quarter,
            t.month as created_month,
            e.eligibility,
            d.eligibility_criterion,
            d.exclusion_reason,
            coalesce(l.license, 'Not declared') as license,
            b.downloads_band,
            f.num_tags,
            f.num_branches,
            f.num_commits,
            f.num_tabular_commits,
            f.num_versions_found,
            f.n_versions,
            f.initial_size_bytes,
            f.final_size_bytes,
            f.initial_n_files,
            f.final_n_files,
            f.initial_n_columns,
            f.initial_n_rows
        from fact_dataset as f
        inner join dim_dataset as d on d.dataset_key = f.dataset_key
        inner join dim_owner as w on w.owner_key = f.owner_key
        inner join dim_eligibility as e on e.eligibility_key = f.eligibility_key
        left join dim_time as t on t.time_key = f.creation_time_key
        left join dim_license as l on l.license_key = f.license_key
        left join dim_downloads_band as b on b.downloads_band_key = f.downloads_band_key
    """,
    dimensions=(
        Dimension("Author", ":material/person:", (OWNER,)),
        Dimension("Creation date", ":material/calendar_month:", CREATED),
        Dimension("Eligibility", ":material/verified:", (
            Attribute("eligibility", "Eligibility", labels=ELIGIBILITY, order=tuple(ELIGIBILITY)),
            Attribute("eligibility_criterion", "Criterion", labels=CRITERIA),
            Attribute("exclusion_reason", "Why not eligible", labels=EXCLUSION, order=tuple(EXCLUSION)),
        )),
        Dimension("License", ":material/license:", (LICENSE,)),
        Dimension("Downloads", ":material/download:", (DOWNLOADS,)),
    ),
    measures=(
        Measure("num_tags", "Tags", "sum"),
        Measure("num_branches", "Branches", "sum"),
        Measure("num_commits", "Commits", "sum"),
        Measure("num_tabular_commits", "Tabular commits", "sum"),
        Measure("num_versions_found", "Versions found", "sum"),
        Measure("n_versions", "Versions", "sum"),
        Measure("initial_n_files", "Initial files", "sum"),
        Measure("final_n_files", "Final files", "sum"),
        Measure("initial_size_bytes", "Initial size", "avg", "size"),
        Measure("final_size_bytes", "Final size", "avg", "size"),
        Measure("initial_n_rows", "Initial rows", "avg"),
        Measure("initial_n_columns", "Initial columns", "avg"),
    ),
    dates={"created_at": "Dataset creation"},
    over_time=("initial_n_rows", "initial_n_columns"),
    color="eligibility_criterion",
)
