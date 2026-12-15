"""
Orquestrador del pipeline: Fase 0 (`eligibility_scan.run_sampling`),
Fase 1 (`version_extractor.run_extraction`), Fase 2
(`eligibility_scan.run_classification`) i Fase 3 (`build_warehouse`) en una
sola execució. La Fase 1 llegeix els elegibles del CSV d'elegibilitat, la
Fase 2 compara les versions consecutives que ha escrit la Fase 1
(`versions.csv`), i la Fase 3 afegeix la carpeta al magatzem compartit
(`build_warehouse.load_run`): sense Fase 1, no hi ha Fase 2, i sense les Fases
0-2 a la carpeta, no hi ha Fase 3. Una prova amb `--max-scanned` no és una
mostra de tota la població: va a un magatzem a part.

Ús:
  python run_pipeline.py --sample-size 50 --threads 4 --seed 42 --max-scanned 5000  # prova ràpida
  python run_pipeline.py --sample-size 2000 --threads 4 --seed 42                    # execució principal
  python run_pipeline.py --input-csv ../data/run_8/eligibility_report.csv            # salta la Fase 0, reutilitza un CSV existent
  python run_pipeline.py --sample-size 2000 --skip-classification                    # només Fases 0 i 1
  python run_pipeline.py --sample-size 2000 --skip-warehouse                         # sense Fase 3
  python run_pipeline.py --sample-size 2000 --max-dataset-mb 1000                    # datasets de fins a 1 GB
  python run_pipeline.py --sample-size 2000 --min-distribution-distance 0.2          # C530 amb canvis més grans
  python run_pipeline.py --sample-size 2000 --formats json,csv                       # només JSON i CSV
  python eligibility_scan.py --classify-versions ../data/run_8/versions.csv          # només Fase 2

Output: tot dins d'una carpeta nova, `data/run_<id>/` (mai sobreescriu):
  eligibility_report.csv, funnel_summary.json (Fase 0)
  versions.csv (Fase 1)
  change_classification.csv, comparison_status.csv (Fase 2)
  failures.csv (si hi ha fallades)
I el magatzem, fora de la carpeta (que és immutable): data/warehouse/hf_changes.duckdb, o
data/warehouse/run_<id>.duckdb si és una prova amb --max-scanned (Fase 3).
Al final s'imprimeix la llista de fitxers generats per fase.
"""

import argparse
import json
import logging
import os
import random
import subprocess
import sys

import pandas as pd

import build_warehouse as bw
import errors
import eligibility_scan as es
import timing
import version_extractor as ve

log = logging.getLogger(__name__)


PHASES = {"phase_0": "Fase 0 (mostreig i elegibilitat)", "versions": "Fase 1 (versions)",
          "classification": "Fase 2 (classificació de canvis)", "warehouse": "Fase 3 (magatzem)"}
"""Nom de cada fase al log i al resum del temps, per la clau que té a `funnel_summary.json`."""


def save_durations(run_dir: str, clock: timing.PhaseClock) -> None:
    """
    Afegeix a `funnel_summary.json` la durada de la Fase 1
    (`duration_versions_s`), la de la Fase 2 (`duration_classification_s`) i
    el total fins aquí (`duration_total_s`). Es fa abans de la Fase 3, que
    llegeix el fitxer; la Fase 3 només surt al log. Si la Fase 0 s'ha saltat
    (`--input-csv`), la carpeta no té el fitxer i no es fa res.

    :param run_dir: carpeta de l'execució.
    :param clock: el cronòmetre de l'execució.
    """
    path = os.path.join(run_dir, "funnel_summary.json")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        summary = json.load(f)
    for key in ("versions", "classification"):
        duration = clock.durations.get(PHASES[key])
        if duration is not None:
            summary[f"duration_{key}_s"] = round(duration, 1)
    summary["duration_total_s"] = round(clock.total, 1)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)


def run_full_pipeline(
    sample_size: int,
    max_scanned: int | None,
    num_threads: int,
    tags_only: bool,
    input_csv: str | None,
    skip_version_extraction: bool,
    skip_classification: bool,
    skip_size: bool,
    skip_warehouse: bool = False,
    max_dataset_mb: float = es.DEFAULT_MAX_DATASET_MB,
    min_distribution_distance: float = es.DEFAULT_MIN_DISTRIBUTION_DISTANCE,
    formats: tuple[str, ...] | None = None,
    max_memory_mb: float = es.DEFAULT_MAX_MEMORY_MB,
) -> dict:
    """
    Executa Fase 0 -> 1 -> 2 -> 3 dins d'una carpeta `run_<id>` nova
    (`es.new_run_dir`).

    :param sample_size, max_scanned, num_threads, tags_only: per a la Fase 0.
    :param input_csv: si es dona, salta la Fase 0 i usa aquest CSV.
    :param skip_version_extraction: omet la Fase 1 i, per tant, la 2.
    :param skip_classification: omet la Fase 2.
    :param skip_size: no calcula la mida de cada versió a la Fase 1.
    :param skip_warehouse: omet la Fase 3.
    :param max_dataset_mb: per a la Fase 2: mida màxima del dataset, en MB
        (`es.engine_config`).
    :param min_distribution_distance: per a la Fase 2: distància mínima entre
        distribucions per reportar C530 (`es.engine_config`).
    :param max_memory_mb: per a la Fase 2: memòria real màxima de cada
        comparació, en MB (`es.engine_config`).
    :param formats: per a les Fases 0, 1 i 2: els formats tabulars, en lloc
        dels de `config/formats.toml`
        (`es.use_formats`). `None` per fer servir els del fitxer.
    :return: `run_dir`, `eligibility_csv`, `eligible`, `versions_csv`,
        `change_classification_csv`, `warehouse_path` (`None` si la fase no
        s'ha executat), `generated_files` (rutes agrupades per fase) i `clock`
        (la durada de cada fase, `timing.PhaseClock`).
    """
    es.use_formats(formats)
    run_dir = es.new_run_dir()
    ve.FAILURES_LOG_PATH = es.FAILURES_LOG_PATH
    log.info(f"Carpeta d'aquesta execució: {run_dir}")

    generated_files: dict[str, list[str]] = {name: [] for name in PHASES.values()}
    clock = timing.PhaseClock()
    outputs = {
        "run_dir": run_dir, "eligibility_csv": None, "eligible": 0, "versions_csv": None,
        "change_classification_csv": None, "warehouse_path": None, "generated_files": generated_files,
        "clock": clock,
    }

    if input_csv:
        log.info(f"Fase 0 saltada -- reutilitzant {input_csv}")
        clock.skip(PHASES["phase_0"])
        eligibility_csv = input_csv
        eligible = int(pd.read_csv(eligibility_csv)["eligible"].sum())
        tabular_commits = None  # la Fase 1 els torna a buscar
    else:
        with clock.phase(PHASES["phase_0"]):
            eligibility_csv, funnel_summary_json, summary, tabular_commits = es.run_sampling(
                sample_size=sample_size, max_scanned=max_scanned, num_threads=num_threads, tags_only=tags_only,
            )
        eligible = summary["eligible"]
        generated_files[PHASES["phase_0"]] += [eligibility_csv, funnel_summary_json]

    outputs["eligibility_csv"] = eligibility_csv
    outputs["eligible"] = eligible

    if eligible == 0:
        log.info("Cap dataset elegible -- s'omet Fase 1 (extracció de versions) i Fase 2 (classificació de canvis).")
        for key in ("versions", "classification", "warehouse"):
            clock.skip(PHASES[key])
        save_durations(run_dir, clock)
        return outputs

    if skip_version_extraction:
        log.info("FASE 1 saltada (--skip-version-extraction).")
        clock.skip(PHASES["versions"])
    else:
        log.info(f"FASE 1: Extraient versions dels {eligible} datasets elegibles...")
        versions_csv = os.path.join(run_dir, "versions.csv")
        with clock.phase(PHASES["versions"]):
            ve.run_extraction(eligibility_csv, versions_csv, es.HF_TOKEN, ve.RETRY_CONFIG, compute_size=not skip_size,
                              tabular_commits=tabular_commits)
        outputs["versions_csv"] = versions_csv
        generated_files[PHASES["versions"]].append(versions_csv)

    if skip_classification or outputs["versions_csv"] is None:
        log.info("FASE 2 saltada (--skip-classification)." if skip_classification
                 else "FASE 2 saltada: compara les versions de la Fase 1, que s'ha saltat.")
        clock.skip(PHASES["classification"])
    else:
        log.info(f"FASE 2: Classificant canvis dels {eligible} datasets elegibles...")
        with clock.phase(PHASES["classification"]):
            change_classification_csv = es.run_classification(
                outputs["versions_csv"], es.engine_config(max_dataset_mb, min_distribution_distance, max_memory_mb))
        outputs["change_classification_csv"] = change_classification_csv
        generated_files[PHASES["classification"]] += [
            change_classification_csv,
            os.path.join(os.path.dirname(change_classification_csv), es.COMPARISON_STATUS_FILE),
        ]

    save_durations(run_dir, clock)
    missing = bw.missing_files(run_dir)
    if skip_warehouse or missing:
        log.info("FASE 3 saltada (--skip-warehouse)." if skip_warehouse
                 else f"FASE 3 saltada: a la carpeta hi falten {', '.join(missing)} (fases saltades).")
        clock.skip(PHASES["warehouse"])
    else:
        with clock.phase(PHASES["warehouse"]):
            try:
                warehouse = bw.WAREHOUSE if max_scanned is None else bw.warehouse_path(run_dir)
                outputs["warehouse_path"] = bw.load_run(run_dir, warehouse=warehouse)
                generated_files[PHASES["warehouse"]].append(outputs["warehouse_path"])
            except subprocess.CalledProcessError:
                log.error("FASE 3: ha fallat dbt build (vegeu-ne la sortida a dalt). "
                          "Les Fases 0-2 ja són a la carpeta.")

    if os.path.exists(es.FAILURES_LOG_PATH):
        generated_files["Fallades (totes les fases)"] = [es.FAILURES_LOG_PATH]

    return outputs


def parse_args() -> argparse.Namespace:
    """Arguments de la CLI. Sense cap argument mostra l'ajuda i surt."""
    parser = argparse.ArgumentParser(
        description=(
            "Pipeline complet: mostreig+elegibilitat, extracció de versions, "
            "i classificació de canvis dels elegibles, en una sola execució."
        ),
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--input-csv", default=None, metavar="CSV",
        help=(
            "Salta la Fase 0 (mostreig i elegibilitat) i reutilitza aquest CSV "
            "(eligibility_report_*.csv) per a la Fases 1 i 2 -- ignora "
            "--sample-size/--max-scanned/--threads/--seed/--tags-only."
        ),
    )
    parser.add_argument(
        "--skip-version-extraction", action="store_true",
        help="Omet la Fase 1 (extracció de versions dels elegibles) i, per tant, la Fase 2.",
    )
    parser.add_argument(
        "--skip-classification", action="store_true",
        help="Omet la Fase 2 (classificació de canvis dels elegibles).",
    )
    parser.add_argument(
        "--skip-size", action="store_true",
        help="Es passa a la Fase 1: no calcular approx_size_bytes (estalvia una crida list_repo_tree per versió).",
    )
    parser.add_argument(
        "--skip-warehouse", action="store_true",
        help="Omet la Fase 3 (construir el magatzem amb dbt).",
    )
    parser.add_argument(
        "--max-dataset-mb", type=es.positive_float, default=es.DEFAULT_MAX_DATASET_MB, metavar="MB",
        help=(
            "Es passa a la Fase 2: mida màxima del dataset (1 MB = 1024² bytes), sumant els fitxers de la versió "
            "antiga i de la nova. Els més grans no es descarreguen ni es comparen: queden amb l'estat too_large."
        ),
    )
    parser.add_argument(
        "--max-memory-mb", type=es.positive_float, default=es.DEFAULT_MAX_MEMORY_MB, metavar="MB",
        help=(
            "Es passa a la Fase 2: memòria real màxima de cada comparació (1 MB = 1024² bytes). Cada parella es "
            "compara en un procés fill; si en necessita més, s'atura i queda amb l'estat memory_error."
        ),
    )
    parser.add_argument(
        "--min-distribution-distance", type=es.fraction, default=es.DEFAULT_MIN_DISTRIBUTION_DISTANCE, metavar="D",
        help=(
            "Es passa a la Fase 2: distància mínima entre les distribucions d'una columna per reportar-ne el canvi "
            "(C530): Kolmogorov-Smirnov per a numèriques, variació total per a categòriques. Entre 0 i 1."
        ),
    )
    parser.add_argument("--formats", type=es.format_list, default=None, metavar="F1,F2,...",
                        help="Es passa a les Fases 0, 1 i 2. " + es.FORMATS_HELP)
    parser.add_argument(
        "--tags-only", action="store_true",
        help="Es passa a la Fase 0 (vegeu eligibility_scan.py --tags-only).",
    )
    parser.add_argument(
        "--sample-size", "-n", type=int, default=2000,
        help="Mida de la mostra per a la Fase 0 (ignorat amb --input-csv).",
    )
    parser.add_argument(
        "--max-scanned", "-m", type=int, default=None,
        help="Límit de datasets a escanejar a la Fase 0 (proves ràpides; ignorat amb --input-csv).",
    )
    parser.add_argument(
        "--threads", "-t", type=int, default=4,
        help="Threads per al processament paral·lel de la Fase 0 (ignorat amb --input-csv).",
    )
    parser.add_argument(
        "--seed", type=int, default=None,
        help="Llavor aleatòria per a reproduïbilitat (ignorat amb --input-csv).",
    )
    parser.add_argument(
        "--retry-max-attempts", type=int, default=errors.DEFAULT_MAX_RETRIES,
        help="Nombre màxim de reintents davant rate limiting (429) o errors transitoris.",
    )
    parser.add_argument(
        "--retry-base-wait", type=float, default=errors.DEFAULT_BASE_WAIT_S,
        help="Espera inicial (segons) abans del primer reintent; es duplica a cada intent.",
    )
    parser.add_argument(
        "--retry-max-wait", type=float, default=errors.DEFAULT_MAX_WAIT_S,
        help="Espera màxima (segons) entre reintents (topall del backoff exponencial).",
    )

    if len(sys.argv) == 1:
        parser.print_help()
        sys.exit(0)

    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    es.require_token()

    if args.seed is not None:
        random.seed(args.seed)
        log.info(f"Llavor aleatòria fixada a {args.seed} per a reproduïbilitat.")

    for retry_config in (es.RETRY_CONFIG, ve.RETRY_CONFIG):
        retry_config.update(
            max_retries=args.retry_max_attempts,
            base_wait_s=args.retry_base_wait,
            max_wait_s=args.retry_max_wait,
        )

    result = run_full_pipeline(
        sample_size=args.sample_size,
        max_scanned=args.max_scanned,
        num_threads=args.threads,
        tags_only=args.tags_only,
        input_csv=args.input_csv,
        skip_version_extraction=args.skip_version_extraction,
        skip_classification=args.skip_classification,
        skip_size=args.skip_size,
        skip_warehouse=args.skip_warehouse,
        max_dataset_mb=args.max_dataset_mb,
        min_distribution_distance=args.min_distribution_distance,
        formats=args.formats,
        max_memory_mb=args.max_memory_mb,
    )

    print(f"\n{'=' * 65}")
    print("  RESUM PIPELINE COMPLET")
    print(f"{'=' * 65}")
    print(f"  Carpeta d'aquesta execució: {result['run_dir']}")
    print(f"  Datasets elegibles:         {result['eligible']}")
    print(f"{'=' * 65}")
    print("  Fitxers generats, per fase:")
    for phase, paths in result["generated_files"].items():
        if not paths:
            continue
        print(f"\n  {phase}")
        for path in paths:
            print(f"    - {os.path.basename(path)}")
    print(f"{'=' * 65}")
    print("  Temps per fase:")
    for line in result["clock"].summary_lines():
        print(f"    {line}")
    print(f"\n{'=' * 65}\n")
