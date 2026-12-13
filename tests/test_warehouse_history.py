"""
El magatzem incremental (T-49): diverses execucions carregades amb dbt de debò.
`run_1` és del motor antic (només el report, amb els noms i els motius
d'abans), `run_2` és la fixture sintètica i `run_3` torna a mirar dos datasets,
com `reprocess_runs.py`. No fa cap crida a la xarxa.
"""

import json
import shutil

import duckdb
import pandas as pd
import pytest

import build_warehouse as bw

FIXTURE = f"{bw.REPO_ROOT}/tests/fixtures/run_sample"
OLD_REASON = "ineligible: tags<2 i (branches<2 o substantive_commits<2)"
TAGS_A_FIRST_PAIR = ("918f09b384b3713c230529ad77468ed674b65be7", "760acc7bfda7ec19525c1fcdbe03d47f5dad7849")


def _write_old_run(run):
    """Una execució del motor antic: el report i el resum amb la mida i l'id al nom, i unes versions que no compten."""
    run.mkdir(parents=True)
    columns = ["dataset_id", "num_tags", "num_branches", "num_commits_substantive", "eligible", "eligibility_reason",
               "status", "error_category", "error"]
    rows = [
        ["org/old-eligible", 3, 1, 4, True, "Criteri A: tags>=2 amb commits substantius", "classified", "", ""],
        ["org/old-no-marks", 0, 1, 0, False, OLD_REASON, "classified", "", ""],
        ["org/old-few-commits", 0, 3, 1, False, OLD_REASON, "classified", "", ""],
        ["org/tags-a", 3, 1, 5, True, "Criteri A: tags>=2 amb commits substantius", "classified", "", ""],
        ["org/busy", 0, 1, 0, False, OLD_REASON, "classified", "", ""],
    ]
    pd.DataFrame(rows, columns=columns).to_csv(run / "eligibility_report_2000_1.csv", index=False)
    summary = {"timestamp": "2025-07-09T00:49:58", "sampling_method": "reservoir_sampling_R_Vitter_uniform_no_bias",
               "sample_size": 5, "population_scanned": 1000, "eligible_total": 2, "eligible_Criteri_A": 2,
               "eligible_Criteri_B": 0, "eligible": 2, "ineligible": 3, "access_restricted": 0, "errors": 0,
               "eligible_proportion": 0.4, "eligible_proportion_of_attempts": 0.4,
               "estimated_eligible_in_population": 400}
    (run / "funnel_summary_2000_1.json").write_text(json.dumps(summary), encoding="utf-8")
    shutil.copy(f"{FIXTURE}/versions.csv", run / "versions.csv")


def _write_reprocess_run(run):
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
    summary.update(timestamp="2026-02-01T09:00:00", sampling_method="reprocess_of_previous_runs", sample_size=2,
                   population_scanned=0, eligible_Criteri_A=1, eligible_Criteri_B=0, eligible=1, ineligible=0,
                   access_restricted=0, errors=1)
    (run / "funnel_summary.json").write_text(json.dumps(summary), encoding="utf-8")


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    """Les tres execucions, carregades amb `rebuild`, i el magatzem."""
    data = tmp_path_factory.mktemp("data")
    _write_old_run(data / "run_1")
    shutil.copytree(FIXTURE, data / "run_2")
    _write_reprocess_run(data / "run_3")
    warehouse = str(tmp_path_factory.mktemp("warehouse") / "hf_changes.duckdb")
    bw.rebuild(str(data), warehouse)
    return data, warehouse


def _query(warehouse, sql):
    with duckdb.connect(warehouse, read_only=True) as connection:
        return connection.execute(sql).fetchall()


def _dataset_runs(warehouse):
    return dict(_query(warehouse, "select dataset_id, run_id from dim_dataset"))


def test_every_run_with_a_report_is_loaded(history):
    _, warehouse = history
    runs = _query(warehouse, "select run_id, has_phases from hist_runs order by run_timestamp")
    assert runs == [("run_1", False), ("run_2", True), ("run_3", True)]


def test_the_newest_classified_run_wins(history):
    _, warehouse = history
    runs = _dataset_runs(warehouse)
    assert runs["org/tags-a"] == "run_3"
    assert runs["org/sessions-b"] == "run_2"


def test_a_classified_row_beats_a_newer_error(history):
    _, warehouse = history
    runs = _dataset_runs(warehouse)
    assert runs["org/one-session"] == "run_2"
    assert runs["org/busy"] == "run_1"


def test_old_eligible_datasets_without_the_current_engine_are_left_out(history):
    _, warehouse = history
    assert "org/old-eligible" not in _dataset_runs(warehouse)
    assert _query(warehouse, "select count(*) from fact_version where dataset_id = 'org/old-eligible'") == [(0,)]


def test_old_reasons_are_mapped_to_the_current_filters(history):
    _, warehouse = history
    outcomes = dict(_query(warehouse, "select dataset_id, eligibility_outcome from int_eligibility_report"))
    assert outcomes["org/old-no-marks"] == "no_version_marks"
    assert outcomes["org/old-few-commits"] == "no_tabular_commits"
    assert outcomes["org/busy"] == "no_version_marks"


def test_versions_and_comparisons_follow_the_chosen_run(history):
    _, warehouse = history
    versions = dict(_query(warehouse, "select dataset_id, count(*) from fact_version group by dataset_id"))
    assert versions == {"org/tags-a": 2, "org/sessions-b": 2, "org/tags-c": 2}
    units = _query(warehouse, "select count(*) from mart_change_units where dataset_id = 'org/tags-a'")
    assert units == [(1,)]


def test_the_sample_is_every_distinct_dataset(history):
    _, warehouse = history
    # 12 de la fixture, més els dos rebutjats de run_1 que només hi són allà
    assert _query(warehouse, "select n_datasets from mart_funnel where stage = 'sample'") == [(14,)]
    assert _query(warehouse, "select n_datasets from mart_funnel where stage = 'eligible'") == [(3,)]


def test_loading_a_run_again_changes_nothing(history):
    data, warehouse = history
    before = _query(warehouse, "select run_id, count(*) from hist_eligibility_report group by run_id order by run_id")
    datasets = _dataset_runs(warehouse)

    bw.load_run(str(data / "run_2"), warehouse)

    after = _query(warehouse, "select run_id, count(*) from hist_eligibility_report group by run_id order by run_id")
    assert after == before
    assert _dataset_runs(warehouse) == datasets
