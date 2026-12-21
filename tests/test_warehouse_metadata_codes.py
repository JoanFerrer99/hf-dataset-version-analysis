"""
Els codis de metadades (T-48) venen d'una altra font, i poden sortir a una
versió que no s'ha pogut comparar. El magatzem els ha d'ensenyar, i no
els ha de comptar com a comparació feta. D'on surten (change_evidence.csv) es
veu a l'Explorer.
"""

import json
import os
import shutil
import subprocess

import duckdb
import pandas as pd
import pytest
import streamlit as st

import build_warehouse as bw

TOO_LARGE = {"dataset_id": "org/tags-c", "version_from": "7fb649d1127aad5b2f8ef7df739cd71d6ac82df3",
             "version_to": "df1ccbc65c03fe212ced98ac5a4ccbac92009d86"}


EVIDENCE = [
    {**TOO_LARGE, "code": "C100", "elemento": "license", "description": "The license changed",
     "evidence": "license: mit -> apache-2.0", "file": "README.md", "origin": "card", "interes": "sí (declarado)"},
    {**TOO_LARGE, "code": "C000/C100", "elemento": "pretty_name", "description": "New title", "evidence": "",
     "file": "README.md", "origin": "card", "interes": "no (sin decidir)"},
]


@pytest.fixture(scope="module")
def gold_path(tmp_path_factory):
    """El magatzem de la fixture, amb un C100 a la comparació massa gran (org/tags-c) i d'on surt."""
    folder = tmp_path_factory.mktemp("metadata_codes")
    run_dir, path = str(folder / "run_1"), str(folder / "gold.duckdb")
    shutil.copytree(os.path.join(bw.REPO_ROOT, "tests", "fixtures", "run_sample"), run_dir)
    codes = pd.read_csv(os.path.join(run_dir, "change_classification.csv"))
    codes = pd.concat([codes, pd.DataFrame([{**TOO_LARGE, "code": "C100", "description": "Metadades"}])])
    codes.to_csv(os.path.join(run_dir, "change_classification.csv"), index=False)
    status = pd.read_csv(os.path.join(run_dir, "comparison_status.csv"))
    status.loc[status["status"] == "too_large", "n_codes"] = 1
    status.to_csv(os.path.join(run_dir, "comparison_status.csv"), index=False)
    pd.DataFrame(EVIDENCE).to_csv(os.path.join(run_dir, "change_evidence.csv"), index=False)
    subprocess.run([bw.dbt_executable(), "build", "--project-dir", bw.PROJECT_DIR, "--profiles-dir", bw.PROJECT_DIR,
                    "--target-path", str(folder / "target"), "--vars", json.dumps({"run_dir": run_dir})],
                   cwd=bw.REPO_ROOT, env={**os.environ, "WAREHOUSE_PATH": path}, check=True, capture_output=True)
    return path


@pytest.fixture(scope="module")
def gold(gold_path):
    with duckdb.connect(gold_path, read_only=True) as connection:
        yield connection


@pytest.fixture
def data(gold_path, monkeypatch):
    """`ui/data.py`, apuntant a aquest magatzem."""
    monkeypatch.setenv("WAREHOUSE_PATH", gold_path)
    monkeypatch.syspath_prepend(os.path.join(bw.REPO_ROOT, "ui"))
    st.cache_resource.clear()
    st.cache_data.clear()
    import data
    yield data
    st.cache_resource.clear()
    st.cache_data.clear()


def test_the_code_is_shown_even_if_the_tables_were_not_compared(gold):
    row = gold.sql("select differences from fact_version inner join dim_differences using (differences_key) "
                   "inner join mart_version_detail using (version_key) "
                   "where dataset_id = 'org/tags-c' and version_label = 'v2'").fetchone()

    assert row == ("C100",)


def test_the_pair_is_still_not_a_comparison_made(gold):
    assert gold.sql("select count(*) from mart_change_units where is_compared").fetchone() == (3,)
    share = gold.sql("select n_units, share_of_compared_units from mart_code_frequency where code = 'C100'").fetchone()
    assert share[1] in (None, 0)


def test_every_change_found_by_the_tool_is_kept_with_whether_it_counts(gold):
    rows = gold.sql("select label_to, code, counts from mart_change_evidence order by code").fetchall()

    assert rows == [("v2", "C000/C100", False), ("v2", "C100", True)]


def test_the_explorer_shows_where_a_metadata_code_comes_from(data):
    changes = data.dataset_changes("org/tags-c")
    evidence = data.dataset_evidence("org/tags-c")

    assert changes.loc[changes["code"] == "C100", "evidence"].tolist() == ["license: mit -> apache-2.0"]
    assert evidence["counts"].tolist() == [False, True]
    assert data.dataset_evidence("org/tags-a").empty
