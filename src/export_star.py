"""
Prepara les dades que es publiquen amb la interfície: només la capa gold del
magatzem (les dues estrelles i els marts), en un fitxer DuckDB petit i en CSV.
La pàgina publicada (`web/`) llegeix aquest DuckDB, i tots dos es poden descarregar.

Ús (sense xarxa; abans, `build_warehouse.py`):
  python export_star.py

Output:
  web/data/hf_star_schema.duckdb
  web/data/hf_star_schema_csv.zip: un CSV per taula
"""

import argparse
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
ZIP_DATE = (1980, 1, 1, 0, 0, 0)  # sempre la mateixa: les mateixes dades donen el mateix fitxer


def gold_tables(connection: duckdb.DuckDBPyConnection, catalog: str) -> list[str]:
    """
    :param connection: connexió amb el magatzem adjuntat.
    :param catalog: el nom amb què s'ha adjuntat.
    :return: les taules de la capa gold, per ordre alfabètic.
    """
    tables = connection.execute(
        "select table_name from duckdb_tables() where database_name = ? order by table_name", [catalog]).fetchall()
    return [name for (name,) in tables if name.startswith(GOLD_PREFIXES)]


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
                csv = os.path.join(folder, f"{table}.csv")
                connection.execute(f"copy target.{table} to '{csv}' (header)")
                with open(csv, "rb") as f:
                    archive.writestr(zipfile.ZipInfo(f"{table}.csv", ZIP_DATE), f.read(), zipfile.ZIP_DEFLATED)
            connection.execute("detach target")
        os.replace(new, path)
        os.replace(os.path.join(folder, "new.zip"), os.path.join(out_dir, f"{NAME}_csv.zip"))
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
