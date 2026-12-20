"""
Refer les mostres de les execucions fetes amb un altre criteri (T-60): quines falten,
amb quins datasets, i com es reprèn una que es va aturar. No fa cap crida a la xarxa.
"""

import json

import pandas as pd
import pytest

import eligibility_scan as es
import reprocess_runs as rr
import version_extractor as ve

CURRENT = {"session_gap_hours": es.MIN_SUBSTANTIVE_GAP_HOURS, "max_commits": es.MAX_COMMITS,
           "max_versions": es.MAX_VERSIONS}


def _write_run(data, run_id, method=es.SAMPLING_METHOD, datasets=("org/a", "org/b"), **summary):
    run = data / f"run_{run_id}"
    run.mkdir(parents=True)
    pd.DataFrame({"dataset_id": datasets, "eligible": False}).to_csv(run / "eligibility_report_2_1.csv", index=False)
    (run / "funnel_summary_2_1.json").write_text(
        json.dumps({"sampling_method": method, "population_scanned": 1000, **summary}), encoding="utf-8")
    return str(run)


@pytest.fixture
def calls(monkeypatch):
    """Les Fases 0, 1 i 2 simulades: `org/a` és elegible."""
    seen = []
    row = {"num_tags": 0, "num_branches": 1, "num_tabular_commits": 2, "status": "classified", "error_category": "",
           "error": ""}

    def classify_sample(entries, threads):
        seen.append(("phase_0", [dataset_id for dataset_id, _ in entries]))
        return [{"dataset_id": d, **row, "eligible": d == "org/a", "tabular_commits": ["c1", "c2"] if d == "org/a" else [],
                 "eligibility_reason": es.ELIGIBILITY_REASONS["B" if d == "org/a" else "one_session"]} for d, _ in entries]

    def run_extraction(report_csv, versions_csv, token, retry, tabular_commits=None):
        seen.append(("phase_1", tabular_commits))
        open(versions_csv, "w").close()

    monkeypatch.setattr(es, "classify_sample", classify_sample)
    monkeypatch.setattr(ve, "run_extraction", run_extraction)
    monkeypatch.setattr(es, "run_classification",
                        lambda versions_csv, config, resume: seen.append(("phase_2", config.max_memory_bytes, resume)))
    for name in ("OUTPUT_DIR", "FAILURES_LOG_PATH"):
        monkeypatch.setattr(es, name, getattr(es, name))
    monkeypatch.setattr(ve, "FAILURES_LOG_PATH", ve.FAILURES_LOG_PATH)
    return seen


def test_only_the_random_samples_of_another_criterion_are_redone(tmp_path):
    old = _write_run(tmp_path, 2)
    _write_run(tmp_path, 3, method="reprocess_of_previous_runs")
    _write_run(tmp_path, 16, **CURRENT)
    (tmp_path / "run_7").mkdir()

    assert rr.old_samples(str(tmp_path)) == [old]


def test_the_whole_sample_goes_through_the_three_phases_in_a_new_folder(tmp_path, calls):
    old = _write_run(tmp_path, 2)

    new = rr.reprocess(old, threads=1, max_memory_mb=100, data_dir=str(tmp_path))

    assert new == str(tmp_path / "run_3")
    assert calls == [("phase_0", ["org/a", "org/b"]), ("phase_1", {"org/a": ["c1", "c2"]}),
                     ("phase_2", 100 * es.MB, True)]
    summary = json.loads((tmp_path / "run_3" / "funnel_summary.json").read_text(encoding="utf-8"))
    assert summary["sampling_method"] == "same_sample_as_run_2"
    assert (summary["population_scanned"], summary["sample_size"], summary["eligible"]) == (1000, 2, 1)
    assert rr.new_run_of(old, str(tmp_path)) == new and rr.is_finished(new)
    assert sorted(p.name for p in (tmp_path / "run_2").iterdir()) == ["eligibility_report_2_1.csv",
                                                                     "funnel_summary_2_1.json"]


def test_a_sample_stopped_in_phase_2_goes_on_in_the_same_folder(tmp_path, calls):
    old = _write_run(tmp_path, 2)
    started = tmp_path / "run_3"
    started.mkdir()
    (started / "funnel_summary.json").write_text(
        json.dumps({"sampling_method": "same_sample_as_run_2", **CURRENT}), encoding="utf-8")
    (started / "versions.csv").write_text("", encoding="utf-8")

    assert not rr.is_finished(str(started))
    assert rr.reprocess(old, threads=1, max_memory_mb=100, data_dir=str(tmp_path)) == str(started)

    assert [c[0] for c in calls] == ["phase_2"]
    assert rr.is_finished(str(started))
