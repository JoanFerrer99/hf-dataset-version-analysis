"""
Fase 3: carrega una execució (`data/run_<id>/`) al magatzem (DuckDB + dbt,
`docs/architecture.md`, secció 10).

El magatzem és un sol fitxer, `data/warehouse/hf_changes.duckdb`, que guarda
les files de totes les execucions carregades (els models `history`, T-49).
Carregar-ne una hi afegeix les seves files, o les substitueix si ja hi eren, i
torna a calcular la mostra actual i les estrelles: les altres execucions no es
tornen a llegir ni s'esborren. El crida `run_pipeline.py` després de la Fase 2,
i també es pot executar sol. Les carpetes de les execucions no es toquen mai.

Només s'hi carreguen execucions fetes amb el criteri d'elegibilitat actual
(`has_current_criterion`, T-60): barrejar-ne de diferents donaria una proporció
d'elegibles que no és la de cap criteri.

Els codis de metadades i emmagatzematge (C0xx, C1xx, C6xx, C7xx) venen de
l'eina de MLEvol, en una carpeta a part (`data/metadata_<id>/`, amb
`change_classification.csv` i, si n'hi ha, `change_evidence.csv`). S'afegeixen
als codis de les comparacions que ja hi ha al magatzem, sense substituir-los.

Ús:
  python build_warehouse.py --run-dir ../data/run_1            # afegeix una execució
  python build_warehouse.py --metadata-dir ../data/metadata_1   # afegeix els codis de MLEvol
  python build_warehouse.py --rebuild                           # el torna a fer amb tot el de data/

Output:
  data/warehouse/hf_changes.duckdb
"""

import argparse
import csv
import glob
import json
import logging
import os
import shutil
import subprocess
import sys

import duckdb

import eligibility_scan as es

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PROJECT_DIR = os.path.join(REPO_ROOT, "warehouse")
DATA_DIR = os.path.join(REPO_ROOT, "data")
WAREHOUSE_DIR = os.path.join(DATA_DIR, "warehouse")
WAREHOUSE = os.path.join(WAREHOUSE_DIR, "hf_changes.duckdb")
REQUIRED_FILES = ("eligibility_report.csv", "funnel_summary.json", "versions.csv", "change_classification.csv",
                  "comparison_status.csv")
TAXONOMY = os.path.join(PROJECT_DIR, "seeds", "taxonomy.csv")
METADATA_DIMENSIONS = ("Related Information", "Storage")
"""Les dimensions de la taxonomia que detecta l'eina de MLEvol; la resta són del motor."""
MAX_REPEATED_LOGGED = 20
"""Quants datasets que no coincideixen entre execucions es detallen al log."""


def warehouse_path(run_dir: str) -> str:
    """
    :param run_dir: carpeta de l'execució.
    :return: un magatzem només per a aquesta execució (`data/warehouse/run_<id>.duckdb`), per a les proves.
    """
    return os.path.join(WAREHOUSE_DIR, f"{os.path.basename(os.path.abspath(run_dir))}.duckdb")


def missing_files(run_dir: str) -> list[str]:
    """
    :param run_dir: carpeta de l'execució.
    :return: els fitxers de les Fases 0-2 que no hi són (`failures.csv` és opcional).
    """
    return [f for f in REQUIRED_FILES if not os.path.exists(os.path.join(run_dir, f))]


def run_dirs(data_dir: str = DATA_DIR) -> list[str]:
    """
    :param data_dir: carpeta amb les execucions.
    :return: les carpetes `run_<id>`, per ordre d'id.
    """
    found = [d for d in os.listdir(data_dir) if d.startswith("run_") and d[4:].isdigit()]
    return [os.path.join(data_dir, d) for d in sorted(found, key=lambda d: int(d[4:]))]


def report_path(run_dir: str) -> str | None:
    """
    :param run_dir: carpeta d'una execució.
    :return: el report d'elegibilitat, es digui com es digui (les antigues hi posen la mida i l'id), o `None`.
    """
    return next(iter(sorted(glob.glob(os.path.join(run_dir, "eligibility_report*.csv")))), None)


def run_summary(run_dir: str) -> dict:
    """
    :param run_dir: carpeta d'una execució.
    :return: el resum de l'embut (`funnel_summary*.json`), o buit si no en té.
    """
    path = next(iter(sorted(glob.glob(os.path.join(run_dir, "funnel_summary*.json")))), None)
    if path is None:
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def has_current_criterion(run_dir: str) -> bool:
    """
    :param run_dir: carpeta d'una execució.
    :return: si la Fase 0 es va fer amb el criteri d'elegibilitat actual: el mateix buit entre sessions i
        els mateixos límits de commits i de versions, que cada execució desa al resum.
    """
    summary = run_summary(run_dir)
    return (summary.get("session_gap_hours"), summary.get("max_commits"), summary.get("max_versions")) == (
        es.MIN_SUBSTANTIVE_GAP_HOURS, es.MAX_COMMITS, es.MAX_VERSIONS)


def metadata_dirs(data_dir: str = DATA_DIR) -> list[str]:
    """
    :param data_dir: carpeta amb les execucions.
    :return: les carpetes `metadata_<id>` de l'eina de MLEvol, per ordre d'id.
    """
    found = [d for d in os.listdir(data_dir) if d.startswith("metadata_") and d[9:].isdigit()]
    return [os.path.join(data_dir, d) for d in sorted(found, key=lambda d: int(d[9:]))]


def metadata_codes() -> set[str]:
    """
    :return: els codis de la taxonomia que detecta l'eina de MLEvol.
    """
    with open(TAXONOMY, encoding="utf-8", newline="") as f:
        return {row["code"] for row in csv.DictReader(f) if row["dimension"] in METADATA_DIMENSIONS}


def dbt_executable() -> str:
    """
    :return: el `dbt` del mateix entorn que aquest Python (venv o imatge Docker; `dbt.exe` a
        Windows), o el del PATH.
    """
    return shutil.which("dbt", path=os.path.dirname(sys.executable)) or shutil.which("dbt") or "dbt"


def _dbt(args: list[str], run_dir: str, warehouse: str) -> None:
    """
    Executa una ordre de dbt sobre una execució.

    :param args: l'ordre i les opcions (p.e. `["build"]`).
    :param run_dir: carpeta de l'execució (variable `run_dir`).
    :param warehouse: el fitxer del magatzem.
    :raises subprocess.CalledProcessError: si falla algun model o algun test.
    """
    variables = {"run_dir": run_dir}
    command = [dbt_executable(), *args, "--project-dir", PROJECT_DIR, "--profiles-dir", PROJECT_DIR,
               "--vars", json.dumps(variables)]
    subprocess.run(command, cwd=REPO_ROOT, env={**os.environ, "WAREHOUSE_PATH": warehouse}, check=True)


def _check(run_dir: str) -> str:
    """
    :param run_dir: carpeta de l'execució.
    :return: la carpeta, absoluta.
    :raises FileNotFoundError: si li falta algun fitxer de les Fases 0-2.
    :raises ValueError: si es va fer amb un altre criteri d'elegibilitat.
    """
    run_dir = os.path.abspath(run_dir)
    missing = missing_files(run_dir)
    if missing:
        raise FileNotFoundError(f"A {run_dir} hi falten {', '.join(missing)}")
    if not has_current_criterion(run_dir):
        raise ValueError(f"{run_dir} es va fer amb un altre criteri d'elegibilitat: cal tornar a passar-hi el "
                         "pipeline (reprocess_runs.py)")
    return run_dir


def _check_metadata(metadata_dir: str) -> str:
    """
    :param metadata_dir: carpeta de l'eina de MLEvol.
    :return: la carpeta, absoluta.
    :raises FileNotFoundError: si no té `change_classification.csv`.
    :raises ValueError: si hi falta alguna columna o té algun codi que no és de metadades ni d'emmagatzematge.
    """
    metadata_dir = os.path.abspath(metadata_dir)
    path = os.path.join(metadata_dir, "change_classification.csv")
    if not os.path.exists(path):
        raise FileNotFoundError(f"A {metadata_dir} hi falta change_classification.csv")
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        missing = {"dataset_id", "version_from", "version_to", "code", "description"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"A {path} hi falten les columnes {', '.join(sorted(missing))}")
        other = {row["code"] for row in reader} - metadata_codes()
    if other:
        raise ValueError(f"{path} té codis que no són de metadades ni d'emmagatzematge: {', '.join(sorted(other))}. "
                         "Els altres els posa el motor.")
    return metadata_dir


def load_run(run_dir: str, warehouse: str = WAREHOUSE) -> str:
    """
    Afegeix una execució al magatzem (`dbt build`, models i tests). Si ja hi
    era, en substitueix les files. La resta d'execucions hi queden.

    :param run_dir: carpeta de l'execució (`data/run_<id>`).
    :param warehouse: el fitxer del magatzem; es crea si no existeix.
    :return: la ruta del magatzem.
    :raises FileNotFoundError: si a la carpeta li falta algun fitxer (`_check`).
    :raises subprocess.CalledProcessError: si falla algun model o algun test de dbt.
    """
    run_dir = _check(run_dir)
    os.makedirs(os.path.dirname(os.path.abspath(warehouse)), exist_ok=True)
    log.info(f"FASE 3: carregant {os.path.basename(run_dir)} al magatzem {warehouse}")
    _dbt(["build"], run_dir, warehouse)
    _log_repeated(warehouse)
    return warehouse


def _log_repeated(warehouse: str) -> None:
    """
    Diu al log si els datasets que són a més d'una execució hi tenen el mateix resultat (T-77). Els que no,
    queden a `int_repeated_datasets`.

    :param warehouse: el fitxer del magatzem.
    """
    with duckdb.connect(warehouse, read_only=True) as connection:
        repeated, compared = connection.execute(
            "select count(distinct dataset_id), count(distinct dataset_id) filter (where is_comparable) "
            "from int_repeated_datasets").fetchone()
        different = connection.execute(
            "select dataset_id, run_id, other_run_id, differences from int_repeated_datasets "
            "where differences is not null order by dataset_id, other_run_id").fetchall()
    log.info(f"{repeated} datasets són a més d'una execució; {compared} es poden comparar, i "
             f"{len({row[0] for row in different})} no coincideixen")
    for dataset_id, run_id, other_run_id, differences in different[:MAX_REPEATED_LOGGED]:
        log.warning(f"{dataset_id}: {run_id} (la que es fa servir) i {other_run_id} no coincideixen: {differences}")
    if len(different) > MAX_REPEATED_LOGGED:
        log.warning(f"i {len(different) - MAX_REPEATED_LOGGED} més, a la taula int_repeated_datasets")


def load_metadata(metadata_dir: str, warehouse: str = WAREHOUSE) -> str:
    """
    Afegeix al magatzem els codis de metadades i emmagatzematge d'una carpeta
    de l'eina de MLEvol. Cada codi va a la comparació amb el mateix dataset i
    els mateixos commits; els codis del motor es queden igual. Tornar a
    carregar una carpeta en substitueix només les seves files.

    :param metadata_dir: la carpeta (`data/metadata_<id>`).
    :param warehouse: el fitxer del magatzem, amb alguna execució carregada.
    :return: la ruta del magatzem.
    :raises FileNotFoundError: si no hi ha el magatzem o `change_classification.csv`.
    :raises ValueError: si els codis no són els que toca (`_check_metadata`).
    :raises subprocess.CalledProcessError: si falla algun model o algun test de dbt.
    """
    metadata_dir = _check_metadata(metadata_dir)
    if not os.path.exists(warehouse):
        raise FileNotFoundError(f"No hi ha cap magatzem a {warehouse}: cal carregar-hi abans una execució")
    log.info(f"FASE 3: afegint els codis de {os.path.basename(metadata_dir)} al magatzem {warehouse}")
    _dbt(["build", "--select", "stg_change_classification+", "stg_change_evidence+",
          "--indirect-selection", "cautious"], metadata_dir, warehouse)
    _log_unmatched(os.path.basename(metadata_dir), warehouse)
    return warehouse


def _log_unmatched(folder: str, warehouse: str) -> None:
    """
    Diu al log quants codis d'una carpeta de MLEvol no s'han pogut afegir, perquè el magatzem no té cap
    comparació amb aquells commits.

    :param folder: nom de la carpeta (`metadata_<id>`).
    :param warehouse: el fitxer del magatzem.
    """
    with duckdb.connect(warehouse, read_only=True) as connection:
        total, matched = connection.execute(
            "select count(*), count(pairs.dataset_id) from hist_change_classification as codes "
            "left join int_comparison_status as pairs using (dataset_id, version_from, version_to) "
            "where codes.run_id = ?", [folder]).fetchone()
    log.info(f"{folder}: {matched} codis de {total} són de comparacions del magatzem")
    if matched < total:
        log.warning(f"{total - matched} codis de {folder} no surten: cap comparació no té aquells commits")


def rebuild(data_dir: str = DATA_DIR, warehouse: str = WAREHOUSE) -> str:
    """
    Torna a fer el magatzem amb totes les execucions de `data_dir` fetes amb
    el criteri actual i totes les carpetes de MLEvol, per ordre. De cada una
    només es carreguen les files (`history`); les estrelles es calculen un
    cop, amb l'última execució. S'escriu al costat i substitueix l'anterior en
    acabar: si falla, l'anterior hi queda.

    :param data_dir: carpeta amb les execucions.
    :param warehouse: el fitxer del magatzem.
    :return: la ruta del magatzem.
    :raises FileNotFoundError: si no hi ha cap execució amb el criteri actual, o en falta algun fitxer.
    :raises subprocess.CalledProcessError: si falla algun model o algun test de dbt.
    """
    found = [d for d in run_dirs(data_dir) if report_path(d) is not None]
    runs = [_check(d) for d in found if has_current_criterion(d)]
    if not runs:
        raise FileNotFoundError(f"A {data_dir} no hi ha cap execució amb el criteri actual")
    if len(runs) < len(found):
        log.info(f"{len(found) - len(runs)} execucions es van fer amb un altre criteri i no es carreguen")
    metadata = [_check_metadata(d) for d in metadata_dirs(data_dir)]
    building = f"{warehouse}.rebuild"
    if os.path.exists(building):
        os.remove(building)
    os.makedirs(os.path.dirname(os.path.abspath(warehouse)), exist_ok=True)
    for run_dir in runs[:-1]:
        log.info(f"FASE 3: carregant les files de {os.path.basename(run_dir)}")
        _dbt(["build", "--select", "+path:models/history", "--indirect-selection", "cautious"], run_dir, building)
    for metadata_dir in metadata:
        log.info(f"FASE 3: carregant els codis de {os.path.basename(metadata_dir)}")
        _dbt(["build", "--select", "stg_change_classification", "stg_change_evidence", "hist_change_classification",
              "hist_change_evidence", "--indirect-selection", "cautious"], metadata_dir, building)
    load_run(runs[-1], building)
    for metadata_dir in metadata:
        _log_unmatched(os.path.basename(metadata_dir), building)
    os.replace(building, warehouse)
    return warehouse


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Arguments de la CLI. Sense cap argument mostra l'ajuda i surt."""
    parser = argparse.ArgumentParser(
        description="Fase 3: carrega execucions i codis de metadades al magatzem.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--run-dir", metavar="DIR", help="Afegeix aquesta execució (data/run_<id>).")
    which.add_argument("--metadata-dir", metavar="DIR",
                       help="Afegeix els codis de metadades de l'eina de MLEvol (data/metadata_<id>).")
    which.add_argument("--rebuild", action="store_true", help="El torna a fer amb tot el que hi ha a data/.")
    parser.add_argument("--warehouse", default=WAREHOUSE, metavar="FILE", help="El fitxer del magatzem.")
    if not argv:
        parser.print_help()
        sys.exit(0)
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """
    :param argv: arguments de la CLI, sense el nom del programa.
    :return: codi de sortida: 0 si el magatzem s'ha construït, 1 si no.
    """
    args = parse_args(argv)
    try:
        if args.rebuild:
            path = rebuild(warehouse=args.warehouse)
        elif args.metadata_dir:
            path = load_metadata(args.metadata_dir, args.warehouse)
        else:
            path = load_run(args.run_dir, args.warehouse)
    except (FileNotFoundError, ValueError, subprocess.CalledProcessError) as exc:
        log.error(f"No s'ha pogut construir el magatzem: {exc}")
        return 1
    log.info(f"Magatzem escrit a {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
