"""
Fase 3: carrega una execució (`data/run_<id>/`) al magatzem (DuckDB + dbt,
`docs/architecture.md`, secció 10).

El magatzem és un sol fitxer, `data/warehouse/hf_changes.duckdb`, que guarda
les files de totes les execucions carregades (els models `history`, T-49).
Carregar-ne una hi afegeix les seves files, o les substitueix si ja hi eren, i
torna a calcular la mostra actual i les estrelles: les altres execucions no es
tornen a llegir. De les del motor antic (fins a run_9) només se'n llegeix la
mostra. El crida `run_pipeline.py` després de la Fase 2, i també es pot
executar sol. Les carpetes de les execucions no es toquen mai.

Ús:
  python build_warehouse.py --run-dir ../data/run_15   # afegeix una execució
  python build_warehouse.py --rebuild                  # el torna a fer amb totes les de data/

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

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PROJECT_DIR = os.path.join(REPO_ROOT, "warehouse")
DATA_DIR = os.path.join(REPO_ROOT, "data")
WAREHOUSE_DIR = os.path.join(DATA_DIR, "warehouse")
WAREHOUSE = os.path.join(WAREHOUSE_DIR, "hf_changes.duckdb")
REQUIRED_FILES = ("eligibility_report.csv", "funnel_summary.json", "versions.csv", "change_classification.csv",
                  "comparison_status.csv")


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


def has_current_engine(run_dir: str) -> bool:
    """
    :param run_dir: carpeta d'una execució.
    :return: si la Fase 2 es va fer comparant el dataset sencer: un estat per parell de versions, sense
        la columna `table` de les comparacions per taula (fins a run_9).
    """
    path = os.path.join(run_dir, "comparison_status.csv")
    if not os.path.exists(path):
        return False
    with open(path, encoding="utf-8", newline="") as f:
        return "table" not in next(csv.reader(f), [])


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
    variables = {"run_dir": run_dir, "phases": has_current_engine(run_dir)}
    command = [dbt_executable(), *args, "--project-dir", PROJECT_DIR, "--profiles-dir", PROJECT_DIR,
               "--vars", json.dumps(variables)]
    subprocess.run(command, cwd=REPO_ROOT, env={**os.environ, "WAREHOUSE_PATH": warehouse}, check=True)


def _check(run_dir: str) -> str:
    """
    :param run_dir: carpeta de l'execució.
    :return: la carpeta, absoluta.
    :raises FileNotFoundError: si no té report o, si és del motor actual, li falta algun fitxer de les Fases 0-2.
    """
    run_dir = os.path.abspath(run_dir)
    if report_path(run_dir) is None:
        raise FileNotFoundError(f"A {run_dir} no hi ha cap report d'elegibilitat")
    missing = missing_files(run_dir) if has_current_engine(run_dir) else []
    if missing:
        raise FileNotFoundError(f"A {run_dir} hi falten {', '.join(missing)}")
    return run_dir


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
    return warehouse


def rebuild(data_dir: str = DATA_DIR, warehouse: str = WAREHOUSE) -> str:
    """
    Torna a fer el magatzem amb totes les execucions de `data_dir` que tenen
    report, per ordre. De cada una només es carreguen les files (`history`);
    les estrelles es calculen un cop, amb l'última. S'escriu al costat i
    substitueix l'anterior en acabar: si falla, l'anterior hi queda.

    :param data_dir: carpeta amb les execucions.
    :param warehouse: el fitxer del magatzem.
    :return: la ruta del magatzem.
    :raises FileNotFoundError: si no hi ha cap execució amb report.
    :raises subprocess.CalledProcessError: si falla algun model o algun test de dbt.
    """
    runs = [_check(d) for d in run_dirs(data_dir) if report_path(d) is not None]
    if not runs:
        raise FileNotFoundError(f"A {data_dir} no hi ha cap execució amb report d'elegibilitat")
    building = f"{warehouse}.rebuild"
    if os.path.exists(building):
        os.remove(building)
    os.makedirs(os.path.dirname(os.path.abspath(warehouse)), exist_ok=True)
    for run_dir in runs[:-1]:
        log.info(f"FASE 3: carregant les files de {os.path.basename(run_dir)}")
        _dbt(["build", "--select", "+path:models/history", "--indirect-selection", "cautious"], run_dir, building)
    load_run(runs[-1], building)
    os.replace(building, warehouse)
    return warehouse


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Arguments de la CLI. Sense cap argument mostra l'ajuda i surt."""
    parser = argparse.ArgumentParser(
        description="Fase 3: carrega execucions (data/run_<id>/) al magatzem.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--run-dir", metavar="DIR", help="Afegeix aquesta execució (data/run_<id>).")
    which.add_argument("--rebuild", action="store_true", help="El torna a fer amb totes les execucions de data/.")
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
        path = rebuild(warehouse=args.warehouse) if args.rebuild else load_run(args.run_dir, args.warehouse)
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        log.error(f"No s'ha pogut construir el magatzem: {exc}")
        return 1
    log.info(f"Magatzem escrit a {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
