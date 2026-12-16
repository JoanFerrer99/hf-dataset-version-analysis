"""
Torna a passar les Fases 0, 1 i 2 per les mostres de les execucions fetes amb
un altre criteri d'elegibilitat (decisió T-60). Cada mostra antiga dona una
execució nova i completa, `data/run_<id>/`, amb els mateixos datasets i el
criteri actual. Les carpetes antigues no es toquen.

Es repeteix tota la mostra, i no només els que eren elegibles: la majoria dels
que ho són amb el criteri actual s'havien descartat amb l'antic.

Es pot aturar i tornar a executar: les mostres ja refetes se salten, i una que
va quedar a mitges a la Fase 2 continua on era.

Ús (fa crides a Hugging Face; unes 2 hores per mostra de 2.000):
  python reprocess_runs.py --dry-run             # només diu quines mostres falten
  python reprocess_runs.py --threads 3
  python build_warehouse.py --rebuild            # després, el magatzem amb totes

Output, com run_pipeline.py: eligibility_report.csv, funnel_summary.json,
versions.csv, change_classification.csv, comparison_status.csv i failures.csv.
"""

import argparse
import logging
import os
import sys

import pandas as pd

import build_warehouse as bw
import eligibility_scan as es
import run_pipeline as rp
import timing
import version_extractor as ve

log = logging.getLogger(__name__)

SAMPLING_PREFIX = "same_sample_as_"
"""El `sampling_method` d'una execució refeta: aquest prefix i la carpeta d'on surt la mostra."""


def old_samples(data_dir: str = es.DATA_DIR) -> list[str]:
    """
    :param data_dir: carpeta amb les execucions.
    :return: les carpetes, per ordre d'id, amb una mostra aleatòria classificada amb un altre criteri.
        Les que només tornaven a mirar datasets d'altres execucions no són una mostra nova i no hi surten.
    """
    return [run_dir for run_dir in bw.run_dirs(data_dir)
            if bw.report_path(run_dir) is not None and not bw.has_current_criterion(run_dir)
            and bw.run_summary(run_dir).get("sampling_method") == es.SAMPLING_METHOD]


def new_run_of(run_dir: str, data_dir: str = es.DATA_DIR) -> str | None:
    """
    :param run_dir: carpeta d'una execució antiga.
    :param data_dir: carpeta amb les execucions.
    :return: la carpeta on ja s'ha refet la seva mostra (la Fase 0 com a mínim), o `None`.
    """
    method = SAMPLING_PREFIX + os.path.basename(run_dir)
    found = [d for d in bw.run_dirs(data_dir) if bw.run_summary(d).get("sampling_method") == method]
    return found[-1] if found else None


def is_finished(run_dir: str) -> bool:
    """
    :param run_dir: carpeta d'una execució.
    :return: si va acabar la Fase 2: la durada total s'escriu al final (`run_pipeline.save_durations`).
    """
    return "duration_total_s" in bw.run_summary(run_dir)


def reprocess(old_run: str, threads: int, max_memory_mb: float, data_dir: str = es.DATA_DIR) -> str:
    """
    Fases 0 (sense mostreig), 1 i 2 de la mostra d'una execució antiga, en una carpeta nova o,
    si ja s'havia començat, a la mateixa.

    :param old_run: carpeta de l'execució antiga.
    :param threads: threads de la Fase 0.
    :param max_memory_mb: memòria màxima de cada comparació de la Fase 2.
    :param data_dir: carpeta amb les execucions.
    :return: la carpeta de l'execució nova.
    """
    es.use_formats(None)
    clock = timing.PhaseClock()
    started = new_run_of(old_run, data_dir)
    run_dir = es.use_run_dir(started) if started else es.new_run_dir(data_dir)
    ve.FAILURES_LOG_PATH = es.FAILURES_LOG_PATH
    log.info(f"Mostra de {os.path.basename(old_run)} cap a {run_dir}" + (" (es reprèn)" if started else ""))

    tabular_commits = None  # si es reprèn, la Fase 1 els torna a buscar
    if not started:
        sample = list(dict.fromkeys(pd.read_csv(bw.report_path(old_run), usecols=["dataset_id"])["dataset_id"]))
        with clock.phase("Elegibilitat"):
            rows = es.classify_sample([(dataset_id, None) for dataset_id in sample], threads)
        tabular_commits = {r["dataset_id"]: r["tabular_commits"] for r in rows if r["eligible"]}
        es.write_results(rows, bw.run_summary(old_run)["population_scanned"],
                         {"eligibility": clock.durations["Elegibilitat"]},
                         sampling_method=SAMPLING_PREFIX + os.path.basename(old_run))

    versions_csv = os.path.join(run_dir, "versions.csv")
    if not os.path.exists(versions_csv):
        with clock.phase(rp.PHASES["versions"]):
            ve.run_extraction(os.path.join(run_dir, "eligibility_report.csv"), versions_csv, es.HF_TOKEN,
                              ve.RETRY_CONFIG, tabular_commits=tabular_commits)
    with clock.phase(rp.PHASES["classification"]):
        es.run_classification(versions_csv, es.engine_config(max_memory_mb=max_memory_mb), resume=True)
    rp.save_durations(run_dir, clock)
    return run_dir


def main(argv: list[str]) -> int:
    """
    :param argv: arguments de la CLI, sense el nom del programa.
    :return: codi de sortida.
    """
    parser = argparse.ArgumentParser(description="Refà les mostres de les execucions fetes amb un altre criteri.")
    parser.add_argument("--dry-run", action="store_true", help="Només escriu quines mostres falten.")
    parser.add_argument("--threads", "-t", type=int, default=4, help="Threads de la Fase 0.")
    parser.add_argument("--max-memory-mb", type=es.positive_float, default=es.DEFAULT_MAX_MEMORY_MB, metavar="MB",
                        help="Memòria real màxima de cada comparació de la Fase 2.")
    args = parser.parse_args(argv)

    pending = []
    for old_run in old_samples():
        new_run = new_run_of(old_run)
        if new_run is None or not is_finished(new_run):
            pending.append(old_run)
    log.info(f"Mostres per refer: {', '.join(os.path.basename(d) for d in pending) or 'cap'}")
    if args.dry_run or not pending:
        return 0
    es.require_token()
    for old_run in pending:
        log.info(f"Acabada: {reprocess(old_run, args.threads, args.max_memory_mb)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
