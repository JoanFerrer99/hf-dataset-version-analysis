"""
Torna a passar el pipeline actual (Fases 0, 1 i 2) pels datasets que van sortir
elegibles en execucions antigues, d'abans del motor que compara el dataset
sencer, i pels que una execució no va acabar de comparar. Així el magatzem
(`build_warehouse.py`, T-49) té tots els elegibles amb les mateixes regles.

No fa cap mostreig: els datasets ja són de la mostra d'una execució anterior.
Els que una execució amb el motor actual ja ha mirat no es repeteixen. Les
carpetes antigues no es toquen: el resultat va a una carpeta `data/run_<id>/` nova.

Ús (fa crides a Hugging Face):
  python reprocess_runs.py --dry-run   # només diu quins datasets serien
  python reprocess_runs.py
  python reprocess_runs.py --unfinished  # els que l'última execució no va acabar de comparar

Output, com run_pipeline.py: eligibility_report.csv, funnel_summary.json,
versions.csv, change_classification.csv, comparison_status.csv i failures.csv.
"""

import argparse
import json
import logging
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

import eligibility_scan as es
from build_warehouse import has_current_engine, report_path, run_dirs
import run_pipeline as rp
import timing
import version_extractor as ve

log = logging.getLogger(__name__)

SAMPLING_METHOD = "reprocess_of_previous_runs"


def old_eligible_datasets(data_dir: str = es.DATA_DIR) -> list[str]:
    """
    :param data_dir: carpeta amb les execucions.
    :return: els elegibles de les execucions antigues que cap execució amb el motor actual no ha mirat.
    """
    old, current = set(), set()
    for run_dir in run_dirs(data_dir):
        path = report_path(run_dir)
        if path is None:
            continue
        report = pd.read_csv(path)
        if has_current_engine(run_dir):
            current |= set(report["dataset_id"])
        else:
            old |= set(report.loc[report["eligible"].astype(bool), "dataset_id"])
    return sorted(old - current)


def unfinished_datasets(data_dir: str = es.DATA_DIR) -> list[str]:
    """
    :param data_dir: carpeta amb les execucions.
    :return: els elegibles de l'última execució amb el motor actual que tenen parelles de versions i cap
        comparació: la Fase 2 escriu cada dataset en acabar-lo, i si l'execució s'atura, els que falten no hi són.
    """
    current = [run_dir for run_dir in run_dirs(data_dir) if has_current_engine(run_dir)]
    if not current:
        return []
    versions = pd.read_csv(os.path.join(current[-1], "versions.csv"))
    compared = set(pd.read_csv(os.path.join(current[-1], "comparison_status.csv"))["dataset_id"])
    pairs = versions.groupby("dataset_id").size() - 1
    return sorted(dataset_id for dataset_id, n in pairs.items() if n > 0 and dataset_id not in compared)


def reprocess(dataset_ids: list[str], threads: int = 4) -> str:
    """
    Fases 0 (sense mostreig), 1 i 2 d'una llista de datasets, en una carpeta nova.

    :param dataset_ids: els datasets.
    :param threads: threads de la Fase 0.
    :return: la carpeta de l'execució.
    """
    es.use_formats(None)
    run_dir = es.new_run_dir()
    ve.FAILURES_LOG_PATH = es.FAILURES_LOG_PATH
    clock = timing.PhaseClock()
    log.info(f"{len(dataset_ids)} datasets cap a {run_dir}")

    with clock.phase("Elegibilitat"), ThreadPoolExecutor(max_workers=threads) as pool:
        found = pool.map(es.classify_dataset_safe, [(i, dataset_id, False) for i, dataset_id in enumerate(dataset_ids)])
        rows = [row for row in found if row is not None]
    report_csv, summary_json, _ = es.write_results(rows, 0, {"eligibility": clock.durations["Elegibilitat"]})
    with open(summary_json, encoding="utf-8") as f:
        summary = json.load(f)
    with open(summary_json, "w", encoding="utf-8") as f:
        json.dump({**summary, "sampling_method": SAMPLING_METHOD}, f, indent=2, ensure_ascii=False)

    versions_csv = os.path.join(run_dir, "versions.csv")
    with clock.phase(rp.PHASES["versions"]):
        ve.run_extraction(report_csv, versions_csv, es.HF_TOKEN, ve.RETRY_CONFIG,
                          tabular_commits={r["dataset_id"]: r["tabular_commits"] for r in rows if r["eligible"]})
    with clock.phase(rp.PHASES["classification"]):
        es.run_classification(versions_csv, es.engine_config())
    rp.save_durations(run_dir, clock)
    return run_dir


def main(argv: list[str]) -> int:
    """
    :param argv: arguments de la CLI, sense el nom del programa.
    :return: codi de sortida.
    """
    parser = argparse.ArgumentParser(description="Reprocessa els elegibles de les execucions antigues.")
    parser.add_argument("--dry-run", action="store_true", help="Només escriu quins datasets serien.")
    parser.add_argument("--threads", "-t", type=int, default=4, help="Threads de la Fase 0.")
    parser.add_argument("--unfinished", action="store_true",
                        help="Els elegibles que l'última execució no va acabar de comparar.")
    args = parser.parse_args(argv)

    dataset_ids = unfinished_datasets() if args.unfinished else old_eligible_datasets()
    if args.dry_run:
        print("\n".join(dataset_ids))
        print(f"{len(dataset_ids)} datasets")
        return 0
    es.require_token()
    print(reprocess(dataset_ids, args.threads))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
