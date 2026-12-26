"""
Prepara les dades que es publiquen amb la interfície: només la capa gold del
magatzem (les dues estrelles i els marts), en un DuckDB i en CSV per descarregar, i un DuckDB
més petit amb el que llegeix la pàgina publicada (`web/`).

Ús (sense xarxa; abans, `build_warehouse.py`):
  python export_star.py

Output:
  web/data/hf_star_schema.duckdb
  web/data/hf_star_schema_csv.zip: dos CSV desnormalitzats, un per estrella (versions.csv i datasets.csv)
  web/data/app.duckdb: només el que llegeix la interfície, perquè la pàgina carregui abans
  web/data/sizes.json: els bytes de cada fitxer un cop descomprimit, que es veuen al costat dels enllaços
"""

import argparse
import json
import logging
import os
import sys
import tempfile
import zipfile

import duckdb

import build_warehouse as bw

log = logging.getLogger(__name__)

WAREHOUSE = bw.WAREHOUSE
OUT_DIR = os.path.join(bw.REPO_ROOT, "web", "data")
NAME = "hf_star_schema"
GOLD_PREFIXES = ("dim_", "fact_", "mart_")
APP = "app.duckdb"
# Les taules que llegeix la interfície (`ui/data.py`): les úniques que baixa el navegador (T-74).
APP_TABLES = ("dim_kind_of_change", "mart_change_evidence", "mart_change_share", "mart_change_units",
              "mart_code_frequency", "mart_dataset_profile", "mart_funnel", "mart_star_datasets",
              "mart_star_versions", "mart_version_codes", "mart_version_detail")
APP_BLOCK_SIZE = 16_384  # el mínim de DuckDB: amb el normal (256 KB), les taules petites ocupen massa
ZIP_DATE = (1980, 1, 1, 0, 0, 0)  # sempre la mateixa: les mateixes dades donen el mateix fitxer

# Els CSV que es publiquen: un per estrella, amb el fet i tots els atributs de les seves dimensions en una sola
# taula (desnormalitzada), per obrir-los amb un full de càlcul. Les claus subrogades no hi són.
FLAT_CSV = {
    "versions": """
        select
            i.dataset_id, i.version_label, i.version_order, i.commit_sha, i.commit_date,
            k.version_kind, o.version_position,
            x.differences_status, x.comparison_status, x.differences, x.dimensions, x.level_1_categories,
            x.code_origins,
            r.run_id, r.run_date, r.origin as run_origin,
            d.owner, d.created_at, d.license, d.eligibility_criterion, d.downloads, d.downloads_bin,
            d.initial_size_bin, d.final_size_bin, d.initial_rows_bin, d.final_rows_bin, d.initial_columns_bin,
            d.final_columns_bin, d.n_versions_bin, d.n_tabular_commits_bin,
            v.conception_days, v.lifespan_days, v.n_metadata_files, v.metadata_size_bytes, v.n_data_files,
            v.data_size_bytes, v.session_commit_count, v.n_rows, v.n_columns
        from source.fact_version as v
        inner join source.mart_version_detail as i on i.version_key = v.version_key
        inner join source.dim_dataset as d on d.dataset_key = v.dataset_key
        inner join source.dim_run as r on r.run_key = v.run_key
        inner join source.dim_differences as x on x.differences_key = v.differences_key
        inner join source.dim_version_kind as k on k.version_kind_key = v.version_kind_key
        inner join source.dim_version_position as o on o.version_position_key = v.version_position_key
        order by i.dataset_id, i.version_order
    """,
    "datasets": """
        select
            d.dataset_id, w.owner, t.hour_start as created_at, e.eligibility, e.eligibility_criterion,
            e.exclusion_reason, l.license, l.n_licenses, d.downloads, p.downloads_bin, p.initial_size_bin,
            p.final_size_bin, p.initial_rows_bin, p.final_rows_bin, p.initial_columns_bin, p.final_columns_bin,
            p.n_versions_bin, p.n_tabular_commits_bin,
            r.run_id, r.run_date, r.origin as run_origin,
            f.num_tags, f.num_branches, f.num_commits, f.num_tabular_commits, f.num_versions_found, f.n_versions,
            f.initial_n_files, f.final_n_files, f.initial_size_bytes, f.final_size_bytes, f.initial_n_rows,
            f.final_n_rows, f.initial_n_columns, f.final_n_columns
        from source.fact_dataset as f
        inner join source.dim_dataset as d on d.dataset_key = f.dataset_key
        inner join source.dim_owner as w on w.owner_key = f.owner_key
        inner join source.dim_time as t on t.time_key = f.creation_time_key
        inner join source.dim_eligibility as e on e.eligibility_key = f.eligibility_key
        inner join source.dim_license as l on l.license_key = f.license_key
        inner join source.dim_dataset_profile as p on p.dataset_profile_key = f.dataset_profile_key
        inner join source.dim_run as r on r.run_key = f.run_key
        order by d.dataset_id
    """,
}


def gold_tables(connection: duckdb.DuckDBPyConnection, catalog: str) -> list[str]:
    """
    :param connection: connexió amb el magatzem adjuntat.
    :param catalog: el nom amb què s'ha adjuntat.
    :return: les taules de la capa gold, per ordre alfabètic.
    """
    tables = connection.execute(
        "select table_name from duckdb_tables() where database_name = ? order by table_name", [catalog]).fetchall()
    return [name for (name,) in tables if name.startswith(GOLD_PREFIXES)]


def write_sizes(out_dir: str = OUT_DIR) -> None:
    """
    Escriu `sizes.json`: els bytes del DuckDB i de cada CSV de dins del zip, un cop extret.

    :param out_dir: on són els fitxers.
    """
    sizes = {f"{NAME}.duckdb": os.path.getsize(os.path.join(out_dir, f"{NAME}.duckdb"))}
    with zipfile.ZipFile(os.path.join(out_dir, f"{NAME}_csv.zip")) as z:
        sizes |= {info.filename: info.file_size for info in z.infolist()}
    with open(os.path.join(out_dir, "sizes.json"), "w", encoding="utf-8") as f:
        json.dump(sizes, f, indent=2)
        f.write("\n")


def export(warehouse: str = WAREHOUSE, out_dir: str = OUT_DIR) -> list[str]:
    """
    Escriu els fitxers que es publiquen (se substitueixen si ja hi són).

    :param warehouse: el magatzem.
    :param out_dir: on s'escriuen.
    :return: les taules exportades.
    :raises FileNotFoundError: si no hi ha el magatzem.
    """
    if not os.path.exists(warehouse):
        raise FileNotFoundError(f"No hi ha cap magatzem a {warehouse}: cal executar abans build_warehouse.py")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{NAME}.duckdb")
    with tempfile.TemporaryDirectory(dir=out_dir) as folder:
        new = os.path.join(folder, "new.duckdb")
        with duckdb.connect() as connection, \
                zipfile.ZipFile(os.path.join(folder, "new.zip"), "w", zipfile.ZIP_DEFLATED) as archive:
            connection.execute(f"attach '{warehouse}' as source (read_only)")
            connection.execute(f"attach '{new}' as target")
            tables = gold_tables(connection, "source")
            for table in tables:
                connection.execute(f"create table target.{table} as from source.{table}")
            app = os.path.join(folder, APP)
            connection.execute(f"attach '{app}' as app (block_size {APP_BLOCK_SIZE})")
            for table in APP_TABLES:
                # la clau dels datasets no la fa servir cap consulta, i és un md5 que no es comprimeix
                columns = "* exclude (dataset_key)" if table == "mart_star_datasets" else "*"
                connection.execute(f"create table app.{table} as select {columns} from source.{table}")
            connection.execute("detach app")
            for name, sql in FLAT_CSV.items():
                csv = os.path.join(folder, f"{name}.csv")
                connection.execute(f"copy ({sql}) to '{csv}' (header)")
                with open(csv, "rb") as f:
                    archive.writestr(zipfile.ZipInfo(f"{name}.csv", ZIP_DATE), f.read(), zipfile.ZIP_DEFLATED)
            connection.execute("detach target")
        os.replace(new, path)
        os.replace(app, os.path.join(out_dir, APP))
        os.replace(os.path.join(folder, "new.zip"), os.path.join(out_dir, f"{NAME}_csv.zip"))
    write_sizes(out_dir)
    return tables


def main(argv: list[str]) -> int:
    """
    :param argv: arguments de la CLI, sense el nom del programa.
    :return: codi de sortida.
    """
    parser = argparse.ArgumentParser(description="Exporta la capa gold del magatzem per publicar-la.")
    parser.add_argument("--warehouse", default=WAREHOUSE, help="El magatzem.")
    args = parser.parse_args(argv)
    tables = export(args.warehouse)
    log.info(f"{len(tables)} taules escrites a {OUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
