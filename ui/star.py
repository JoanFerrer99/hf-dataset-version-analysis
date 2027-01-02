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
# La pastilla "All" dels filtres: és la que hi ha triada quan no s'ha triat cap valor (T-80).
ALL = "__all__"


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

    def named(self, stat: str) -> str:
        """
        :param stat: `Total`, `Mean` o `Median`.
        :return: el nom amb l'estadístic (p.e. `Median rows` o, d'una versió, `Median rows, oldest version kept`).
        """
        version, _, name = self.label.rpartition(": ")
        name = name if name.startswith("Git") else name[0].lower() + name[1:]
        return f"{stat} {name}{f', {version.lower()}' if version else ''}"

    @property
    def title(self) -> str:
        """
        :return: el nom amb la seva agregació: `Total` o `Mean` (sempre dit així, mai *average*: T-79).
        """
        return self.named("Total" if self.agg == "sum" else "Mean")


@dataclass(frozen=True)
class Star:
    """
    :ivar key: identificador (va a les claus dels widgets).
    :ivar noun: què és una fila (`versions`, `datasets`).
    :ivar rows: consulta amb una fila per fet i una columna per atribut, mesura i data (un mart pla, T-70).
    :ivar dates: columna de data -> text; la primera és la de defecte.
    :ivar over_time: les mesures dels gràfics temporals.
    :ivar color: atribut (2 valors) que dona color a les línies dels gràfics temporals.
    :ivar color_missing: nom, als gràfics, de les files sense color (en gris); per defecte, el `missing`
        de l'atribut.
    :ivar eligible: condició SQL de les files elegibles; buida si totes ho són. Les ajudes diuen de quantes
        d'elles se sap cada mesura.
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
    eligible: str = ""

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


# Què és una versió d'un dataset: el criteri d'elegibilitat, a Datasets, i `version_kind`, a Versions, són el
# mateix (A = tag, B = commit), i es diuen igual a tot arreu.
CRITERIA = {"A": "Tag", "B": "Commit session"}
VERSION_KINDS = {"tag": "Tag", "commit": "Commit session"}
# La primera i l'última versió que es guarden no són per força la primera del repositori ni l'última que tindrà: els
# noms ho diuen (T-79). Al magatzem, les columnes es continuen dient `initial_*` i `final_*`.
OLDEST, LATEST = "Oldest version kept", "Latest version kept"
RESULTS = {"changed": "With differences", "no_changes": "No differences", "first_version": OLDEST,
           "not_compared": "Not compared", "unknown": "Unknown"}
POSITIONS = {"First": OLDEST, "Intermediate": "In between", "Last": LATEST}
HOW_VERSIONS = (
    "**Tag:** the maintainer marked at least two versions with Git tags. **Commit session:** there are not enough "
    "tags, so the commits that change tabular data are grouped when they are at most 24 hours apart, and each group "
    "is one version (its last commit). Either way, only the 10 most recent versions of a dataset are kept.")
# El desplegable de Datasets i Versions: com es troben les versions i què vol dir cada nom.
ABOUT_VERSIONS = (
    f"{HOW_VERSIONS}\n\n"
    "**Eligible:** a dataset with two or more versions whose tabular data changes between them. Some datasets have "
    "versions but are not eligible, because their tabular data never changes. Only the eligible ones are compared.\n\n"
    f"**{OLDEST}:** the oldest of those 10 at most. If the repository has more versions, it is not its first one.\n\n"
    f"**{LATEST}:** the most recent one when the dataset was sampled. The repository may have newer versions now.")
SEE_ABOUT = "See “How versions are found” at the top of the page."
ELIGIBILITY = {"Si": "Eligible", "NoElegible": "Not eligible", "Restringit": "Restricted access", "Unknown": "Unknown"}
# On s'atura cada dataset a la Fase 0 (`dim_eligibility.exclusion_reason`), en l'ordre dels filtres.
EXCLUSION = {
    "eligible": "Eligible",
    "no_tabular_files": "No tabular files",
    "too_many_commits": "More than 500 commits",
    "one_session": "All commits within 24 hours",
    "no_tabular_commits": "Too few tabular commits",
    "no_tabular_change": "Tabular data never changes",
    "restricted": "Restricted access",
    "error": "Error while reading it",
    "unknown": "Unknown",
}
# Els intervals k-means (`int_dataset_bins`): atribut -> (la columna de `mart_star_datasets` de què surt; com es diu;
# la seva unitat; sobre quins datasets es calculen).
BIN_SOURCES = {
    "downloads_bin": ("downloads", "downloads in the last 30 days", "count", "the whole sample"),
    "initial_size_bin": ("initial_size_bytes", "data size of the oldest version kept", "size", "the eligible datasets"),
    "final_size_bin": ("final_size_bytes", "data size of the latest version kept", "size", "the eligible datasets"),
    "initial_rows_bin": ("initial_n_rows", "rows of the oldest version kept", "count", "the eligible datasets"),
    "final_rows_bin": ("final_n_rows", "rows of the latest version kept", "count", "the eligible datasets"),
    "initial_columns_bin": ("initial_n_columns", "columns of the oldest version kept", "count", "the eligible datasets"),
    "final_columns_bin": ("final_n_columns", "columns of the latest version kept", "count", "the eligible datasets"),
    "n_versions_bin": ("n_versions", "versions kept", "count", "the eligible datasets"),
    "n_tabular_commits_bin": ("num_tabular_commits", "tabular commits", "count", "the eligible datasets"),
}
# Els nivells de la taxonomia (atribut -> expressió a `dim_kind_of_change`): un nivell només ofereix els
# valors que són a sota dels triats al de sobre (T-63).
TAXONOMY = {
    "dimensions": "dimension",
    "level_1": "level_1_code || ' ' || level_1",
    "level_2": "level_2_code || ' ' || level_2",
    "codes": "level_3_code || ' ' || level_3",
}

FIRST = "The oldest of the versions kept (10 at most) is not always the first one of the repository."
LAST = "The latest version is the most recent one when the dataset was sampled: there may be newer ones now."
EVERY_VERSION = "A file that is in three versions counts three times."
LISTED = "Empty when the list of files of the version could not be read."
READ = "Empty when the files could not be read, for example because they are too large."

# Un exemple dels tres nivells de la taxonomia.
LEVEL_KEYS = ("level_1", "level_2", "codes")
LEVELS_HELP = ("The categories of the taxonomy go from general to specific. For example, level 1: Columns Set (C200); "
               "level 2: Columns (C220); level 3: Extra column (C221).")

# `Unknown` és el membre de la dimensió (no en declara cap); `unknown`, el que alguns datasets hi escriuen.
LICENSE = Attribute("license", "License", kind="list", labels={"Unknown": "Not declared",
                                                               "unknown": "unknown (declared)"}, help=(
    "A dataset can declare several licenses: the values overlap, and a dataset counts in each of its "
    "licenses. Some datasets declare the word \"unknown\"; the others without a license are \"Not declared\"."))
OWNER = Attribute("owner", "Owner", kind="text", help=(
    "The user or organization that owns the dataset on Hugging Face: the part of its name before the slash."))
BINS = tuple(
    Attribute(key, label, order=("Few", "Medium", "Many") if key == "downloads_bin" else LEVELS)
    for key, label in (("downloads_bin", "Downloads"),
                       ("initial_size_bin", f"{OLDEST}: size"), ("final_size_bin", f"{LATEST}: size"),
                       ("initial_rows_bin", f"{OLDEST}: rows"), ("final_rows_bin", f"{LATEST}: rows"),
                       ("initial_columns_bin", f"{OLDEST}: columns"),
                       ("final_columns_bin", f"{LATEST}: columns"),
                       ("n_versions_bin", "Number of versions"), ("n_tabular_commits_bin", "Tabular commits")))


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
    rows="select * from mart_star_versions",
    dimensions=(
        Dimension("Dataset", ":material/database:", (
            OWNER,
            Attribute("created_year", "Creation year"),
            LICENSE,
            *BINS,
        )),
        Dimension("Differences", ":material/difference:", (
            Attribute("differences_status", "Result", labels=RESULTS, order=tuple(RESULTS)),
            Attribute("comparison_made", "Pair-wise comparison", labels={"made": "Made", "not_made": "Not made"},
                      order=("made", "not_made"), missing=f"{OLDEST} (nothing to compare)",
                      help="Made: the tables of this version were compared with those of the previous one. A "
                           "version can still have differences without it: those of its metadata files."),
            Attribute("dimensions", "Dimension", kind="list", missing="None (no differences)",
                      help="The dimensions of the v0.2 taxonomy: Related Information, Schema, Instances and "
                           "Storage."),
            Attribute("level_1", "Level 1 category", kind="list", parent="dimensions", missing="None (no differences)",
                      help=LEVELS_HELP),
            Attribute("level_2", "Level 2 category", kind="list", parent="level_1", missing="None (no differences)",
                      help=LEVELS_HELP),
            Attribute("codes", "Level 3 category", kind="list", parent="level_2", missing="None (no differences)",
                      help=LEVELS_HELP),
        )),
        Dimension("Commit time", ":material/calendar_month:", (
            *_time("commit"),
            Attribute("commit_day", "Day of the month"),
            Attribute("commit_hour", "Hour (UTC)"),
        )),
        Dimension("Kind of version", ":material/sell:", (
            Attribute("version_kind", "Kind of version", labels=VERSION_KINDS, help=HOW_VERSIONS),)),
        Dimension("Position", ":material/format_list_numbered:", (
            Attribute("version_position", "Position among the versions kept", labels=POSITIONS,
                      order=tuple(POSITIONS), help=f"{FIRST} {LAST}"),)),
    ),
    measures=(
        Measure("n_metadata_files", "Metadata files", "sum",
                help="Files that are not part of the data: the card (README), metadata, images... "
                     f"{EVERY_VERSION} {LISTED}"),
        Measure("n_data_files", "Data files", "sum", help="Files with the data: the ones that are compared. "
                                                          f"{EVERY_VERSION} {LISTED}"),
        Measure("session_commit_count", "Session commits", "sum",
                help="Commits of the work session that ends at each version (1 for a tag)."),
        Measure("n_rows", "Rows", "avg", help=f"Rows of the whole dataset at each selected version, not only at the "
                                              f"oldest or the latest one. {READ}"),
        Measure("n_columns", "Columns", "avg", help=f"Columns of the dataset at each selected version. {READ}"),
        Measure("metadata_size_bytes", "Metadata size", "avg", "size",
                help=f"Size of all the metadata files of each selected version. {LISTED}"),
        Measure("data_size_bytes", "Data size", "avg", "size",
                help=f"Size of all the data files of each selected version. {LISTED}"),
        Measure("conception_days", "Conception time", "avg", "days",
                help="Days since the previous version (empty for the oldest one kept)."),
        Measure("lifespan_days", "Lifespan", "avg", "days",
                help="Days until the next version (empty for the latest one kept)."),
    ),
    dates={"created_at": "Dataset creation", "commit_at": "Version commit"},
    over_time=("n_rows", "n_columns"),
    color="version_kind",
)

DATASETS = Star(
    key="datasets",
    noun="datasets",
    rows="select * from mart_star_datasets",
    dimensions=(
        Dimension("Owner", ":material/person:", (OWNER,)),
        Dimension("Creation date", ":material/calendar_month:", _time("created")),
        Dimension("Eligibility", ":material/verified:", (
            Attribute("eligibility", "Eligibility", labels=ELIGIBILITY, order=tuple(ELIGIBILITY)),
            Attribute("eligibility_criterion", "Kind of version", labels=CRITERIA, parent="eligibility",
                      missing="Not applicable (not eligible)", help=HOW_VERSIONS),
            Attribute("exclusion_reason", "Why not eligible", labels=EXCLUSION, order=tuple(EXCLUSION),
                      parent="eligibility", missing="Not applicable (eligible)",
                      help="The first condition that the dataset does not meet."),
        )),
        Dimension("License", ":material/license:", (LICENSE,)),
        Dimension("Profile", ":material/tune:", BINS),
        Dimension("Differences", ":material/difference:", (
            Attribute("dimensions", "Dimension", kind="list", missing="None",
                      help="A dataset is in a group if any of its versions has that difference with the previous one. "
                           "None: no difference was found, or the dataset is not eligible."),
            Attribute("level_1", "Level 1 category", kind="list", parent="dimensions", missing="None",
                      help=LEVELS_HELP),
            Attribute("level_2", "Level 2 category", kind="list", parent="level_1", missing="None",
                      help=LEVELS_HELP),
            Attribute("codes", "Level 3 category", kind="list", parent="level_2", missing="None",
                      help=LEVELS_HELP),
        )),
    ),
    measures=(
        Measure("num_tags", "Git tags", "sum",
                help="All the Git tags of the repository, whether or not they mark a version. Empty when the "
                     "repository could not be read."),
        Measure("num_branches", "Branches", "sum",
                help="Branches of the repository. Empty when the repository could not be read."),
        Measure("num_commits", "Commits", "sum",
                help="Commits on the main branch. Only read for the datasets with tabular files."),
        Measure("num_tabular_commits", "Tabular commits", "sum",
                help="Commits that change a tabular data file. Only read for the datasets that pass the first three "
                     "filters: tabular files, at most 500 commits, and commits more than 24 hours apart or two tags."),
        Measure("num_versions_found", "Versions found", "sum",
                help="All the versions found in the repository, before keeping the 10 most recent. A dataset with "
                     f"versions is not eligible if its tabular data never changes. {SEE_ABOUT}"),
        Measure("n_versions", "Versions kept", "sum",
                help="The versions used here: the 10 most recent at most, and only of the eligible datasets. Each "
                     "one is compared with the next. Empty when the Hub refused the requests to read them."),
        Measure("initial_n_files", f"{OLDEST}: files", "sum",
                help=f"Data files of the oldest version kept. {FIRST} {LISTED}"),
        Measure("final_n_files", f"{LATEST}: files", "sum",
                help=f"Data files of the latest version kept. {LAST} {LISTED}"),
        Measure("initial_size_bytes", f"{OLDEST}: size", "avg", "size",
                help=f"Data size of the oldest version kept. {FIRST} {LISTED}"),
        Measure("initial_n_rows", f"{OLDEST}: rows", "avg", help=f"Rows of the oldest version kept. {FIRST} {READ}"),
        Measure("initial_n_columns", f"{OLDEST}: columns", "avg",
                help=f"Columns of the oldest version kept. {FIRST} {READ}"),
        Measure("final_size_bytes", f"{LATEST}: size", "avg", "size",
                help=f"Data size of the latest version kept. {LAST} {LISTED}"),
        Measure("final_n_rows", f"{LATEST}: rows", "avg", help=f"Rows of the latest version kept. {LAST} {READ}"),
        Measure("final_n_columns", f"{LATEST}: columns", "avg",
                help=f"Columns of the latest version kept. {LAST} {READ}"),
    ),
    dates={"created_at": "Dataset creation"},
    over_time=("initial_n_rows", "initial_n_columns"),
    color="eligibility_criterion",
    color_missing="Not eligible",
    eligible="eligibility = 'Si'",
)
