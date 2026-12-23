"""
El magatzem incremental (T-49, T-60): diverses execucions i els codis de MLEvol
carregats amb dbt de debò. `run_1` és d'un altre criteri d'elegibilitat, `run_2`
és la fixture sintètica, `run_3` torna a mirar dos datasets i `metadata_1` porta
codis de metadades. No fa cap crida a la xarxa.
"""

import json
import shutil

import duckdb
import pandas as pd
import pytest

import build_warehouse as bw

FIXTURE = f"{bw.REPO_ROOT}/tests/fixtures/run_sample"
TAGS_A_FIRST_PAIR = ("918f09b384b3713c230529ad77468ed674b65be7", "760acc7bfda7ec19525c1fcdbe03d47f5dad7849")
TAGS_C_PAIR = ("7fb649d1127aad5b2f8ef7df739cd71d6ac82df3", "df1ccbc65c03fe212ced98ac5a4ccbac92009d86")


def _write_run_with_another_criterion(run):
    """La fixture, amb 6 h entre sessions i un dataset que no és a cap altra execució."""
    shutil.copytree(FIXTURE, run)
    summary = json.loads((run / "funnel_summary.json").read_text(encoding="utf-8"))
    summary["session_gap_hours"] = 6.0
    (run / "funnel_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    report = pd.read_csv(run / "eligibility_report.csv", dtype=str, keep_default_na=False)
    report.loc[report["dataset_id"] == "org/busy", "dataset_id"] = "org/only-in-the-old-run"
    report.to_csv(run / "eligibility_report.csv", index=False)


def _write_second_run(run):
    """Una execució que torna a mirar org/tags-a (ara amb dues versions) i org/one-session (ara amb error)."""
    run.mkdir(parents=True)
    report = pd.read_csv(f"{FIXTURE}/eligibility_report.csv", dtype=str, keep_default_na=False)
    report = report[report["dataset_id"].isin(["org/tags-a", "org/one-session"])].copy()
    failed = report["dataset_id"] == "org/one-session"
    report.loc[failed, ["eligibility_reason", "status", "error_category", "error"]] = [
        "", "error", "rate_limited", "429 Client Error"]
    report.to_csv(run / "eligibility_report.csv", index=False)

    versions = pd.read_csv(f"{FIXTURE}/versions.csv", dtype=str, keep_default_na=False)
    versions[(versions["dataset_id"] == "org/tags-a") & (versions["version_order"] != "3")].to_csv(
        run / "versions.csv", index=False)
    for name in ("comparison_status.csv", "change_classification.csv"):
        rows = pd.read_csv(f"{FIXTURE}/{name}", dtype=str, keep_default_na=False)
        pair = (rows["dataset_id"] == "org/tags-a") & (rows["version_from"] == TAGS_A_FIRST_PAIR[0]) & (
            rows["version_to"] == TAGS_A_FIRST_PAIR[1])
        rows[pair].to_csv(run / name, index=False)

    summary = json.loads(open(f"{FIXTURE}/funnel_summary.json", encoding="utf-8").read())
    summary.update(timestamp="2026-02-01T09:00:00", sample_size=2, eligible_Criteri_A=1, eligible_Criteri_B=0,
                   eligible=1, ineligible=0, access_restricted=0, errors=1)
    (run / "funnel_summary.json").write_text(json.dumps(summary), encoding="utf-8")


def _write_metadata(folder, rows, evidence=()):
    """Una carpeta de MLEvol: `(dataset_id, (version_from, version_to), codi)`."""
    folder.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([[d, *pair, code, "de MLEvol"] for d, pair, code in rows],
                 columns=["dataset_id", "version_from", "version_to", "code", "description"]).to_csv(
        folder / "change_classification.csv", index=False)
    if evidence:
        pd.DataFrame([{"dataset_id": d, "version_from": pair[0], "version_to": pair[1], "code": code,
                       "elemento": "license", "description": "", "evidence": "mit -> apache-2.0",
                       "file": "README.md", "origin": "card", "interes": "sí"} for d, pair, code in evidence]).to_csv(
            folder / "change_evidence.csv", index=False)


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    """Tot el de la carpeta de dades, carregat amb `rebuild`, i el magatzem."""
    data = tmp_path_factory.mktemp("data")
    _write_run_with_another_criterion(data / "run_1")
    shutil.copytree(FIXTURE, data / "run_2")
    _write_second_run(data / "run_3")
    _write_metadata(data / "metadata_1",
                    [("org/tags-a", TAGS_A_FIRST_PAIR, "C100"), ("org/tags-c", TAGS_C_PAIR, "C610"),
                     ("org/unknown", ("aaa", "bbb"), "C610")],
                    evidence=[("org/tags-a", TAGS_A_FIRST_PAIR, "C100")])
    warehouse = str(tmp_path_factory.mktemp("warehouse") / "hf_changes.duckdb")
    bw.rebuild(str(data), warehouse)
    return data, warehouse


def _query(warehouse, sql):
    with duckdb.connect(warehouse, read_only=True) as connection:
        return connection.execute(sql).fetchall()


def _dataset_runs(warehouse):
    return dict(_query(warehouse, "select d.dataset_id, r.run_id from fact_dataset as f "
                                  "inner join dim_dataset as d using (dataset_key) inner join dim_run as r using (run_key)"))


def _codes(warehouse, dataset_id, source):
    return {row[0] for row in _query(
        warehouse, f"select code from int_change_classification "
                   f"where dataset_id = '{dataset_id}' and source = '{source}'")}


def test_only_runs_with_the_current_criterion_are_loaded(history):
    _, warehouse = history
    assert _query(warehouse, "select run_id from hist_runs order by run_timestamp") == [("run_2",), ("run_3",)]
    assert "org/only-in-the-old-run" not in _dataset_runs(warehouse)


def test_the_newest_classified_run_wins(history):
    _, warehouse = history
    runs = _dataset_runs(warehouse)
    assert runs["org/tags-a"] == "run_3"
    assert runs["org/sessions-b"] == "run_2"


def test_a_classified_row_beats_a_newer_error(history):
    _, warehouse = history
    assert _dataset_runs(warehouse)["org/one-session"] == "run_2"


def test_a_repeated_dataset_that_does_not_coincide_is_recorded(history, caplog):
    """`run_3` té dues versions d'org/tags-a, i `run_2`, tres; la comparació que tenen totes dues és igual."""
    _, warehouse = history
    rows = _query(warehouse, "select dataset_id, run_id, other_run_id, is_comparable, n_shared_comparisons, "
                             "differences from int_repeated_datasets order by dataset_id")
    assert rows == [("org/one-session", "run_2", "run_3", False, 0, None),
                    ("org/tags-a", "run_3", "run_2", True, 1, "versions")]
    with caplog.at_level("INFO"):
        bw._log_repeated(warehouse)
    assert "2 datasets són a més d'una execució; 1 es poden comparar, i 1 no coincideixen" in caplog.text
    assert [r.levelname for r in caplog.records if "org/tags-a" in r.message] == ["WARNING"]


def test_a_different_code_for_the_same_commits_is_recorded(tmp_path):
    """La mateixa execució dues vegades: coincideix, fins que un codi canvia."""
    data = tmp_path / "data"
    shutil.copytree(FIXTURE, data / "run_1")
    shutil.copytree(FIXTURE, data / "run_2")
    codes = pd.read_csv(data / "run_2" / "change_classification.csv", dtype=str, keep_default_na=False)
    assert codes.loc[0, "code"] == "C221"
    codes.loc[0, "code"] = "C222"
    codes.to_csv(data / "run_2" / "change_classification.csv", index=False)
    warehouse = str(tmp_path / "hf_changes.duckdb")
    bw.rebuild(str(data), warehouse)
    assert _query(warehouse, "select dataset_id, differences, n_different_comparisons from int_repeated_datasets "
                             "where differences is not null") == [(codes.loc[0, "dataset_id"], "comparisons", 1)]


def test_versions_and_comparisons_follow_the_chosen_run(history):
    _, warehouse = history
    versions = dict(_query(warehouse, "select dataset_id, count(*) from fact_version "
                                      "inner join mart_version_detail using (version_key) group by dataset_id"))
    assert versions == {"org/tags-a": 2, "org/sessions-b": 2, "org/tags-c": 2}
    units = _query(warehouse, "select count(*) from mart_change_units where dataset_id = 'org/tags-a'")
    assert units == [(1,)]


def test_the_sample_is_every_distinct_dataset(history):
    _, warehouse = history
    assert _query(warehouse, "select n_datasets from mart_funnel where stage = 'sample'") == [(12,)]
    assert _query(warehouse, "select n_datasets from mart_funnel where stage = 'eligible'") == [(3,)]


def test_metadata_codes_are_added_to_the_codes_of_the_engine(history):
    _, warehouse = history
    engine = _codes(warehouse, "org/tags-a", "run")
    assert engine and "C100" not in engine
    assert _codes(warehouse, "org/tags-a", "metadata") == {"C100"}
    differences = _query(warehouse, "select differences from fact_version inner join dim_differences "
                                    "using (differences_key) inner join mart_version_detail using (version_key) "
                                    "where dataset_id = 'org/tags-a' and version_order = 2")
    assert differences == [("+".join(sorted(engine | {"C100"})),)]
    n_codes = _query(warehouse, "select n_codes from mart_change_units where dataset_id = 'org/tags-a'")
    assert n_codes == [(len(engine) + 1,)]
    evidence = _query(warehouse, "select dataset_id, code, evidence from mart_change_evidence")
    assert evidence == [("org/tags-a", "C100", "mit -> apache-2.0")]


def test_each_run_and_code_says_who_made_it(history):
    _, warehouse = history
    assert _query(warehouse, "select distinct origin from dim_run where run_id <> 'Unknown'") == [("Joan",)]
    origins = _query(warehouse, "select source, string_agg(distinct origin, ',') from int_change_classification "
                                "group by source order by source")
    assert origins == [("metadata", "MLEvol"), ("run", "Joan")]
    mixed = _query(warehouse, "select code_origins from fact_version inner join dim_differences "
                              "using (differences_key) inner join mart_version_detail using (version_key) "
                              "where dataset_id = 'org/tags-a' and version_order = 2")
    assert mixed == [("Joan, MLEvol",)]
    assert _query(warehouse, "select origin from mart_version_codes "
                             "where dataset_id = 'org/tags-a' and code = 'C100'") == [("MLEvol",)]


def test_a_run_listed_in_the_seed_is_from_mlevol(tmp_path):
    shutil.copytree(FIXTURE, tmp_path / "run_931")
    warehouse = str(tmp_path / "hf_changes.duckdb")

    bw.load_run(str(tmp_path / "run_931"), warehouse)

    assert _query(warehouse, "select origin from dim_run where run_id = 'run_931'") == [("MLEvol",)]
    assert _query(warehouse, "select distinct origin from mart_version_codes") == [("MLEvol",)]


def test_metadata_codes_of_unknown_commits_are_not_shown(history):
    _, warehouse = history
    assert _codes(warehouse, "org/unknown", "metadata") == set()


def test_loading_a_run_again_changes_nothing(history):
    data, warehouse = history
    tables = "select run_id, count(*) from hist_eligibility_report group by run_id order by run_id"
    before, datasets = _query(warehouse, tables), _dataset_runs(warehouse)

    bw.load_run(str(data / "run_2"), warehouse)

    assert _query(warehouse, tables) == before
    assert _dataset_runs(warehouse) == datasets
    assert _codes(warehouse, "org/tags-a", "metadata") == {"C100"}


def test_a_new_metadata_folder_adds_codes_and_keeps_the_rest(history):
    data, warehouse = history
    engine, datasets = _codes(warehouse, "org/tags-a", "run"), _dataset_runs(warehouse)
    _write_metadata(data / "metadata_2", [("org/tags-a", TAGS_A_FIRST_PAIR, "C100"),
                                          ("org/tags-a", TAGS_A_FIRST_PAIR, "C621")])

    bw.load_metadata(str(data / "metadata_2"), warehouse)

    assert _codes(warehouse, "org/tags-a", "metadata") == {"C100", "C621"}
    assert _codes(warehouse, "org/tags-a", "run") == engine
    assert _codes(warehouse, "org/tags-c", "metadata") == {"C610"}
    assert _dataset_runs(warehouse) == datasets


def test_a_metadata_folder_with_codes_of_the_engine_is_refused(tmp_path, history):
    _write_metadata(tmp_path / "metadata_9", [("org/tags-a", TAGS_A_FIRST_PAIR, "C421")])
    with pytest.raises(ValueError, match="C421"):
        bw.load_metadata(str(tmp_path / "metadata_9"), history[1])
    assert bw.main(["--metadata-dir", str(tmp_path / "metadata_9"), "--warehouse", history[1]]) == 1
