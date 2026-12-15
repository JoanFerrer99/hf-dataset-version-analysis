"""
Tots els llindars i les opcions del motor, en un sol lloc.

Cada camp porta el valor per defecte i explica què fa el motor amb ell. El
perquè de les opcions és a `docs/decisions_tfg.txt` (T-20). Per provar uns
altres valors sense tocar el codi: `dataclasses.replace(DEFAULT_CONFIG, alpha=0.05)`.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class EngineConfig:
    # --- Pas 1: quins fitxers formen el dataset ------------------------------
    formats: tuple[str, ...] = ("csv", "tsv", "parquet", "jsonl", "json")
    """Formats tabulars. Només els fitxers d'aquests formats són dades. Si una
    revisió en té de més d'un, tots formen el dataset (decisió T-44). El
    pipeline els llegeix de `config/formats.toml` o, per a una execució, de
    `--formats` (decisions T-36 i T-42)."""
    max_dataset_bytes: int = 500 * 1024**2
    """Mida màxima del dataset, sumant tots els seus fitxers de la versió
    antiga i de la nova. Per sobre, no es descarrega ni es compara: la
    comparació queda amb l'estat `too_large` i sense cap codi. A la Fase 2 és
    un paràmetre de l'execució (`--max-dataset-mb`, en MB; decisió T-35)."""
    max_memory_bytes: int | None = None
    """Memòria real màxima d'una comparació (decisió T-59). Si n'hi ha, cada
    parella es compara en un procés fill (`memory.run_with_memory_limit`), i
    si el fill en necessita més, s'atura i la comparació queda amb l'estat
    `memory_error`. `None`: al mateix procés, sense límit. A la Fase 2 és un
    paràmetre de l'execució (`--max-memory-mb`, per defecte 6.144 MB)."""

    # --- Pas 2: llegir el dataset ---------------------------------------------
    missing_tokens: tuple[str, ...] = ("", "?", "NA", "N/A", "n/a", "NaN", "nan", "null", "NULL", "None", "none", "-")
    """Valors que es llegeixen com a absents (comparats després de treure espais)."""
    text_min_distinct_share: float = 0.5
    """Una columna de text es tracta com a text lliure, i no com a categòrica,
    si almenys aquesta proporció dels seus valors són diferents..."""
    text_min_mean_length: float = 30.0
    """... i els valors fan, de mitjana, almenys aquests caràcters."""

    # --- Pas 3a/3c: aparellar columnes --------------------------------------
    column_match_min_validity: float = 0.95
    """Proporció de files aparellades que una explicació (identitat, bijecció, transformació) ha de reproduir."""
    numeric_rel_tolerance: float = 1e-6
    """Tolerància relativa per considerar iguals dos valors numèrics."""
    min_explained_rows: int = 5
    """Files canviades mínimes per atribuir un canvi de valors a una transformació (C322) o a una divisió de
    categoria (C312 `split`); per sota, són edicions de cel·les."""
    same_column_min_shared_values: float = 0.5
    """Renom sobre una altra mostra de files: proporció mínima dels valors distints nous que ja hi eren
    (columna amb ≥ 20 valors distints), a més de no canviar de distribució (`c530_min_distance`)."""
    mostly_null_share: float = 0.8
    """C222 `mostly_null`: proporció de nuls a la columna eliminada."""

    # --- Pas 3b: aparellar files --------------------------------------------
    edited_row_min_agreement: float = 0.5
    """Dues files que no són idèntiques encara poden ser la mateixa fila amb
    alguna cel·la editada, si coincideixen en almenys aquesta proporció de les
    columnes que serveixen per aparellar. Si no hi arriben, la fila antiga
    compta com a eliminada (C422) i la nova com a afegida (C421)."""
    key_min_overlap: float = 0.5
    """Una columna és clau si és única i no nul·la a les dues versions i comparteix aquesta proporció de valors."""
    max_pairing_columns: int = 40
    """Límit de columnes per a l'aparellament per "totes menys una"."""
    row_subtype_min_validity: float = 0.9
    """Validesa mínima per assignar un subtipus de fila (`outlier`, `predicate`...)."""
    max_rule_rows: int = 100_000
    """C422 `predicate`: màxim de files conservades amb què s'entrena la regla.
    Si n'hi ha més, se n'agafa una mostra (amb pes, perquè la precisió es
    mesuri igual): amb la taula sencera, una de milions de files no cap a la
    memòria."""

    # --- Pas 4: detectar els canvis -----------------------------------------
    missing_by_cell: bool = True
    """C510/C520 es compten cel·la a cel·la a les files aparellades: una cel·la
    que passa de tenir valor a estar buida és C510, i una que passa de buida a
    tenir valor, C520 (en una mateixa columna poden sortir tots dos). No són
    canvis de valor (C312/C322). Amb `False`, només es mira el percentatge net
    de buits de la columna a les files aparellades: C510 si puja, C520 si baixa
    (decisió T-43)."""
    kind_change_by_old_kind: bool = True
    """Quan una columna passa de categòrica a numèrica, o al revés, el codi es
    tria pel tipus que tenia a la versió antiga: C311 si era categòrica, C321
    si era numèrica. Amb `False`, es triaria pel tipus nou."""
    report_representation: bool = True
    """Els canvis que només afecten com s'escriuen els valors d'una columna
    numèrica (coma decimal, notació científica) es reporten com a C323 (format
    d'una columna numèrica), en lloc d'amagar-los. Els espais o les majúscules en una
    categòrica (C312 `representation`) es reporten sempre. Canviar el símbol
    que vol dir "absent" no es reporta mai."""
    transformation_suppresses_c530: bool = True
    """Si els valors nous d'una columna s'expliquen a partir dels antics amb una
    fórmula (C322: multiplicar per un factor, logaritme, min-max,
    estandardització...) o amb soroll afegit, no s'hi afegeix també un canvi de
    distribució (C530)."""

    missing_min_rate_delta: float = 0.01
    """C510/C520 sense files aparellades: diferència mínima de proporció de buits
    de la columna sencera (efecte), a més de la prova estadística."""
    correlation_min_delta: float = 0.1
    """C530 `correlation`: canvi mínim de correlació entre dues columnes (|Δ|)."""
    correlation_max_columns: int = 30
    """C530 `correlation`: màxim de columnes considerades (parells = n·(n-1)/2)."""
    c530_min_distance: float = 0.1
    """C530 `distribution`: distància mínima entre distribucions (KS per a numèriques, variació total per a
    categòriques).
    També decideix si una columna reanomenada sobre una altra mostra de files té la mateixa distribució (C223).
    A la Fase 2 és un paràmetre de l'execució (`--min-distribution-distance`; decisió T-40)."""
    alpha: float = 0.01
    """Nivell de significació de les proves (filtre secundari: decideix la mida d'efecte)."""


DEFAULT_CONFIG = EngineConfig()
