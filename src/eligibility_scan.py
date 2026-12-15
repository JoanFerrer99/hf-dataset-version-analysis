"""
Fase 0 (mostreig i elegibilitat) i Fase 2 (classificació de canvis).

Què volem saber: quins datasets de Hugging Face tenen més d'una versió de
dades tabulars, i per tant es poden estudiar. Com que n'hi ha ~1 milió, es
treballa sobre una mostra.

1. **Mostreig** (`reservoir_sample_dataset_ids`): mostra aleatòria uniforme
   de tota la població amb l'algorisme de reservori, sense carregar-la mai
   sencera a memòria. Del mateix llistat surten les metadades de cada dataset
   de la mostra (`listing_metadata`: data de creació, llicència i
   descàrregues), que queden al report.
2. **Elegibilitat** (`classify_dataset`), en quatre filtres, del més barat al
   més car; un dataset que no passa un filtre ja no arriba al següent. Abans,
   una crida a l'API (`list_repo_refs`) compta els tags, que fan falta per al
   Criteri A, i les branques, que queden al report; no filtra (decisió T-52).
   1. La versió actual té algun fitxer de dades tabular? Una crida a l'API
      (`read_current_version`) que dona la llista de fitxers, sense clonar
      res. Dels `.json` i `.jsonl` se'n llegeix el principi
      (`json_documents`): els que són documents, i no taules, no són dades.
      D'aquí surten també quina part dels fitxers de dades són tabulars
      (`tabular_file_share`).
   2. Quants commits té? Una crida a l'API (`list_repo_commits`) els
      llista tots, encara sense clonar. Amb més de `MAX_COMMITS` (500), el
      dataset queda fora, com fan Castaño et al. amb els models (decisió
      T-54): són repositoris automàtics. Amb menys de 2 commits, o tots
      dins de 24 hores i sense 2 tags, no hi pot haver 2 versions
      (`may_have_versions`).
   3. Els commits toquen dades tabulars prou vegades?
      - Criteri A: >=2 tags i >=2 commits que toquen dades tabulars; o
      - Criteri B: commits que toquen dades tabulars repartits en >=2
        sessions de treball (separades per més de 24 hores), a la branca
        principal. No cal cap branca més: les versions surten de les
        sessions de `main`.
      Per saber quins fitxers toca cada commit es fa un clon de git sense
      contingut, amb tot l'historial (`bare_clone`), i `git show` en local,
      sense crides a l'API.
   4. Les dades tabulars canvien entre dues versions seguides? Les versions
      són les que farà la Fase 1 (els tags, o l'últim commit de cada
      sessió), com a màxim les `MAX_VERSIONS` més recents, i els seus
      fitxers surten del clon (`read_tree`), sense descarregar res
      (`has_tabular_change`, decisió T-56). Els JSON d'aquestes versions
      que no són a l'actual també es miren (`older_json_documents`).
   Només compten els fitxers de dades tabulars (`is_tabular_data_path`):
   són els únics que el motor pot comparar.
3. **Resultats** (`write_results`): el report per dataset i el resum de
   l'embut (`compute_funnel_stats`: proporció d'elegibles i quants intents
   calen per elegible, per fixar la mida de la mostra). Els commits tabulars
   de cada elegible no s'escriuen: `run_sampling` els retorna en memòria
   per a la Fase 1.
4. **Classificació** (`run_classification`, Fase 2): compara cada versió
   de `versions.csv` (Fase 1) amb la següent del mateix dataset, amb el
   motor (`diffengine`), i escriu els canvis.

Per llegir el codi: `classify_dataset` és el centre de tot; les funcions
que crida apareixen a sota en el mateix ordre.
Detall: `docs/architecture.md`, seccions 7 i 9.

Ús:
  python eligibility_scan.py --sample-size 2000 --threads 4 --seed 42
  python eligibility_scan.py --sample-size 200 --max-scanned 5000  # prova ràpida, esbiaixada
  python eligibility_scan.py --classify-versions ../data/run_8/versions.csv
  python eligibility_scan.py --classify-versions ../data/run_16/versions.csv --resume  # Fase 2 aturada a mitges

Output (cada execució en una carpeta nova, `data/run_<id>/`):
  eligibility_report.csv, funnel_summary.json   (mostreig)
  change_classification.csv, comparison_status.csv   (--classify-versions)
  failures.csv                                  (si hi ha fallades)
"""

import functools
import os
import sys
import json
import random
import shutil
import argparse
import logging
import subprocess
import tempfile
import time
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Iterable, Iterator

import pandas as pd
from dotenv import load_dotenv
from tqdm import tqdm
from huggingface_hub import HfApi, dataset_info, get_session, hf_hub_url, list_repo_commits, list_repo_refs
from huggingface_hub.utils import build_hf_headers, hf_raise_for_status

import errors
import timing
from diffengine import datafiles, pairs
from diffengine.config import DEFAULT_CONFIG, EngineConfig
from diffengine.output import classification_frame, status_frame
from errors import ErrorCategory


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

NON_SUBSTANTIVE_FILES = {
    "README.md",
    ".gitattributes",
    "dataset_infos.json",
    ".gitignore",
    "LICENSE",
    "LICENSE.md",
    "CITATION.cff",
    ".github",
    ".gitmodules",
    "setup.py",
    "setup.cfg",
    "changelog.json",
}

NON_SUBSTANTIVE_EXTENSIONS = (".md", ".yml", ".yaml", ".toml", ".cfg", ".ini", ".lock")

SUBSTANTIVE_DATA_EXTENSIONS = (
    ".parquet", ".csv", ".tsv", ".arrow", ".feather", ".orc",
    ".jsonl", ".ndjson",
    ".npy", ".npz", ".pt", ".pth", ".safetensors", ".h5", ".hdf5",
    ".tar.gz", ".tgz", ".zip", ".tar",
    ".mp4", ".avi", ".mov", ".wav", ".mp3", ".flac",
    ".png", ".jpg", ".jpeg", ".webp", ".tiff", ".bmp",
)

# Buit entre sessions (decisió T-53): 24 h, el valor del director i de l'eina de MLEvol. Fins a run_15, 6 h.
MIN_SUBSTANTIVE_GAP_HOURS = 24.0
# Commits de `main` (decisió T-54): amb més, el dataset queda fora, com fan Castaño et al. (2025, §4.2.1) amb els
# models. Fins a run_15 es miraven els últims 50 i no se n'excloïa cap.
MAX_COMMITS = 500
INTERNAL_FIELDS = ("tabular_commits",)
MAX_JSON_PROBES = 250  # grups de JSON que es miren per dataset (`json_documents`); fins a run_15, 20
# Versions per dataset (decisió T-55): les més recents. La Fase 0 hi busca un canvi tabular, la Fase 1 les escriu
# i la Fase 2 en compara les parelles seguides.
MAX_VERSIONS = 10
JSON_PROBE_TIMEOUT_S = 30
COMPARISON_STATUS_FILE = "comparison_status.csv"
MB = 1024**2
DEFAULT_MAX_DATASET_MB = DEFAULT_CONFIG.max_dataset_bytes // MB
DEFAULT_MIN_DISTRIBUTION_DISTANCE = DEFAULT_CONFIG.c530_min_distance
DEFAULT_MAX_MEMORY_MB = 6144
"""Memòria real màxima d'una comparació a la Fase 2 (decisió T-59): per sobre, `memory_error`."""

# Motiu que queda al report: el criteri que es compleix, o el filtre on s'atura el dataset.
ELIGIBILITY_REASONS = {
    "A": "Criteri A: tags>=2 i >=2 commits amb dades tabulars",
    "B": f"Criteri B: commits amb dades tabulars en >=2 sessions (separades >{MIN_SUBSTANTIVE_GAP_HOURS}h)",
    # El filtre de les marques de versió fins a T-52: ja no s'escriu, però és el de les execucions anteriors.
    "no_version_marks": "no elegible: menys de 2 tags i menys de 2 branques",
    "no_tags": "no elegible: menys de 2 tags (--tags-only, només el Criteri A)",
    "no_tabular_files": "no elegible: cap fitxer de dades tabular a la versió actual",
    "too_many_commits": f"no elegible: més de {MAX_COMMITS} commits",
    "one_session": f"no elegible: menys de 2 commits, o tots dins de {MIN_SUBSTANTIVE_GAP_HOURS:g}h i menys de 2 tags",
    "no_tabular_commits": "no elegible: no hi ha prou commits amb dades tabulars",
    "no_tabular_change": "no elegible: les dades tabulars no canvien entre dues versions seguides",
}
GIT_CLONE_TIMEOUT_S = 60
GIT_SHOW_TIMEOUT_S = 10
CLONE_RETRY_WAITS_S = (15, 45)  # esperes abans del 2n i del 3r intent de clonar

_git_missing_warned = False

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
FORMATS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config", "formats.toml")
# Carpeta de l'execució en curs: `new_run_dir` la canvia per `data/run_<id>`.
OUTPUT_DIR = DATA_DIR
FAILURES_LOG_PATH = os.path.join(OUTPUT_DIR, "failures.csv")

RETRY_CONFIG: dict = dict(errors.DEFAULT_RETRY_CONFIG)


def check_formats(order, source: str = "") -> tuple[str, ...]:
    """
    Comprova una llista de formats tabulars i la normalitza: en minúscules i
    sense el punt (`.CSV` és `csv`).

    :param order: els formats.
    :param source: d'on surten (p.e. el fitxer), per al missatge d'error.
    :return: els formats, p.e. `("csv", "tsv", "parquet", "jsonl", "json")`.
    :raises ValueError: si la llista és buida, té formats repetits o algun que el motor no sap llegir.
    """
    where = f"{source}: " if source else ""
    if not isinstance(order, list) or not order or not all(isinstance(x, str) for x in order):
        raise ValueError(f"{where}ha de ser una llista de formats, no buida")
    formats = tuple(x.strip().lower().lstrip(".") for x in order)
    unknown = [x or "(buit)" for x in formats if x not in datafiles.READABLE_FORMATS]
    if unknown:
        raise ValueError(f"{where}el motor no sap llegir {', '.join(unknown)} "
                         f"(sap llegir {', '.join(datafiles.READABLE_FORMATS)})")
    if len(set(formats)) < len(formats):
        raise ValueError(f"{where}hi ha formats repetits")
    return formats


def load_formats(path: str = FORMATS_FILE) -> tuple[str, ...]:
    """
    Els formats tabulars de `config/formats.toml` (decisions T-36 i T-44).

    :param path: el fitxer de configuració.
    :return: els formats (`check_formats`).
    :raises ValueError: si la llista `order` és buida, té formats repetits o algun que el motor no sap llegir.
    """
    with open(path, "rb") as f:
        order = tomllib.load(f).get("order")
    return check_formats(order, f"{path}, `order`")


# Formats tabulars de l'execució: els de `--formats` o, si no se'n donen, els de `config/formats.toml`
# (decisions T-36, T-42 i T-44). Es fixen en començar (`use_formats`); fins llavors, `None`.
TABULAR_FORMATS: tuple[str, ...] | None = None


def use_formats(formats: tuple[str, ...] | None = None) -> tuple[str, ...]:
    """
    Fixa els formats tabulars de l'execució, els mateixos per a totes les
    fases (decisió T-42). Les CLI la criden abans de començar.

    :param formats: els de `--formats` (`format_list`): substitueixen la
        llista de `config/formats.toml`, que llavors no es llegeix. `None`
        per fer servir els del fitxer.
    :return: els formats de l'execució.
    """
    global TABULAR_FORMATS
    TABULAR_FORMATS = formats if formats is not None else load_formats()
    log.info(f"Formats tabulars: {', '.join(TABULAR_FORMATS)} "
             f"({'--formats' if formats is not None else 'config/formats.toml'})")
    return TABULAR_FORMATS


def tabular_formats() -> tuple[str, ...]:
    """
    :return: els formats tabulars de l'execució (`use_formats`); si encara no
        s'han fixat, els de `config/formats.toml`.
    """
    return TABULAR_FORMATS if TABULAR_FORMATS is not None else use_formats()

load_dotenv()
HF_TOKEN = os.getenv("HF_TOKEN")
api = HfApi(token=HF_TOKEN)


def require_token() -> None:
    """
    Atura el programa si no hi ha token. La criden les CLI abans de connectar-se:
    importar el mòdul no el demana, i així les seves funcions es poden fer servir sense xarxa.

    :raises SystemExit: si `HF_TOKEN` no és a l'entorn ni a `.env`.
    """
    if not HF_TOKEN:
        log.error("Cap token HF detectat. Crea un fitxer .env amb HF_TOKEN=hf_xxx")
        sys.exit(1)
    log.info("Token HF carregat correctament.")


LISTING_FIELDS = ["disabled", "createdAt", "downloads", "tags"]
"""Camps que es demanen al llistat de datasets: els mínims per a la mostra i les seves metadades."""


def iter_all_dataset_ids():
    """
    Genera cada dataset habilitat de HF, sense ordenar. Només es demanen els
    camps de `LISTING_FIELDS`: així la mostra ja té les metadades de cada
    dataset (`listing_metadata`) sense cap crida més.

    :return: generador d'objectes del llistat (`.id`, `.created_at`,
        `.downloads`, `.tags`). Si la paginació falla, es registra l'error i el
        generador s'atura (no es propaga).
    """
    try:
        for dataset in api.list_datasets(limit=None, expand=LISTING_FIELDS):
            if dataset.disabled:
                continue
            yield dataset
    except Exception as exc:
        log.error(f"Error iterant datasets: {exc}")


def listing_metadata(dataset) -> dict:
    """
    Les metadades d'un dataset del llistat de la Fase 0, les mateixes per a
    tota la mostra (també els restringits).

    :param dataset: un element del llistat (`iter_all_dataset_ids`).
    :return: `created_at` (ISO 8601), `license` (de les etiquetes `license:*`;
        si n'hi ha diverses, unides per comes) i `downloads` (dels últims 30
        dies, el dia de l'execució). `None` si el llistat no en dona.
    """
    created_at = getattr(dataset, "created_at", None)
    licenses = [t.split(":", 1)[1] for t in (getattr(dataset, "tags", None) or []) if t.startswith("license:")]
    return {
        "created_at": created_at.isoformat() if created_at else None,
        "license": ",".join(licenses) or None,
        "downloads": getattr(dataset, "downloads", None),
    }


def sample_entry(item) -> tuple[str, dict | None]:
    """
    El que es guarda al reservori de cada dataset: l'id i, si és un element
    del llistat, les seves metadades.

    :param item: un id o un element del llistat.
    :return: `(id, metadades o None)`.
    """
    if hasattr(item, "id"):
        return item.id, listing_metadata(item)
    return str(item), None


def reservoir_sample_dataset_ids(
    dataset_iter: Iterable,
    sample_size: int,
    max_scanned: int | None = None,
    rng: random.Random | None = None,
    show_progress: bool = True,
    keep=None,
) -> tuple[list, int]:
    """
    Algorisme R de Vitter: cada dataset té probabilitat `sample_size / N`
    de ser seleccionat. Memòria O(sample_size), mai la població sencera.

    :param dataset_iter: iterable d'ids o d'objectes amb `.id`.
    :param sample_size: mida del reservori.
    :param max_scanned: límit d'elements a recórrer (només proves; esbiaixa).
    :param rng: font d'aleatorietat (per a tests deterministes).
    :param show_progress: barra `tqdm`.
    :param keep: què es guarda de cada element (p.e. `sample_entry`); per defecte, només l'id.
    :return: `(elements seleccionats, nombre d'elements vistos)`.
    """
    rng = rng or random
    keep = keep or (lambda item: item.id if hasattr(item, "id") else str(item))
    reservoir: list = []
    n_seen = 0

    pbar = None
    if show_progress:
        pbar = tqdm(
            desc=f"Escaneig reservoir sampling (objectiu: {sample_size} datasets)",
            unit=" datasets", dynamic_ncols=True,
        )

    try:
        for item in dataset_iter:
            n_seen += 1
            if len(reservoir) < sample_size:
                reservoir.append(keep(item))
            else:
                j = rng.randint(0, n_seen - 1)
                if j < sample_size:
                    reservoir[j] = keep(item)

            if pbar is not None:
                pbar.update(1)
                pbar.set_postfix({"reservori": len(reservoir), "vist": n_seen})

            if max_scanned and n_seen >= max_scanned:
                break
    finally:
        if pbar is not None:
            pbar.close()

    log.info(f"Escaneig completat: {n_seen} datasets vistos, {len(reservoir)} a la mostra.")
    return reservoir, n_seen

def classify_dataset(dataset_id: str, tags_only: bool = False, metadata: dict | None = None) -> dict:
    """
    Decideix si un dataset és elegible (Fase 0).

    Passos, del més barat al més car (si un falla, el dataset no és elegible i
    no es fa cap pas més):
      1. `list_repo_refs`: quants tags i branques té. No filtra: els tags fan falta per al Criteri A,
         i les branques només queden al report. Amb `tags_only`, sense 2 tags s'atura aquí.
      2. `read_current_version`: la versió actual ha de tenir algun fitxer de
         dades tabular (`tabular_file_share` > 0). Abans, `json_documents`
         mira el principi dels JSON: els documents no són dades, ni aquí ni
         al pas 3, i queden al report (`json_documents`) per a les fases
         següents. Les metadades del dataset que dona la mateixa crida queden
         al report.
      3. `list_repo_commits`, tots els commits (`num_commits`), encara sense
         clonar: amb més de `MAX_COMMITS`, el dataset queda fora; amb menys
         de 2, o tots dins de 24 h i sense 2 tags, no hi pot haver 2 versions
         (`may_have_versions`).
      4. Un clon sense contingut amb tot l'historial (`bare_clone`):
         `find_tabular_commits` troba els commits que toquen dades tabulars, i
         `eligibility_criterion` decideix si es compleix el Criteri A o el B.
         Si és elegible, aquests commits es guarden (`tabular_commits`, no
         s'escriuen): la Fase 1 en fa les sessions del Criteri B sense
         tornar-los a buscar.
      5. Amb el mateix clon, les versions que farà la Fase 1
         (`version_commits`, `num_versions`), com a màxim les
         `MAX_VERSIONS` més recents: les dades tabulars han de canviar
         entre dues de seguides (`has_tabular_change`), com en una parella
         que la Fase 2 pot comparar. Si git falla, aquest pas no exclou el
         dataset.

    :param dataset_id: dataset (`owner/name`).
    :param tags_only: només permet el Criteri A.
    :param metadata: les metadades del llistat (`listing_metadata`). Si es
        donen, són les del report per a tota la mostra; si no, es prenen de
        `dataset_info` al pas 2, només per als candidats.
    :return: diccionari amb els camps del report + interns sobre els commits tabulars
    """
    result = {
        "dataset_id": dataset_id,
        "num_tags": 0,
        "num_branches": 0,
        "num_commits": None,
        "num_tabular_commits": 0,
        "num_versions": None,
        "eligible": False,
        "eligibility_reason": "",
        "status": "classified",
        "error_category": "",
        "error": "",
        "tabular_commits": [],
        "num_data_files": None,
        "tabular_file_share": None,
        "num_json_documents": None,
        "json_documents": "",
        "created_at": None,
        "license": None,
        "downloads": None,
        **(metadata or {}),
    }

    try:
        refs = errors.with_retry(
            list_repo_refs, repo_id=dataset_id, repo_type="dataset", token=HF_TOKEN,
            **RETRY_CONFIG,
        )
        n_tags, n_branches = len(refs.tags or []), len(refs.branches or [])
        result["num_tags"], result["num_branches"] = n_tags, n_branches

        # Pas 1: les branques no filtren (T-52). Només amb `tags_only` cal tenir 2 tags.
        if tags_only and n_tags < 2:
            result["eligibility_reason"] = ELIGIBILITY_REASONS["no_tags"]
            return result

        # Pas 2: quins fitxers té la versió actual i quina part de les dades és tabular, més les
        # metadades del dataset. Sense cap fitxer de dades tabular, no cal llistar els commits ni clonar.
        files, info_metadata = read_current_version(dataset_id)
        if metadata is None:
            result.update(info_metadata)
        documents = json_documents(dataset_id, files)
        result["num_json_documents"] = sum(datafiles.document_pattern(p) in documents for p in files)
        result["json_documents"] = join_documents(documents)
        result["num_data_files"], result["tabular_file_share"] = tabular_file_share(files, documents)
        if not result["tabular_file_share"]:
            result["eligibility_reason"] = ELIGIBILITY_REASONS["no_tabular_files"]
            return result

        # Pas 3: tots els commits, sense clonar. Els repositoris automàtics (> MAX_COMMITS) queden fora, i
        # també els que no poden tenir 2 versions.
        commits = list(errors.with_retry(
            list_repo_commits, repo_id=dataset_id, repo_type="dataset", token=HF_TOKEN,
            **RETRY_CONFIG,
        ))
        result["num_commits"] = len(commits)
        if len(commits) > MAX_COMMITS:
            result["eligibility_reason"] = ELIGIBILITY_REASONS["too_many_commits"]
            return result
        if not may_have_versions([getattr(c, "created_at", None) for c in commits], n_tags):
            result["eligibility_reason"] = ELIGIBILITY_REASONS["one_session"]
            return result

        # Pas 4: quins commits toquen dades tabulars, i quin criteri es compleix. El clon porta tot
        # l'historial, més un commit: sense `--depth`, alguns clons fallen.
        with bare_clone(dataset_id, depth=len(commits) + 1) as clone_dir:
            tabular = find_tabular_commits(commits, clone_dir, documents)
            result["num_tabular_commits"] = len(tabular)
            criterion = eligibility_criterion(n_tags, tabular, tags_only)
            if criterion is None:
                result["eligibility_reason"] = ELIGIBILITY_REASONS["no_tabular_commits"]
                return result

            # Pas 5: les dades tabulars han de canviar entre dues de les versions que compararà la Fase 2. Els
            # JSON d'aquestes versions que són documents s'afegeixen als de la versió actual.
            result["num_versions"] = n_tags if criterion == "A" else len(session_end_commits(tabular))
            versions = version_trees(clone_dir, version_commits(clone_dir, criterion, tabular, n_tags))
            if versions is not None:
                documents |= older_json_documents(dataset_id, versions, files)
                result["json_documents"] = join_documents(documents)
                if not has_tabular_change([tree for _, tree in versions], documents):
                    result["eligibility_reason"] = ELIGIBILITY_REASONS["no_tabular_change"]
                    return result
        result["eligible"] = True
        result["eligibility_reason"] = ELIGIBILITY_REASONS[criterion]
        result["tabular_commits"] = tabular

    except Exception as exc:
        category = errors.classify_error(exc)
        retries_attempted = RETRY_CONFIG["max_retries"] if category in errors.RETRIED_CATEGORIES else 0

        result["error_category"] = category.value
        result["error"] = str(exc)[:120]
        result["status"] = (
            "access_restricted" if category == ErrorCategory.ACCESS_RESTRICTED else "error"
        )

        errors.append_failure_row(
            FAILURES_LOG_PATH,
            dataset_id=dataset_id,
            category=category,
            message=str(exc),
            retries_attempted=retries_attempted,
            source="sampling",
        )

    return result


def is_substantive_path(path: str) -> bool:
    """
    Decideix si un fitxer és dades reals (i no metadada), en aquest ordre:

    1. Metadades, amb la mateixa regla que el motor (`datafiles.is_metadata_path`:
       carpetes com `meta/` a qualsevol nivell, manifests, índexs...) -> no
       (fins i tot un `.parquet`).
    2. Nom a `NON_SUBSTANTIVE_FILES` o extensió a `NON_SUBSTANTIVE_EXTENSIONS` -> no.
    3. Extensió a `SUBSTANTIVE_DATA_EXTENSIONS` -> sí.
    4. Qualsevol altre cas -> sí per defecte (registrat amb `log.debug`).

    :param path: ruta relativa dins del repositori.
    """
    if datafiles.is_metadata_path(path):
        return False

    basename = path.rsplit("/", 1)[-1]
    if basename in NON_SUBSTANTIVE_FILES:
        return False
    if basename.endswith(NON_SUBSTANTIVE_EXTENSIONS):
        return False
    if not basename.endswith(SUBSTANTIVE_DATA_EXTENSIONS):
        log.debug(f"is_substantive_path: extensió no classificada, fail-open: {path}")

    return True


def is_tabular_data_path(path: str, documents: frozenset[str] = frozenset()) -> bool:
    """
    Fitxer de dades tabular: el que fa elegible un dataset i el que compara el
    motor. Ha de ser dades (`is_substantive_path`, que exclou p.e. `meta/`) i
    d'un dels formats de l'execució (`tabular_formats`), sense els
    JSON de metadades ni els documents JSON (`diffengine.datafiles.is_tabular_path`,
    la regla amb què el motor tria els fitxers del dataset).

    :param path: ruta relativa dins del repositori.
    :param documents: grups de rutes que són documents JSON (`json_documents`).
    """
    return is_substantive_path(path) and datafiles.is_tabular_path(path, tabular_formats(), documents)


def read_prefix(dataset_id: str, path: str, revision: str | None = None) -> bytes:
    """
    Els primers bytes d'un fitxer, amb una petició HTTP Range: no es
    descarrega el fitxer sencer (també per als de LFS).

    :param dataset_id: dataset (`owner/name`).
    :param path: ruta del fitxer dins del repositori.
    :param revision: commit; per defecte, la versió actual.
    :return: com a màxim `datafiles.JSON_PROBE_BYTES` bytes.
    """
    url = hf_hub_url(dataset_id, path, repo_type="dataset", revision=revision)
    headers = {**build_hf_headers(token=HF_TOKEN), "Range": f"bytes=0-{datafiles.JSON_PROBE_BYTES - 1}"}

    def get() -> bytes:
        response = get_session().get(url, headers=headers, follow_redirects=True, timeout=JSON_PROBE_TIMEOUT_S)
        hf_raise_for_status(response)
        return response.content[:datafiles.JSON_PROBE_BYTES]

    return errors.with_retry(get, **RETRY_CONFIG)


def json_documents(dataset_id: str, files: list[str]) -> frozenset[str]:
    """
    Quins JSON de la versió actual són documents i no taules (decisió T-47).

    De cada grup de JSON (`json_groups`) es mira el principi del primer
    fitxer (`probe_json_groups`). Es miren com a màxim `MAX_JSON_PROBES`
    grups. Els que no es miren, els que no es poden llegir i els que no es
    poden decidir compten com a taules: el motor els tornarà a mirar sencers
    a la Fase 2 (T-45).

    :param dataset_id: dataset (`owner/name`).
    :param files: fitxers de la versió actual.
    :return: els grups que són documents.
    """
    groups = json_groups(files)
    if len(groups) > MAX_JSON_PROBES:
        log.debug(f"json_documents: {dataset_id} té {len(groups)} grups de JSON; es miren els {MAX_JSON_PROBES} primers")
    return probe_json_groups(dataset_id, dict(list(groups.items())[:MAX_JSON_PROBES]))


def json_groups(files: Iterable[str]) -> dict[str, str]:
    """
    Els `.json` i `.jsonl` que són tabulars pel nom, agrupats per
    `datafiles.document_pattern`.

    :param files: fitxers d'una versió.
    :return: `{grup: primer fitxer del grup en ordre natural}`, en ordre natural.
    """
    candidates = sorted((p for p in files if datafiles.file_format(p) in datafiles.JSON_FORMATS
                         and is_tabular_data_path(p)), key=datafiles.natural_order)
    groups: dict[str, str] = {}
    for path in candidates:
        groups.setdefault(datafiles.document_pattern(path), path)
    return groups


def probe_json_groups(dataset_id: str, groups: dict[str, str], revision: str | None = None) -> frozenset[str]:
    """
    Mira el principi d'un fitxer de cada grup (`read_prefix`,
    `datafiles.json_prefix_kind`).

    :param dataset_id: dataset (`owner/name`).
    :param groups: `{grup: fitxer}` (`json_groups`).
    :param revision: commit on són els fitxers; per defecte, la versió actual.
    :return: els grups que són documents. Els que no es poden llegir o decidir, no.
    """
    documents = set()
    for pattern, path in groups.items():
        try:
            kind = datafiles.json_prefix_kind(read_prefix(dataset_id, path, revision), datafiles.file_format(path))
        except Exception as exc:
            log.debug(f"json_documents: no s'ha pogut llegir {dataset_id}/{path}@{revision or 'main'}: {exc}")
            continue
        if kind == datafiles.DOCUMENT:
            documents.add(pattern)
    return frozenset(documents)


def older_json_documents(dataset_id: str, versions: list[tuple[str, dict[str, str]]],
                         current_files: list[str]) -> frozenset[str]:
    """
    Els grups de JSON que són documents a les versions comparades però no a
    la versió actual (decisió T-57): un fitxer que ja no hi és, o que ha
    canviat de nom. Es miren a la seva revisió, de la versió més nova a la
    més vella, dins del mateix límit de `MAX_JSON_PROBES` grups.

    :param dataset_id: dataset (`owner/name`).
    :param versions: `(commit, arbre)` de cada versió (`version_trees`).
    :param current_files: fitxers de la versió actual, ja mirats (`json_documents`).
    :return: els grups nous que són documents.
    """
    seen = set(json_groups(current_files))
    budget = max(MAX_JSON_PROBES - len(seen), 0)
    documents: set[str] = set()
    for sha, tree in reversed(versions):
        groups = {pattern: path for pattern, path in json_groups(tree).items() if pattern not in seen}
        seen |= groups.keys()
        probe = dict(list(groups.items())[:budget])
        budget -= len(probe)
        documents |= probe_json_groups(dataset_id, probe, revision=sha)
    return frozenset(documents)


def join_documents(documents: Iterable[str]) -> str:
    """:return: els grups de documents units per `;`, en ordre, com van al report."""
    return ";".join(sorted(documents))


def split_documents(text) -> frozenset[str]:
    """:return: els grups de documents d'una cel·la del report (`join_documents`); buida o absent, cap."""
    return frozenset(p for p in str(text).split(";") if p) if isinstance(text, str) else frozenset()


def read_current_version(dataset_id: str) -> tuple[list[str], dict]:
    """
    Fitxers i metadades de la versió actual del repositori, amb una sola
    crida a l'API (`dataset_info`), sense clonar res. Dona la mateixa llista
    de fitxers que el clon (comprovat amb els 29 candidats de `run_8`) i
    triga uns 0,2 s.

    :param dataset_id: dataset (`owner/name`).
    :return: `(rutes dels fitxers dins del repositori, dataset_metadata)`.
    """
    info = errors.with_retry(dataset_info, repo_id=dataset_id, token=HF_TOKEN, **RETRY_CONFIG)
    return [sibling.rfilename for sibling in (info.siblings or [])], dataset_metadata(info)


def dataset_metadata(info) -> dict:
    """
    Les metadades d'un dataset que queden al report.

    :param info: resposta de `dataset_info`.
    :return: `created_at` (ISO 8601), `license` (de la fitxa del dataset; si
        n'hi ha diverses, unides per comes) i `downloads` (dels últims 30 dies,
        el dia de l'execució). `None` si l'API no en dona.
    """
    created_at = getattr(info, "created_at", None)
    license_ = getattr(getattr(info, "card_data", None), "license", None)
    return {
        "created_at": created_at.isoformat() if created_at else None,
        "license": ",".join(license_) if isinstance(license_, list) else license_,
        "downloads": getattr(info, "downloads", None),
    }


def tabular_file_share(paths: list[str], documents: frozenset[str] = frozenset()) -> tuple[int, float | None]:
    """
    De tots els fitxers de dades d'un repositori, quina proporció són
    tabulars. Si és 0 (o no hi ha cap fitxer de dades), el dataset no és
    elegible i no es clona. La proporció queda al report: un repositori de
    vídeo amb un parquet d'índex tindrà una proporció baixa.

    Els documents JSON no són dades: no compten ni als fitxers de dades ni als tabulars.

    :param paths: fitxers del repositori.
    :param documents: grups de rutes que són documents JSON (`json_documents`).
    :return: `(fitxers de dades, proporció tabular)`; proporció `None` si no hi ha dades.
    """
    data = [p for p in paths if is_substantive_path(p)
            and not (documents and datafiles.document_pattern(p) in documents)]
    if not data:
        return 0, None
    return len(data), round(sum(datafiles.is_tabular_path(p, tabular_formats()) for p in data) / len(data), 4)


def may_have_versions(commit_times: list[datetime | None], n_tags: int) -> bool:
    """
    Filtre previ al clon (decisió T-56): si cap criteri es pot complir amb
    els commits que hi ha, no cal clonar. Els dos criteris demanen 2 commits
    tabulars com a mínim. Sense 2 tags, només queda el Criteri B, i les
    seves 2 sessions demanen dos commits separats per més de
    `MIN_SUBSTANTIVE_GAP_HOURS`: si tots són dins d'aquest interval, no n'hi
    pot haver.

    :param commit_times: dates de tots els commits (`None` s'ignoren).
    :param n_tags: nombre de tags del repositori.
    :return: `False` si segur que no és elegible.
    """
    if len(commit_times) < 2:
        return False
    if n_tags >= 2:
        return True
    dated = [t for t in commit_times if t is not None]
    return len(dated) >= 2 and max(dated) - min(dated) > timedelta(hours=MIN_SUBSTANTIVE_GAP_HOURS)


class CloneFailed(ConnectionError):
    """El clon ha fallat a tots els intents: el dataset queda com a error, no com a no elegible."""


@contextmanager
def bare_clone(dataset_id: str, depth: int) -> Iterator[str]:
    """
    Clona el repositori sense cap contingut:

    - `--bare`: sense còpia de treball (cap fitxer desplegat).
    - `--filter=blob:none`: sense el contingut de cap fitxer; només els
      commits i els arbres (quins fitxers hi ha a cada commit).
    - `--depth`: tot l'historial (els commits de `list_repo_commits` més
      un). Sense `--depth`, el clon d'alguns repositoris falla sempre.

    Fa fins a 3 intents (`CLONE_RETRY_WAITS_S`). El token va per variables
    d'entorn de git, no a la línia d'ordres, perquè no surti a `ps`. El
    directori temporal s'esborra en sortir.

    :param dataset_id: dataset (`owner/name`).
    :param depth: commits que es clonen.
    :yield: ruta del clon.
    :raises CloneFailed: si falla a tots els intents o si falta `git` (s'avisa un sol cop per procés).
    """
    tmp_dir = tempfile.mkdtemp(prefix="hf_bare_clone_")
    url = f"https://huggingface.co/datasets/{dataset_id}"
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.extraHeader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Bearer {HF_TOKEN}",
    }
    try:
        clone_with_retries(dataset_id, url, tmp_dir, depth, env)
        yield tmp_dir
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def clone_with_retries(dataset_id: str, url: str, target: str, depth: int, env: dict) -> None:
    """
    `git clone` de `bare_clone`, amb els intents de `CLONE_RETRY_WAITS_S`.

    :raises CloneFailed: si falla a tots els intents o si falta `git`.
    """
    global _git_missing_warned

    args = ["git", "clone", "--bare", "--filter=blob:none", f"--depth={depth}", "--quiet", url, target]
    problem = ""
    for wait in (0, *CLONE_RETRY_WAITS_S):
        if problem:
            log.debug(f"bare_clone: {dataset_id}: {problem}; es torna a provar d'aquí a {wait} s")
            time.sleep(wait)
            shutil.rmtree(target, ignore_errors=True)
            os.makedirs(target, exist_ok=True)
        try:
            result = subprocess.run(args, env=env, capture_output=True, timeout=GIT_CLONE_TIMEOUT_S)
        except FileNotFoundError as exc:
            if not _git_missing_warned:
                log.error("bare_clone: 'git' no és al PATH: cap dataset es pot clonar. Instal·la 'git'.")
                _git_missing_warned = True
            raise CloneFailed(f"git no trobat: {exc}") from exc
        except (subprocess.TimeoutExpired, OSError) as exc:
            problem = f"error clonant: {exc}"
            continue
        if result.returncode == 0:
            return
        problem = f"git clone ha retornat {result.returncode}"
    raise CloneFailed(f"no s'ha pogut clonar {dataset_id} ({problem})")


def get_changed_files(clone_dir: str, commit_sha: str) -> list[str] | None:
    """
    Fitxers tocats per un commit (`git show --name-status`), en local sobre
    el clon bare.

    :return: llista de rutes, o `None` si `git` falla.
    """
    try:
        result = subprocess.run(
            ["git", "show", "--name-status", "--format=", commit_sha],
            cwd=clone_dir, capture_output=True, text=True, timeout=GIT_SHOW_TIMEOUT_S,
        )
        if result.returncode != 0:
            return None

        paths = []
        for line in result.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            columns = line.split("\t")
            if len(columns) >= 2:
                paths.append(columns[-1])
        return paths
    except (subprocess.TimeoutExpired, OSError):
        return None


def is_tabular_commit(commit, clone_dir: str | None, documents: frozenset[str] = frozenset()) -> bool:
    """
    Un commit compta (per a l'elegibilitat i per a les versions) si toca algun
    fitxer de dades tabular (`is_tabular_data_path`).

    Cal saber quins fitxers toca, i això només ho dona el clon. Sense clon, o
    si `git show` falla, el commit no compta.

    :param commit: commit de `list_repo_commits`.
    :param clone_dir: clon bare, o `None`.
    :param documents: grups de rutes que són documents JSON: un commit que només toca documents no compta.
    :return: `True` si toca dades tabulars.
    """
    if clone_dir is None:
        return False
    changed_paths = get_changed_files(clone_dir, commit.commit_id)
    return bool(changed_paths) and any(is_tabular_data_path(p, documents) for p in changed_paths)


def tabular_commits_of(dataset_id: str) -> list:
    """
    Torna a fer la Fase 0 per a un sol dataset i en retorna els commits
    tabulars. Fa falta quan la Fase 1 s'executa sola, a partir d'un report:
    els commits només es tenen en memòria durant la Fase 0.

    :param dataset_id: dataset (`owner/name`).
    :return: els commits tabulars, o una llista buida si ja no és elegible.
    """
    return classify_dataset(dataset_id)["tabular_commits"]


def find_tabular_commits(commits: list, clone_dir: str | None, documents: frozenset[str] = frozenset()) -> list:
    """
    Commits que toquen dades tabulars.

    :param commits: commits de `list_repo_commits`, del més nou al més vell.
    :param clone_dir: clon bare, o `None`.
    :param documents: grups de rutes que són documents JSON (`json_documents`).
    :return: els commits tabulars, en el mateix ordre.
    """
    return [commit for commit in commits if is_tabular_commit(commit, clone_dir, documents)]


def eligibility_criterion(n_tags: int, tabular_commits: list, tags_only: bool = False) -> str | None:
    """
    Aplica els dos criteris d'elegibilitat, per ordre. El Criteri B no demana
    branques (decisió T-52): les seves versions són les sessions de la branca
    principal.

    :param n_tags: nombre de tags del repositori.
    :param tabular_commits: commits que toquen dades tabulars.
    :param tags_only: només permet el Criteri A.
    :return: `"A"`, `"B"` o `None` (no elegible).
    """
    if n_tags >= 2 and len(tabular_commits) >= 2:
        return "A"
    if not tags_only and has_time_dispersed_substantive_commits(
        [getattr(c, "created_at", None) for c in tabular_commits]
    ):
        return "B"
    return None


def version_commits(clone_dir: str | None, criterion: str, tabular_commits: list, n_tags: int) -> list[str] | None:
    """
    Els commits de les versions d'un dataset elegible, com els farà la Fase
    1: el de cada tag (Criteri A) o l'últim de cada sessió (Criteri B).

    :param clone_dir: clon bare, o `None`.
    :param criterion: `"A"` o `"B"`.
    :param tabular_commits: commits tabulars (`find_tabular_commits`).
    :param n_tags: nombre de tags del repositori, segons l'API.
    :return: els SHA, del més antic al més recent; `None` si no es poden
        saber tots (sense clon, git falla o un tag no és a l'historial de `main`).
    """
    if criterion == "B":
        return [c.commit_id for c in session_end_commits(tabular_commits)]
    shas = tag_commits(clone_dir)
    return shas if shas is not None and len(shas) == n_tags else None


def tag_commits(clone_dir: str | None) -> list[str] | None:
    """
    El commit de cada tag del clon (`git for-each-ref`), ordenats per la
    data del commit. D'un tag anotat, el commit al qual apunta (decisió T-46).
    El clon només porta els tags dels commits de `main`.

    :param clone_dir: clon bare, o `None`.
    :return: els SHA, del més antic al més recent, o `None` si git falla.
    """
    if clone_dir is None:
        return None
    fields = "%(objecttype)%09%(objectname)%09%(*objectname)%09%(committerdate:unix)%09%(*committerdate:unix)"
    try:
        result = subprocess.run(["git", "for-each-ref", f"--format={fields}", "refs/tags"],
                                cwd=clone_dir, capture_output=True, text=True, timeout=GIT_SHOW_TIMEOUT_S)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if result.returncode != 0:
        return None
    tags = []
    for line in result.stdout.splitlines():
        kind, sha, peeled_sha, date, peeled_date = line.split("\t")
        if kind == "tag":
            sha, date = peeled_sha, peeled_date
        if sha and date:
            tags.append((int(date), sha))
    return [sha for _, sha in sorted(tags)]


def read_tree(clone_dir: str, sha: str) -> dict[str, str] | None:
    """
    Els fitxers d'un commit, del clon (`git ls-tree`), sense descarregar res.

    :param clone_dir: clon bare.
    :param sha: commit.
    :return: `{ruta: identificador del contingut (blob)}`, o `None` si git falla. D'un fitxer de LFS, el blob
        és el del punter, que canvia quan canvia el contingut.
    """
    try:
        result = subprocess.run(["git", "ls-tree", "-r", "-z", sha], cwd=clone_dir, capture_output=True,
                                timeout=GIT_SHOW_TIMEOUT_S)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if result.returncode != 0:
        return None
    tree = {}
    for record in result.stdout.split(b"\0"):
        meta, tab, path = record.partition(b"\t")
        if tab and meta.split(b" ")[1] == b"blob":
            tree[path.decode("utf-8", "surrogateescape")] = meta.split(b" ")[2].decode()
    return tree


def version_trees(clone_dir: str | None, shas: list[str] | None) -> list[tuple[str, dict[str, str]]] | None:
    """
    Els fitxers de les `MAX_VERSIONS` versions més recents, sense les
    repetides seguides (dos tags al mateix commit), com les compara la Fase 2.

    :param clone_dir: clon bare, o `None`.
    :param shas: commits de les versions, del més antic al més recent (`version_commits`), o `None`.
    :return: `(commit, arbre)` de cada versió (`read_tree`), o `None` si no es poden llegir tots.
    """
    if clone_dir is None or shas is None:
        return None
    recent = shas[-MAX_VERSIONS:]
    distinct = [sha for i, sha in enumerate(recent) if i == 0 or sha != recent[i - 1]]
    versions = []
    for sha in distinct:
        tree = read_tree(clone_dir, sha)
        if tree is None:
            log.debug(f"version_trees: no s'ha pogut llegir l'arbre de {sha}")
            return None
        versions.append((sha, tree))
    return versions


def has_tabular_change(trees: list[dict[str, str]], documents: frozenset[str] = frozenset()) -> bool:
    """
    Hi ha alguna parella de versions seguides que la Fase 2 pugui comparar?
    És la regla de `diffengine.pairs.pair_datasets`: les dues versions han de
    tenir fitxers del dataset (`datafiles.dataset_files`), i els fitxers o el
    seu contingut han de canviar.

    :param trees: `{ruta: blob}` de cada versió, de la més antiga a la més recent (`read_tree`).
    :param documents: grups de rutes que són documents JSON: no són del dataset.
    :return: `True` si alguna parella canvia les dades tabulars.
    """
    datasets = [(datafiles.dataset_files(list(tree), tabular_formats(), documents).files, tree) for tree in trees]
    for (old_files, old_tree), (new_files, new_tree) in zip(datasets, datasets[1:]):
        if not old_files or not new_files:
            continue
        if old_files != new_files or any(old_tree[f] != new_tree[f] for f in old_files):
            return True
    return False


def version_pairs(versions: pd.DataFrame) -> list[tuple[str, str]]:
    """
    Les parelles de revisions que es comparen a la Fase 2 (unitats de canvi,
    decisió T-23): cada versió de `versions.csv` contra la següent, per
    `version_order`. Criteri A: cada tag contra el tag següent; Criteri B, el
    final de cada sessió contra el final de la sessió següent. Les versions
    sense commit no es comparen, ni dues versions seguides amb el mateix
    commit (dos tags al mateix commit).

    :param versions: les files d'un dataset a `versions.csv`.
    :return: parelles `(SHA antic, SHA nou)`, de la més antiga a la més recent.
    """
    shas = versions[versions["commit_sha"].fillna("") != ""].sort_values("version_order")["commit_sha"].tolist()
    return [(old, new) for old, new in zip(shas, shas[1:]) if old != new]


def compare_change_units(
    dataset_id: str, units_to_compare: list[tuple[str, str]], hf_token: str | None, retry_config: dict,
    config: EngineConfig = DEFAULT_CONFIG, documents: frozenset[str] = frozenset(),
) -> tuple[list[dict], list[dict]]:
    """
    Compara amb el motor (`diffengine.pairs.compare_revisions`) el dataset de
    cada parella de revisions.

    :param dataset_id: dataset (`owner/name`).
    :param units_to_compare: parelles `(SHA antic, SHA nou)` de `version_pairs`.
    :param hf_token: token de Hugging Face.
    :param retry_config: configuració de reintent (també per a les descàrregues).
    :param config: llindars del motor (p.e. la mida màxima del dataset).
    :param documents: grups de rutes que són documents JSON, de la Fase 0: no es descarreguen.
    :return: `(canvis, estats)`: una fila per canvi (`pairs.revision_rows`) i
        una per parella de revisions, també sense codis (`pairs.status_row`).
    """
    retry = functools.partial(errors.with_retry, **retry_config)
    labels: list[dict] = []
    statuses: list[dict] = []
    for i, (old_rev, new_rev) in enumerate(units_to_compare, start=1):
        log.info(f"    parella {i}/{len(units_to_compare)}: {old_rev[:7]} -> {new_rev[:7]}")
        comparison = pairs.compare_revisions(dataset_id, old_rev, new_rev, hf_token, call=retry, config=config,
                                             documents=documents)
        labels += pairs.revision_rows(dataset_id, old_rev, new_rev, comparison)
        statuses.append(pairs.status_row(dataset_id, old_rev, new_rev, comparison))
    return labels, statuses


def has_time_dispersed_substantive_commits(
    commit_times: list[datetime | None], min_gap_hours: float | None = None
) -> bool:
    """
    Condició temporal del Criteri B: les dates formen >=2 sessions.

    :param commit_times: dates dels commits substantius (`None` s'ignoren).
    :param min_gap_hours: buit mínim entre sessions; per defecte, `MIN_SUBSTANTIVE_GAP_HOURS`.
    """
    return len(cluster_commit_times(commit_times, gap_hours=min_gap_hours)) >= 2


def cluster_commit_times(
    commit_times: list[datetime | None], gap_hours: float | None = None
) -> list[list[datetime]]:
    """
    Agrupa dates en sessions: ordenades, una sessió nova comença quan dos
    commits consecutius estan separats per MÉS de `gap_hours`. És l'única
    definició de sessió del pipeline (la fan servir les Fases 0, 1 i 2).

    :param commit_times: dates en qualsevol ordre; `None` s'ignoren.
    :param gap_hours: buit mínim entre sessions; per defecte, `MIN_SUBSTANTIVE_GAP_HOURS`, que es llegeix
        a cada crida (es pot canviar després d'importar el mòdul).
    :return: sessions en ordre cronològic.
    """
    gap_hours = MIN_SUBSTANTIVE_GAP_HOURS if gap_hours is None else gap_hours
    valid_times = sorted(t for t in commit_times if t is not None)
    if not valid_times:
        return []

    clusters: list[list[datetime]] = [[valid_times[0]]]
    for t in valid_times[1:]:
        if (t - clusters[-1][-1]) > timedelta(hours=gap_hours):
            clusters.append([t])
        else:
            clusters[-1].append(t)
    return clusters


def commit_sessions(commits: list) -> list[list]:
    """
    Agrupa commits en sessions (`cluster_commit_times`). Els que no tenen data s'ignoren.

    :param commits: commits de `list_repo_commits`, en qualsevol ordre.
    :return: els commits de cada sessió, en ordre cronològic.
    """
    by_time: dict = {}
    for c in commits:
        if c.created_at is not None:
            by_time.setdefault(c.created_at, []).append(c)
    clusters = cluster_commit_times(list(by_time))
    return [[c for t in cluster for c in by_time[t]] for cluster in clusters]


def session_end_commits(commits: list) -> list:
    """
    :param commits: commits tabulars.
    :return: el commit més recent de cada sessió (`commit_sessions`), en ordre cronològic: les versions del
        Criteri B.
    """
    return [max(session, key=lambda c: c.created_at) for session in commit_sessions(commits)]


def classify_dataset_safe(args: tuple) -> dict | None:
    """
    `classify_dataset` per al pool de threads: captura qualsevol excepció
    no prevista perquè no aturi el pool.

    :param args: `(idx, dataset_id, tags_only)` o `(idx, dataset_id, tags_only, metadades del llistat)`.
    :return: la fila, o `None` si hi ha hagut una excepció inesperada.
    """
    idx, dataset_id, tags_only, *rest = args
    try:
        return classify_dataset(dataset_id, tags_only=tags_only, metadata=rest[0] if rest else None)
    except Exception as exc:
        log.warning(f"[{idx}] Error inesperat classificant {dataset_id}: {exc}")
        return None


# ---------------------------------------------------------------------------
# Estadístiques agregades de l'embut d'elegibilitat
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FunnelCounts:
    """
    Recomptes bruts d'una execució.

    :ivar total_scanned: mida de la població recorreguda.
    :ivar eligible: classificats amb èxit i elegibles.
    :ivar ineligible: classificats amb èxit i no elegibles.
    :ivar access_restricted: 403.
    :ivar errors: qualsevol altra fallada definitiva.
    """

    total_scanned: int
    eligible: int
    ineligible: int
    access_restricted: int
    errors: int


def compute_funnel_stats(counts: FunnelCounts) -> dict:
    """
    Mètriques de l'embut.

    - `eligible_proportion`: elegibles / classificats amb èxit (sense 403
      ni errors al denominador).
    - `eligible_proportion_of_attempts`: elegibles / tots els intents
      (elegibles, no elegibles, inaccessibles i errors).
    - `estimated_eligible_in_scanned_population`: quants elegibles hi
      hauria a tota la població recorreguda (`total_scanned`), amb la
      proporció sobre tots els intents.
    - `attempts_per_eligible`: quants datasets cal provar per obtenir-ne un
      d'elegible. Serveix per fixar la mostra: per tenir N datasets
      elegibles (i per tant amb dades tabulars per comparar), cal una
      mostra d'unes N × `attempts_per_eligible`.

    :return: els recomptes més les mètriques (0 o `None` si el denominador és 0).
    """
    denom_valid = counts.eligible + counts.ineligible
    denom_attempts = denom_valid + counts.access_restricted + counts.errors

    eligible_proportion = round(counts.eligible / denom_valid, 4) if denom_valid else 0.0
    proportion_of_attempts = counts.eligible / denom_attempts if denom_attempts else 0.0

    return {
        "eligible": counts.eligible,
        "ineligible": counts.ineligible,
        "access_restricted": counts.access_restricted,
        "errors": counts.errors,
        "eligible_proportion": eligible_proportion,
        "eligible_proportion_of_attempts": round(proportion_of_attempts, 4),
        "estimated_eligible_in_scanned_population": int(round(proportion_of_attempts * counts.total_scanned)),
        "attempts_per_eligible": round(denom_attempts / counts.eligible, 1) if counts.eligible else None,
    }

def new_run_dir(parent: str | None = None) -> str:
    """
    Crea la carpeta d'una execució nova, `run_<id>` amb el número següent, i
    hi dirigeix tota la sortida d'aquest mòdul (`OUTPUT_DIR` i
    `FAILURES_LOG_PATH`). Com que cada execució té la seva carpeta, els
    fitxers de dins tenen noms fixos i mai se sobreescriu res.

    :param parent: on es crea (per defecte, `data/`).
    :return: la ruta de la carpeta creada.
    """
    parent = parent or DATA_DIR
    os.makedirs(parent, exist_ok=True)
    ids = [int(n[4:]) for n in os.listdir(parent) if n.startswith("run_") and n[4:].isdigit()]
    run_dir = os.path.join(parent, f"run_{max(ids, default=0) + 1}")
    os.makedirs(run_dir)
    return use_run_dir(run_dir)


def use_run_dir(run_dir: str) -> str:
    """
    Dirigeix tota la sortida d'aquest mòdul (`OUTPUT_DIR` i `FAILURES_LOG_PATH`) a una carpeta que ja existeix:
    la d'una execució aturada a mitges que es reprèn (`--resume`).

    :param run_dir: la carpeta.
    :return: la mateixa carpeta.
    """
    global OUTPUT_DIR, FAILURES_LOG_PATH
    OUTPUT_DIR, FAILURES_LOG_PATH = run_dir, os.path.join(run_dir, "failures.csv")
    return run_dir


def write_results(rows: list[dict], total_scanned: int,
                  durations: dict[str, float] | None = None) -> tuple[str, str, dict]:
    """
    Escriu a `OUTPUT_DIR` el report per dataset (`eligibility_report.csv`,
    sense els camps interns) i el resum de l'embut (`funnel_summary.json`),
    amb el buit entre sessions de l'execució (`session_gap_hours`) i els
    límits de commits i de versions (`max_commits`, `max_versions`).

    :param rows: files de `classify_dataset`.
    :param total_scanned: mida de la població recorreguda.
    :param durations: durada de cada pas de la Fase 0, en segons (p.e.
        `{"sampling": 61.2, "eligibility": 1803.4}`); al JSON, `duration_<pas>_s`.
    :return: `(csv_path, json_path, summary)`.
    """
    df = pd.DataFrame(rows)

    csv_path = os.path.join(OUTPUT_DIR, "eligibility_report.csv")
    df.drop(columns=list(INTERNAL_FIELDS), errors="ignore").to_csv(csv_path, index=False, encoding="utf-8")

    total = len(rows)
    eligible = int(df["eligible"].sum())
    access_restricted = int((df["status"] == "access_restricted").sum())
    error_count = int((df["status"] == "error").sum())
    ineligible = total - eligible - access_restricted - error_count

    counts = FunnelCounts(
        total_scanned=total_scanned,
        eligible=eligible,
        ineligible=ineligible,
        access_restricted=access_restricted,
        errors=error_count,
    )

    summary = {
        "timestamp": datetime.now().isoformat(),
        "sampling_method": "reservoir_sampling_R_Vitter_uniform_no_bias",
        "sample_size": total,
        "population_scanned": total_scanned,
        "eligible_Criteri_A": int(df["eligibility_reason"].str.startswith("Criteri A").sum()),
        "eligible_Criteri_B": int(df["eligibility_reason"].str.startswith("Criteri B").sum()),
        "session_gap_hours": MIN_SUBSTANTIVE_GAP_HOURS,
        "max_commits": MAX_COMMITS,
        "max_versions": MAX_VERSIONS,
        **compute_funnel_stats(counts),
        **{f"duration_{step}_s": round(seconds, 1) for step, seconds in (durations or {}).items()},
    }

    json_path = os.path.join(OUTPUT_DIR, "funnel_summary.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    return csv_path, json_path, summary


# ---------------------------------------------------------------------------
# Orquestrador — Mode mostreig
# ---------------------------------------------------------------------------

def run_sampling(
    sample_size: int, max_scanned: int | None, num_threads: int, tags_only: bool = False
) -> tuple[str, str, dict, dict[str, list]]:
    """
    Fase 0 completa: mostreig, classificació d'elegibilitat en paral·lel i
    escriptura de resultats. No classifica canvis.

    :param sample_size: mida de la mostra.
    :param max_scanned: límit de població a recórrer (proves).
    :param num_threads: threads per a la classificació.
    :param tags_only: es passa a `classify_dataset`.
    :return: `(csv_path, json_path, summary)` de `write_results`, més els
        commits tabulars de cada elegible (`dataset_id -> commits`), per a la Fase 1.
    """
    clock = timing.PhaseClock()
    log.info(f"FASE 1: Reservoir sampling (objectiu={sample_size}, max_scanned={max_scanned})")
    with clock.phase("Mostreig"):
        sample, total_scanned = reservoir_sample_dataset_ids(
            iter_all_dataset_ids(), sample_size, max_scanned, keep=sample_entry
        )
    log.info(f"Mostra obtinguda: {len(sample)} datasets de {total_scanned} escanejats.")

    log.info(f"FASE 2: Classificant elegibilitat ({num_threads} threads, tags_only={tags_only})...")
    entries = [entry if isinstance(entry, tuple) else (entry, None) for entry in sample]
    indexed = [(i, ds_id, tags_only, metadata) for i, (ds_id, metadata) in enumerate(entries)]
    rows: list[dict] = []

    with clock.phase("Elegibilitat"), ThreadPoolExecutor(max_workers=num_threads) as executor:
        futures = {executor.submit(classify_dataset_safe, item): item for item in indexed}
        with tqdm(total=len(indexed), desc="Classificant datasets", unit=" ds") as pbar:
            for future in as_completed(futures):
                result = future.result()
                if result is not None:
                    rows.append(result)
                pbar.update(1)
                pbar.set_postfix({"elegibles": sum(1 for r in rows if r["eligible"])})

    log.info(f"Classificació completada: {len(rows)} datasets processats.")

    log.info("FASE 3: Escrivint resultats...")
    csv_path, json_path, summary = write_results(
        rows, total_scanned, {"sampling": clock.durations["Mostreig"], "eligibility": clock.durations["Elegibilitat"]})

    print(f"\n{'='*65}")
    print(f"  RESUM EMBUT — mostra de {summary['sample_size']} datasets aleatoris")
    print(f"{'='*65}")
    for k, v in summary.items():
        print(f"  {k:<40} {v}")
    print(f"{'='*65}")
    print("  Temps:")
    for line in clock.summary_lines():
        print(f"    {line}")
    print(f"\n  CSV:  {csv_path}")
    print(f"  JSON: {json_path}")
    print(f"  Fallades (detall): {FAILURES_LOG_PATH}\n")

    tabular_commits = {r["dataset_id"]: r["tabular_commits"] for r in rows if r["eligible"]}
    return csv_path, json_path, summary, tabular_commits


def engine_config(max_dataset_mb: float = DEFAULT_MAX_DATASET_MB,
                  min_distribution_distance: float = DEFAULT_MIN_DISTRIBUTION_DISTANCE,
                  max_memory_mb: float = DEFAULT_MAX_MEMORY_MB) -> EngineConfig:
    """
    Els llindars del motor per a una execució: els de `DEFAULT_CONFIG`, amb la
    mida màxima del dataset, el llindar de distribució i el límit de memòria
    que es donen, i els formats de l'execució (`tabular_formats`).

    :param max_dataset_mb: mida màxima del dataset, en MB (1 MB = 1024² bytes),
        sumant els fitxers de la versió antiga i de la nova. Per sobre, no es compara (`too_large`).
    :param min_distribution_distance: distància mínima entre les distribucions
        d'una columna per reportar-ne el canvi (C530, `c530_min_distance`).
    :param max_memory_mb: memòria real màxima de cada comparació, en MB. Cada parella es compara en un
        procés fill; si en necessita més, queda amb l'estat `memory_error` (T-59).
    :return: la configuració del motor.
    """
    return replace(DEFAULT_CONFIG, max_dataset_bytes=int(max_dataset_mb * MB), formats=tabular_formats(),
                   c530_min_distance=min_distribution_distance, max_memory_bytes=int(max_memory_mb * MB))


def report_documents(run_dir: str) -> dict[str, frozenset[str]]:
    """
    Els documents JSON de cada dataset que va trobar la Fase 0, de
    l'`eligibility_report.csv` de la carpeta de l'execució (columna
    `json_documents`, decisió T-47).

    :param run_dir: carpeta de l'execució.
    :return: `{dataset_id: grups de rutes}`; buit si no hi ha report o és d'una execució anterior.
    """
    path = os.path.join(run_dir, "eligibility_report.csv")
    if not os.path.exists(path):
        return {}
    report = pd.read_csv(path)
    if "json_documents" not in report.columns:
        return {}
    return {row.dataset_id: split_documents(row.json_documents) for row in report.itertuples()
            if split_documents(row.json_documents)}


def run_classification(versions_csv: str, config: EngineConfig = DEFAULT_CONFIG, resume: bool = False) -> str:
    """
    Fase 2: compara cada versió de `versions.csv` (Fase 1) amb la següent del
    mateix dataset i escriu a `OUTPUT_DIR`:

    - `change_classification.csv`: una fila per parell de versions i codi
      (`dataset_id, version_from, version_to, code, description`);
    - `comparison_status.csv`: una fila per parell de versions, també sense
      cap codi (`dataset_id, version_from, version_to, status, n_codes,
      format_from, format_to, n_files_from, n_files_to, n_files_dropped_from,
      n_files_dropped_to, n_rows_from, n_rows_to, n_columns_from, n_columns_to,
      size_bytes`).

    Per a cada dataset, `version_pairs` en forma les parelles de revisions i
    `compare_change_units` les compara amb el motor. Els documents JSON que va
    trobar la Fase 0 (`report_documents`) no es descarreguen. Una fallada d'un dataset
    queda a `failures.csv` i no atura la resta. Les files de cada dataset
    s'afegeixen als dos fitxers en acabar-lo: si l'execució s'atura a mitges,
    es conserva el que ja s'havia classificat, i `resume` la continua.

    :param versions_csv: un `versions.csv`.
    :param config: llindars del motor (`engine_config`); per reprendre, els mateixos de l'execució.
    :param resume: continua els fitxers que ja hi ha a `OUTPUT_DIR`: els datasets amb alguna fila a
        `comparison_status.csv` no es tornen a comparar. El que s'estava comparant quan es va aturar no
        en té cap, i es compara de nou.
    :return: ruta de `change_classification.csv`.
    """
    try:
        versions = pd.read_csv(versions_csv, dtype={"commit_sha": str})
    except pd.errors.EmptyDataError:  # la Fase 1 no va extreure cap versió
        versions = pd.DataFrame(columns=["dataset_id", "version_order", "commit_sha"])
    by_dataset = versions.groupby("dataset_id", sort=False)
    documents = report_documents(os.path.dirname(os.path.abspath(versions_csv)))
    log.info(f"Classificant canvis de {by_dataset.ngroups} datasets de {versions_csv} (datasets de fins a "
             f"{config.max_dataset_bytes / MB:g} MB; formats, per ordre: {', '.join(config.formats)}; "
             f"distància mínima entre distribucions: {config.c530_min_distance:g})...")

    output_csv = os.path.join(OUTPUT_DIR, "change_classification.csv")
    status_csv = os.path.join(OUTPUT_DIR, COMPARISON_STATUS_FILE)
    done: set[str] = set()
    if resume and os.path.exists(output_csv) and os.path.exists(status_csv):
        done = set(pd.read_csv(status_csv, usecols=["dataset_id"])["dataset_id"])
        log.info(f"Es reprèn la Fase 2: {len(done)} datasets ja comparats no es tornen a comparar")
    else:
        classification_frame([]).to_csv(output_csv, index=False, encoding="utf-8")
        status_frame([]).to_csv(status_csv, index=False, encoding="utf-8")
    for dataset_id, dataset_versions in by_dataset:
        if dataset_id in done:
            continue
        units_to_compare = version_pairs(dataset_versions)
        log.info(f"  - {dataset_id}: {len(units_to_compare)} parelles de versions")
        try:
            changes, statuses = compare_change_units(dataset_id, units_to_compare, HF_TOKEN, RETRY_CONFIG, config,
                                                     documents.get(dataset_id, frozenset()))
        except Exception as exc:
            category = errors.classify_error(exc)
            errors.append_failure_row(
                FAILURES_LOG_PATH, dataset_id=dataset_id, category=category, message=str(exc),
                retries_attempted=RETRY_CONFIG["max_retries"] if category in errors.RETRIED_CATEGORIES else 0,
                source="classification",
            )
            log.warning(f"    Fallada ({category.value}): {dataset_id}")
            continue
        classification_frame(changes).to_csv(output_csv, mode="a", header=False, index=False, encoding="utf-8")
        status_frame(statuses).to_csv(status_csv, mode="a", header=False, index=False, encoding="utf-8")

    log.info(f"Classificació escrita a {output_csv}, i l'estat de cada comparació a {status_csv}")
    return output_csv


# ---------------------------------------------------------------------------
# Punt d'entrada amb argparse
# ---------------------------------------------------------------------------

def positive_float(text: str) -> float:
    """
    Tipus d'argument de la CLI: un nombre més gran que 0.

    :raises argparse.ArgumentTypeError: si no ho és.
    """
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"no és un nombre: {text}") from None
    if value <= 0:
        raise argparse.ArgumentTypeError(f"ha de ser més gran que 0: {text}")
    return value


def fraction(text: str) -> float:
    """
    Tipus d'argument de la CLI: un nombre més gran que 0 i com a molt 1.

    :raises argparse.ArgumentTypeError: si no ho és.
    """
    value = positive_float(text)
    if value > 1:
        raise argparse.ArgumentTypeError(f"ha de ser com a molt 1: {text}")
    return value


def format_list(text: str) -> tuple[str, ...]:
    """
    Tipus d'argument de la CLI: formats tabulars separats per comes (p.e.
    `json,csv`).

    :raises argparse.ArgumentTypeError: si la llista és buida, té formats repetits o algun que el motor no sap llegir.
    """
    try:
        return check_formats(text.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


FORMATS_HELP = (
    "Formats tabulars de l'execució, separats per comes (p.e. json,csv). Substitueixen "
    "la llista de config/formats.toml, que llavors no es llegeix: només compten com a tabulars els formats que s'hi "
    "donen, a totes les fases. Sense l'opció, els del fitxer."
)


def parse_args() -> argparse.Namespace:
    """
    Arguments de la CLI. Sense cap argument mostra l'ajuda i surt, perquè
    una crida accidental no engegui una execució llarga.
    """
    parser = argparse.ArgumentParser(
        description="Filtratge de datasets de HF mitjançant mostreig (reservoir sampling).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--classify-versions", default=None, metavar="CSV",
        help=(
            "Classifica els canvis (C210-C530) entre versions consecutives "
            "d'aquest versions.csv (Fase 1) EN LLOC de fer un mostreig nou -- "
            "ignora --sample-size/--max-scanned/--threads/--seed/--tags-only. "
            "Útil per reclassificar les versions d'un run previ sense tornar a "
            "mostrejar; per encadenar mostreig+extracció+classificació en una "
            "sola execució, useu src/run_pipeline.py en lloc d'aquest flag."
        ),
    )
    parser.add_argument(
        "--resume", action="store_true",
        help=(
            "Amb --classify-versions: continua la Fase 2 d'una execució aturada a mitges, a la carpeta del "
            "versions.csv, en lloc de fer-ne una de nova. Els datasets que ja tenen files a "
            "comparison_status.csv no es tornen a comparar. Cal fer servir els mateixos --max-dataset-mb, "
            "--max-memory-mb, --min-distribution-distance i --formats que l'execució."
        ),
    )
    parser.add_argument(
        "--max-dataset-mb", type=positive_float, default=DEFAULT_MAX_DATASET_MB, metavar="MB",
        help=(
            "Amb --classify-versions: mida màxima del dataset (1 MB = 1024² bytes), sumant els fitxers de la "
            "versió antiga i de la nova. Els més grans no es descarreguen ni es comparen: queden amb l'estat "
            "too_large."
        ),
    )
    parser.add_argument(
        "--max-memory-mb", type=positive_float, default=DEFAULT_MAX_MEMORY_MB, metavar="MB",
        help=(
            "Amb --classify-versions: memòria real màxima de cada comparació (1 MB = 1024² bytes). Cada parella "
            "es compara en un procés fill; si en necessita més, s'atura i queda amb l'estat memory_error."
        ),
    )
    parser.add_argument(
        "--min-distribution-distance", type=fraction, default=DEFAULT_MIN_DISTRIBUTION_DISTANCE, metavar="D",
        help=(
            "Amb --classify-versions: distància mínima entre les distribucions d'una columna per reportar-ne el "
            "canvi (C530): Kolmogorov-Smirnov per a numèriques, variació total per a categòriques. Entre 0 i 1."
        ),
    )
    parser.add_argument("--formats", type=format_list, default=None, metavar="F1,F2,...", help=FORMATS_HELP)
    parser.add_argument(
        "--tags-only", action="store_true",
        help=(
            "Nomes permet elegibilitat via Criteri A (tags); el Criteri B mai "
            "s'avalua. Els datasets amb menys de 2 tags s'aturen al primer pas. "
            "Segueix verificant els commits substantius del Criteri A."
        ),
    )
    parser.add_argument(
        "--sample-size", "-n",
        type=int,
        default=2000,
        help=(
            "Nombre de datasets a incloure a la mostra final (reservoir size). "
            "Per defecte 2000: marge d'error ±0.51pp a 95%% de confiança, "
            "assumint p=0.0137 (proporció real observada, vegeu README)."
        ),
    )
    parser.add_argument(
        "--max-scanned", "-m",
        type=int,
        default=None,
        help=(
            "Límit de datasets a escanejar en total. "
            "Útil per a proves ràpides. Sense valor = escaneig complet."
        ),
    )
    parser.add_argument(
        "--threads", "-t",
        type=int,
        default=4,
        help="Nombre de threads per al processament paral·lel de la classificació.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Llavor aleatòria per a reproduïbilitat (opcional).",
    )
    parser.add_argument(
        "--retry-max-attempts",
        type=int,
        default=errors.DEFAULT_MAX_RETRIES,
        help="Nombre màxim de reintents davant rate limiting (429) o errors transitoris.",
    )
    parser.add_argument(
        "--retry-base-wait",
        type=float,
        default=errors.DEFAULT_BASE_WAIT_S,
        help="Espera inicial (segons) abans del primer reintent; es duplica a cada intent.",
    )
    parser.add_argument(
        "--retry-max-wait",
        type=float,
        default=errors.DEFAULT_MAX_WAIT_S,
        help="Espera màxima (segons) entre reintents (topall del backoff exponencial).",
    )

    if len(sys.argv) == 1:
        parser.print_help()
        sys.exit(0)

    args = parser.parse_args()
    if args.resume and not args.classify_versions:
        parser.error("--resume només es pot fer servir amb --classify-versions")
    return args


if __name__ == "__main__":

    args = parse_args()
    require_token()

    if args.seed is not None:
        random.seed(args.seed)
        log.info(f"Llavor aleatòria fixada a {args.seed} per a reproduïbilitat.")

    RETRY_CONFIG.update(
        max_retries=args.retry_max_attempts,
        base_wait_s=args.retry_base_wait,
        max_wait_s=args.retry_max_wait,
    )

    use_formats(args.formats)
    if args.resume:
        use_run_dir(os.path.dirname(os.path.abspath(args.classify_versions)))
    else:
        new_run_dir()
    if args.classify_versions:
        with timing.PhaseClock().phase("Fase 2 (classificació de canvis)"):
            run_classification(args.classify_versions, engine_config(args.max_dataset_mb, args.min_distribution_distance, args.max_memory_mb),
                               resume=args.resume)
    else:
        run_sampling(
            sample_size=args.sample_size,
            max_scanned=args.max_scanned,
            num_threads=args.threads,
            tags_only=args.tags_only,
        )
