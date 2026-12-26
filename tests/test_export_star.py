"""
Tests de les dades que es publiquen (`export_star.py` i `web/`), sense xarxa.
"""

import csv
import io
import json
import os
import re
import zipfile

import duckdb
import pytest

import build_warehouse as bw
import export_star as ex

WEB = os.path.join(bw.REPO_ROOT, "web")


@pytest.fixture
def exported(warehouse, tmp_path):
    """Els fitxers publicats del magatzem de la fixture."""
    return tmp_path, ex.export(warehouse, str(tmp_path))


def test_only_the_gold_layer_is_exported(exported, warehouse):
    folder, tables = exported

    assert {"fact_version", "fact_dataset", "dim_dataset", "mart_funnel"} <= set(tables)
    assert all(name.startswith(ex.GOLD_PREFIXES) for name in tables)
    with duckdb.connect(str(folder / "hf_star_schema.duckdb"), read_only=True) as new, \
            duckdb.connect(warehouse, read_only=True) as old:
        assert [name for (name,) in new.execute("select table_name from duckdb_tables() order by 1").fetchall()] == tables
        for name in tables:
            assert new.table(name).count("*").fetchone() == old.table(name).count("*").fetchone(), name
    assert sorted(os.listdir(folder)) == ["app.duckdb", "hf_star_schema.duckdb", "hf_star_schema_csv.zip",
                                         "sizes.json"]
    sizes = json.loads((folder / "sizes.json").read_text())
    with zipfile.ZipFile(folder / "hf_star_schema_csv.zip") as z:
        z.extractall(folder / "csv")
    # Els CSV, un cop extrets: no el que ocupa el zip.
    files = [folder / "hf_star_schema.duckdb", folder / "csv" / "versions.csv", folder / "csv" / "datasets.csv"]
    assert sizes == {file.name: os.path.getsize(file) for file in files}


def test_the_app_file_has_exactly_the_tables_the_interface_reads(exported):
    """`app.duckdb` és el que baixa el navegador (T-74): ni en falta cap, ni n'hi ha cap de sobra."""
    folder, _ = exported
    read = set()
    for name in ("data.py", "star.py"):
        with open(os.path.join(bw.REPO_ROOT, "ui", name), encoding="utf-8") as f:
            read |= set(re.findall(r"(?:from|join) ((?:dim|fact|mart)_\w+)", f.read()))
    with duckdb.connect(str(folder / "app.duckdb"), read_only=True) as app:
        tables = {name for (name,) in app.execute("select table_name from duckdb_tables()").fetchall()}
    assert tables == set(ex.APP_TABLES) == read


def test_there_is_one_flat_csv_per_star(exported):
    folder, _ = exported

    with zipfile.ZipFile(folder / "hf_star_schema_csv.zip") as archive:
        assert archive.namelist() == ["versions.csv", "datasets.csv"]
        versions = list(csv.DictReader(io.StringIO(archive.read("versions.csv").decode("utf-8"))))
        datasets = list(csv.DictReader(io.StringIO(archive.read("datasets.csv").decode("utf-8"))))
    assert len(versions) == 7 and len(datasets) == 12
    # desnormalitzats: els atributs de les dimensions hi són, les claus subrogades no
    assert {"dataset_id", "version_kind", "differences", "owner", "run_origin", "n_rows"} <= set(versions[0])
    assert {"dataset_id", "eligibility", "license", "downloads_bin", "num_tags"} <= set(datasets[0])
    assert not [column for column in [*versions[0], *datasets[0]] if column.endswith("_key")]


def test_a_missing_warehouse_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        ex.export(str(tmp_path / "missing.duckdb"), str(tmp_path / "out"))


@pytest.mark.parametrize("name", ["app.duckdb", "hf_star_schema.duckdb"])
def test_the_interface_can_read_the_published_data(monkeypatch, name):
    """Les dades de `web/data/` i la interfície es publiquen juntes: si canvia l'esquema, s'han de tornar a exportar."""
    monkeypatch.setenv("WAREHOUSE_PATH", os.path.join(WEB, "data", name))
    monkeypatch.syspath_prepend(os.path.join(bw.REPO_ROOT, "ui"))
    import streamlit as st

    import data
    import star

    st.cache_data.clear()
    st.cache_resource.clear()
    assert data.key_figures()["sampled"] == data.star_count(star.DATASETS, {})
    for s in (star.VERSIONS, star.DATASETS):
        data.star_measures(s, {})
        data.star_quarter_stats(s, {}, next(iter(s.dates)), s.over_time[0])
        for key in s.attributes:
            data.star_groups(s, {}, key)
    found = data.search_datasets(page_size=1).rows["dataset_id"].iloc[0]
    assert data.dataset_detail(found) and len(data.dataset_versions(found)) >= 2
    data.dataset_comparisons(found), data.dataset_changes(found), data.code_counts()
    data.dataset_evidence(found), data.bin_ranges(), data.run_info()
    st.cache_resource.clear()


def test_vercel_publishes_every_page_of_the_interface(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(bw.REPO_ROOT, "ui"))
    import shell

    with open(os.path.join(bw.REPO_ROOT, "vercel.json"), encoding="utf-8") as f:
        (rewrite,) = json.load(f)["rewrites"]
    pages = rewrite["source"].strip("/()").split("|")
    assert pages == [entry["title"].lower() for entry in shell.PAGES[1:]]
