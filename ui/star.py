"""
El model de les dues estrelles per a la interfície: quines dimensions (amb els
seus atributs) i quines mesures té cada una. Les pàgines i les consultes surten
d'aquí: un atribut o una mesura nous es declaren en aquest fitxer i ja tenen
filtre, gràfic i taula. Els textos són els que es veuen, en anglès.
"""

from dataclasses import dataclass, field

LEVELS = ("Low", "Medium", "High")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
QUARTERS = {q: f"Q{q}" for q in range(1, 5)}
# El valor dels filtres per a les files sense valor (p.e. el membre `Unknown` d'una dimensió): així, triar
# tots els valors d'un atribut dona sempre el total.
MISSING = "__missing__"


@dataclass(frozen=True)
class Attribute:
    """
    Un atribut d'una dimensió: un filtre i una manera d'agrupar.

    :ivar key: columna de les files de l'estrella (`Star.rows`).
    :ivar label: el nom que es veu.
    :ivar kind: `choice` (un valor per fila), `list` (una llista per fila) o `text` (es cerca, té massa valors).
    :ivar labels: valor -> text que es veu.
    :ivar order: ordre dels valors; si és buit, l'ordre natural.
    :ivar parent: l'atribut de sobre a la jerarquia: si s'hi ha triat algun valor, aquest atribut només
        ofereix els que hi van a sota.
    :ivar help: explicació del filtre (el "?").
    :ivar missing: com es diu el valor de les files que no en tenen.
    """

    key: str
    label: str
    kind: str = "choice"
    labels: dict = field(default_factory=dict, hash=False)
    order: tuple = ()
    parent: str = ""
    help: str = ""
    missing: str = "Unknown"

    def text(self, value) -> str:
        """
        :param value: un valor de l'atribut.
        :return: com es veu.
        """
        if isinstance(value, str) and value == MISSING:
            return self.missing
        return str(self.labels.get(value, value))


@dataclass(frozen=True)
class Dimension:
    """
    :ivar label: el nom que es veu.
    :ivar icon: icona Material del seu filtre.
    :ivar attributes: els seus atributs, de dalt a baix de la jerarquia.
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
    :ivar help: què és (el "?" de la xifra).
    """

    key: str
    label: str
    agg: str
    unit: str = "count"
    help: str = ""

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
    :ivar color: atribut (2 valors) que dona color a les línies dels gràfics temporals.
    :ivar color_missing: nom, als gràfics, de les files sense color (en gris); per defecte, el `missing`
        de l'atribut.
    """

    key: str
    noun: str
    rows: str
    dimensions: tuple[Dimension, ...]
    measures: tuple[Measure, ...]
    dates: dict = field(hash=False)
    over_time: tuple[str, ...] = ()
    color: str = ""
    color_missing: str = ""

    @property
    def attributes(self) -> dict[str, Attribute]:
        """
        :return: clau -> atribut, de totes les dimensions.
        """
        return {a.key: a for d in self.dimensions for a in d.attributes}

    def ancestors(self, key: str) -> list[str]:
        """
        :param key: clau d'un atribut.
        :return: els atributs de sobre a la jerarquia, del pare cap amunt.
        """
        found, parent = [], self.attributes[key].parent
        while parent:
            found.append(parent)
            parent = self.attributes[parent].parent
        return found

    def measure(self, key: str) -> Measure:
        """
        :param key: clau d'una mesura.
        :return: la mesura.
        """
        return next(m for m in self.measures if m.key == key)


CRITERIA = {"A": "A: tags", "B": "B: commit sessions"}
ELIGIBILITY = {"Si": "Eligible", "NoElegible": "Not eligible", "Restringit": "Restricted (403)", "Unknown": "Unknown"}
# On s'atura cada dataset a la Fase 0 (`dim_eligibility.exclusion_reason`), en l'ordre dels filtres.
EXCLUSION = {
    "eligible": "Eligible",
    "no_tabular_files": "No tabular files",
    "too_many_commits": "More than 500 commits",
    "one_session": "All commits within 24 hours",
    "no_tabular_commits": "Too few tabular commits",
    "no_tabular_change": "Tabular data never changes",
    "restricted": "Restricted (403)",
    "error": "Error",
    "unknown": "Unknown",
}
# Qui va fer l'execució d'on surt la fila, o la carpeta d'on surt un codi (T-64).
ORIGINS = ("Joan", "MLEvol")
# Els intervals k-means (`int_dataset_bands`): atribut -> (la mesura de què surt, al magatzem; com es diu;
# la seva unitat; sobre quins datasets es calculen).
BAND_SOURCES = {
    "downloads_band": ("d.downloads", "downloads in the last 30 days", "count", "the whole sample"),
    "initial_size_band": ("f.initial_size_bytes", "initial data size", "size", "the eligible datasets"),
    "initial_rows_band": ("f.initial_n_rows", "initial rows", "count", "the eligible datasets"),
    "initial_columns_band": ("f.initial_n_columns", "initial columns", "count", "the eligible datasets"),
    "n_versions_band": ("f.n_versions", "versions kept", "count", "the eligible datasets"),
    "n_tabular_commits_band": ("f.num_tabular_commits", "tabular commits", "count", "the eligible datasets"),
}
# Els nivells de la taxonomia (atribut -> expressió a `dim_kind_of_change`): un nivell només ofereix els
# valors que són a sota dels triats al de sobre (T-63).
TAXONOMY = {
    "dimensions": "dimension",
    "level_1": "level_1_code || ' ' || level_1",
    "level_2": "level_2_code || ' ' || level_2",
    "codes": "level_3_code || ' ' || level_3",
}

LICENSE = Attribute("license", "License", kind="list", help=(
    "A dataset can declare several licenses: the values overlap, and a dataset counts in each of its "
    "licenses. Unknown: no license declared."))
OWNER = Attribute("owner", "Author", kind="text")
BANDS = tuple(
    Attribute(key, label, order=("Few", "Medium", "Many") if key == "downloads_band" else LEVELS)
    for key, label in (("downloads_band", "Downloads"), ("initial_size_band", "Initial size"),
                       ("initial_rows_band", "Initial rows"), ("initial_columns_band", "Initial columns"),
                       ("n_versions_band", "Number of versions"), ("n_tabular_commits_band", "Tabular commits")))


def _time(prefix: str) -> tuple[Attribute, ...]:
    """Any, trimestre i mes, genèrics (el trimestre té 4 valors), i cadascun sota l'anterior."""
    return (Attribute(f"{prefix}_year", "Year"),
            Attribute(f"{prefix}_quarter", "Quarter", labels=QUARTERS, order=tuple(QUARTERS),
                      parent=f"{prefix}_year"),
            Attribute(f"{prefix}_month", "Month", labels=dict(enumerate(MONTHS, 1)), order=tuple(range(1, 13)),
                      parent=f"{prefix}_quarter"))


VERSIONS = Star(
    key="versions",
    noun="versions",
    rows="""
        select
            v.version_key,
            d.dataset_id,
            t.hour_start as commit_at,
            d.created_at,
            d.owner,
            coalesce(string_split(d.license, ','), ['Unknown']) as license,
            d.eligibility_criterion,
            d.downloads_band,
            d.initial_size_band,
            d.initial_rows_band,
            d.initial_columns_band,
            d.n_versions_band,
            d.n_tabular_commits_band,
            year(d.created_at) as created_year,
            t.year as commit_year,
            t.quarter as commit_quarter,
            t.month as commit_month,
            t.day as commit_day,
            t.hour as commit_hour,
            k.version_kind,
            o.version_position,
            x.differences,
            x.differences_status,
            case
                when x.comparison_status in ('ok', 'identical_content') then 'made'
                when x.differences_status <> 'first_version' then 'not_made'
            end as comparison_made,
            string_split(x.code_origins, ', ') as code_origins,
            r.origin,
            c.dimensions,
            c.level_1,
            c.level_2,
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
        inner join dim_version_position as o on o.version_position_key = v.version_position_key
        inner join dim_differences as x on x.differences_key = v.differences_key
        inner join dim_time as t on t.time_key = v.commit_time_key
        inner join dim_run as r on r.run_key = v.run_key
        left join (
            select
                listed.differences_key,
                list_sort(list(distinct kinds.dimension)) as dimensions,
                list_sort(list(distinct kinds.level_1_code || ' ' || kinds.level_1)) as level_1,
                list_sort(list(distinct kinds.level_2_code || ' ' || kinds.level_2)) as level_2,
                list_sort(list(distinct kinds.level_3_code || ' ' || kinds.level_3)) as codes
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
            *BANDS,
        )),
        Dimension("Differences", ":material/difference:", (
            Attribute("differences_status", "Result", labels={
                "changed": "Changed", "no_changes": "No changes", "first_version": "First version",
                "not_compared": "Not compared", "unknown": "Unknown"},
                order=("changed", "no_changes", "first_version", "not_compared", "unknown")),
            Attribute("comparison_made", "Pair-wise comparison", labels={"made": "Made", "not_made": "Not made"},
                      order=("made", "not_made"), missing="First version (nothing to compare)",
                      help="Made: Phase 2 compared the tables of this version with the previous one. A version "
                           "can still have changes without it: the MLEvol codes of the metadata files."),
            Attribute("dimensions", "Dimension", kind="list", missing="None (no changes)",
                      help="The dimensions of the v0.1 taxonomy: Related Information, Schema, Instances and "
                           "Storage."),
            Attribute("level_1", "Level 1 category", kind="list", parent="dimensions", missing="None (no changes)"),
            Attribute("level_2", "Level 2 category", kind="list", parent="level_1", missing="None (no changes)"),
            Attribute("codes", "Level 3 category", kind="list", parent="level_2", missing="None (no changes)"),
        )),
        Dimension("Commit time", ":material/calendar_month:", (
            *_time("commit"),
            Attribute("commit_day", "Day of the month"),
            Attribute("commit_hour", "Hour (UTC)"),
        )),
        Dimension("Kind of version", ":material/sell:", (
            Attribute("version_kind", "Kind of version", labels={"tag": "Tag", "commit": "Commit session"}),)),
        Dimension("Position", ":material/format_list_numbered:", (
            Attribute("version_position", "Position in the history", order=("First", "Intermediate", "Last")),)),
        Dimension("Origin", ":material/group:", (
            Attribute("origin", "Run origin", order=ORIGINS, help="Who made the run the version comes from."),
            Attribute("code_origins", "Code origin", kind="list", order=ORIGINS, missing="None (no changes)",
                      help="Who made the folder each change code comes from: the runs, and the MLEvol tool for "
                           "the metadata codes."),
        )),
    ),
    measures=(
        Measure("n_metadata_files", "Metadata files", "sum",
                help="Files of the version that are not part of the dataset: the card (README), metadata, "
                     "images..."),
        Measure("n_data_files", "Data files", "sum", help="Files of the dataset at this version: the ones Phase 2 "
                                                          "compares."),
        Measure("session_commit_count", "Session commits", "sum",
                help="Commits of the work session that ends at this version (1 for a tag)."),
        Measure("n_rows", "Rows", "avg", help="Rows of the dataset at this version, as Phase 2 read it (empty if "
                                              "it was not read)."),
        Measure("n_columns", "Columns", "avg", help="Columns of the dataset at this version, as Phase 2 read it."),
        Measure("metadata_size_bytes", "Metadata size", "avg", "size", help="Size of the metadata files."),
        Measure("data_size_bytes", "Data size", "avg", "size", help="Size of the data files."),
        Measure("conception_days", "Conception time", "avg", "days",
                help="Days since the previous version (empty for the first one)."),
        Measure("lifespan_days", "Lifespan", "avg", "days",
                help="Days until the next version (empty for the last one)."),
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
            d.dataset_id,
            t.hour_start as created_at,
            w.owner,
            t.year as created_year,
            t.quarter as created_quarter,
            t.month as created_month,
            e.eligibility,
            e.eligibility_criterion,
            nullif(e.exclusion_reason, 'eligible') as exclusion_reason,
            l.licenses as license,
            p.downloads_band,
            p.initial_size_band,
            p.initial_rows_band,
            p.initial_columns_band,
            p.n_versions_band,
            p.n_tabular_commits_band,
            r.origin,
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
        inner join dim_time as t on t.time_key = f.creation_time_key
        inner join dim_license as l on l.license_key = f.license_key
        inner join dim_dataset_profile as p on p.dataset_profile_key = f.dataset_profile_key
        inner join dim_run as r on r.run_key = f.run_key
    """,
    dimensions=(
        Dimension("Author", ":material/person:", (OWNER,)),
        Dimension("Creation date", ":material/calendar_month:", _time("created")),
        Dimension("Eligibility", ":material/verified:", (
            Attribute("eligibility", "Eligibility", labels=ELIGIBILITY, order=tuple(ELIGIBILITY)),
            Attribute("eligibility_criterion", "Criterion", labels=CRITERIA, parent="eligibility",
                      missing="Not applicable (not eligible)"),
            Attribute("exclusion_reason", "Why not eligible", labels=EXCLUSION, order=tuple(EXCLUSION),
                      parent="eligibility", missing="Not applicable (eligible)",
                      help="The Phase 0 filter where the dataset stopped."),
        )),
        Dimension("License", ":material/license:", (LICENSE,)),
        Dimension("Profile", ":material/tune:", BANDS),
        Dimension("Origin", ":material/group:", (
            Attribute("origin", "Run origin", order=ORIGINS, help="Who made the run the dataset comes from."),)),
    ),
    measures=(
        Measure("num_tags", "Tags", "sum", help="Tags of the repository."),
        Measure("num_branches", "Branches", "sum", help="Branches of the repository."),
        Measure("num_commits", "Commits", "sum", help="Commits on the main branch (read for the datasets with "
                                                      "tabular files)."),
        Measure("num_tabular_commits", "Tabular commits", "sum", help="Commits that change a tabular data file."),
        Measure("num_versions_found", "Versions found", "sum",
                help="Versions Phase 0 found (tags for criterion A, commit sessions for B), before keeping the 10 "
                     "most recent."),
        Measure("n_versions", "Versions kept", "sum",
                help="Versions in the warehouse: the 10 most recent at most. Each one is compared with the next."),
        Measure("initial_n_files", "Initial files", "sum", help="Data files of the first version kept."),
        Measure("final_n_files", "Final files", "sum", help="Data files of the last version kept."),
        Measure("initial_size_bytes", "Initial size", "avg", "size", help="Data size of the first version kept."),
        Measure("final_size_bytes", "Final size", "avg", "size", help="Data size of the last version kept."),
        Measure("initial_n_rows", "Initial rows", "avg", help="Rows of the first version kept, as Phase 2 read it."),
        Measure("initial_n_columns", "Initial columns", "avg",
                help="Columns of the first version kept, as Phase 2 read it."),
    ),
    dates={"created_at": "Dataset creation"},
    over_time=("initial_n_rows", "initial_n_columns"),
    color="eligibility_criterion",
    color_missing="Not eligible",
)
