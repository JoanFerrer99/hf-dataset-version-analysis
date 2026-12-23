"""
Tests unitaris per a `src/run_pipeline.py`.

Cobreixen `eligibility_scan.new_run_dir` (numeració de carpetes `run_<id>`)
i `run_full_pipeline`: l'ordre de crides, que el `csv_path` de la Fase 0
arriba a la Fase 1 i el `versions.csv` de la Fase 1 a la Fase 2, que TOTS els outputs d'una execució es
redirigeixen a la mateixa carpeta `run_<id>/`, i els flags `--input-csv`/`--skip-*`. Cada fase
individual (`eligibility_scan.run_sampling`, `version_extractor.
run_extraction`, `eligibility_scan.run_classification`) ja té els seus
propis tests -- aquí es pegen amb `monkeypatch` per no tornar-les a
exercir.
"""

import os
import sys

import pandas as pd
import pytest

import eligibility_scan as es
import run_pipeline as rp
import version_extractor as ve


class TestNewRunDir:
    def test_no_existing_runs_starts_at_1(self, monkeypatch, tmp_path):
        monkeypatch.setattr(es, "DATA_DIR", str(tmp_path))
        assert es.new_run_dir() == str(tmp_path / "run_1")
        assert os.path.isdir(tmp_path / "run_1")

    def test_picks_max_plus_one(self, monkeypatch, tmp_path):
        monkeypatch.setattr(es, "DATA_DIR", str(tmp_path))
        (tmp_path / "run_1").mkdir()
        (tmp_path / "run_3").mkdir()
        assert es.new_run_dir() == str(tmp_path / "run_4")

    def test_missing_parent_is_created(self, tmp_path):
        assert es.new_run_dir(str(tmp_path / "census_income")) == str(tmp_path / "census_income" / "run_1")

    def test_redirects_the_outputs_of_the_module(self, monkeypatch, tmp_path):
        monkeypatch.setattr(es, "DATA_DIR", str(tmp_path))
        run_dir = es.new_run_dir()
        assert es.OUTPUT_DIR == run_dir
        assert es.FAILURES_LOG_PATH == os.path.join(run_dir, "failures.csv")


def _patch_base_output_dir(monkeypatch, tmp_path):
    # Les carpetes run_<id> es creen dins de tmp_path; es restaura la sortida (i els formats) en acabar.
    monkeypatch.setattr(es, "TABULAR_FORMATS", None)
    monkeypatch.setattr(es, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(es, "OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))
    monkeypatch.setattr(ve, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))


def _patch_run_sampling(monkeypatch, calls, eligibility_csv, eligible_total):
    def fake_run_sampling(**kwargs):
        calls.append(("run_sampling", kwargs))
        return eligibility_csv, "funnel_summary.json", {"eligible": eligible_total}, {"org/ds": ["c1"]}

    monkeypatch.setattr(es, "run_sampling", fake_run_sampling)


def _patch_run_extraction(monkeypatch, calls):
    def fake_run_extraction(input_csv, output_csv, hf_token, retry_config, compute_size=True, tabular_commits=None):
        calls.append(("run_extraction", input_csv, output_csv, compute_size, tabular_commits))
        return {"n_eligible": 1, "n_rows_written": 1}

    monkeypatch.setattr(ve, "run_extraction", fake_run_extraction)


def _patch_run_classification(monkeypatch, calls, output_csv="change_classification.csv"):
    def fake_run_classification(versions_csv, config=None):
        calls.append(("run_classification", versions_csv, config))
        return output_csv

    monkeypatch.setattr(es, "run_classification", fake_run_classification)


class TestRunFullPipeline:
    def test_each_phase_reads_the_output_of_the_previous_one(self, monkeypatch, tmp_path):
        _patch_base_output_dir(monkeypatch, tmp_path)
        calls = []
        eligibility_csv = str(tmp_path / "run_1" / "eligibility_report.csv")
        _patch_run_sampling(monkeypatch, calls, eligibility_csv, eligible_total=1)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls)

        result = rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=None, skip_version_extraction=False, skip_classification=False, skip_size=False,
        )

        assert [c[0] for c in calls] == ["run_sampling", "run_extraction", "run_classification"]
        assert calls[1][1] == eligibility_csv  # Fase 1 llegeix el CSV de la Fase 0
        assert calls[1][4] == {"org/ds": ["c1"]}  # i rep en memòria els commits tabulars de la Fase 0
        assert calls[2][1] == calls[1][2]  # Fase 2 llegeix el versions.csv que escriu la Fase 1
        assert result["run_dir"] == str(tmp_path / "run_1")
        assert result["eligibility_csv"] == eligibility_csv
        assert result["eligible"] == 1
        assert result["versions_csv"] == str(tmp_path / "run_1" / "versions.csv")
        assert result["change_classification_csv"] == "change_classification.csv"

    def test_all_phase_outputs_redirected_to_the_same_run_dir(self, monkeypatch, tmp_path):
        _patch_base_output_dir(monkeypatch, tmp_path)
        calls = []
        _patch_run_sampling(monkeypatch, calls, str(tmp_path / "run_1" / "eligibility_report.csv"), eligible_total=1)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls)

        rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=None, skip_version_extraction=False, skip_classification=False, skip_size=False,
        )

        expected_run_dir = str(tmp_path / "run_1")
        assert es.OUTPUT_DIR == expected_run_dir
        assert es.FAILURES_LOG_PATH == ve.FAILURES_LOG_PATH == os.path.join(expected_run_dir, "failures.csv")
        assert os.path.isdir(expected_run_dir)

    def test_calling_twice_in_the_same_process_does_not_nest_run_dirs(self, monkeypatch, tmp_path):
        # Regressió: la carpeta nova es calculava a partir de la sortida de
        # l'execució anterior, i una segona crida al mateix procés generava
        # run_1/run_1/... Ara sempre es parteix de `es.DATA_DIR`.
        _patch_base_output_dir(monkeypatch, tmp_path)
        calls = []
        _patch_run_sampling(monkeypatch, calls, str(tmp_path / "run_1" / "eligibility_report.csv"), eligible_total=1)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls)

        first = rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=None, skip_version_extraction=False, skip_classification=False, skip_size=False,
        )
        second = rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=None, skip_version_extraction=False, skip_classification=False, skip_size=False,
        )

        assert first["run_dir"] == str(tmp_path / "run_1")
        assert second["run_dir"] == str(tmp_path / "run_2")

    def test_generated_files_grouped_by_phase(self, monkeypatch, tmp_path):
        _patch_base_output_dir(monkeypatch, tmp_path)
        calls = []
        eligibility_csv = str(tmp_path / "run_1" / "eligibility_report.csv")
        _patch_run_sampling(monkeypatch, calls, eligibility_csv, eligible_total=1)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls, output_csv=str(tmp_path / "run_1" / "change_classification.csv"))

        result = rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=None, skip_version_extraction=False, skip_classification=False, skip_size=False,
        )

        files = result["generated_files"]
        assert files["Fase 0 (mostreig i elegibilitat)"] == [eligibility_csv, "funnel_summary.json"]
        assert files["Fase 1 (versions)"] == [str(tmp_path / "run_1" / "versions.csv")]
        assert files["Fase 2 (classificació de canvis)"] == [str(tmp_path / "run_1" / "change_classification.csv"),
                                                              str(tmp_path / "run_1" / "comparison_status.csv")]

    def test_the_duration_of_each_phase_is_saved_in_the_funnel_summary(self, monkeypatch, tmp_path):
        import json

        _patch_base_output_dir(monkeypatch, tmp_path)
        calls = []
        def fake_run_sampling(**kwargs):
            path = os.path.join(es.OUTPUT_DIR, "funnel_summary.json")
            with open(path, "w") as f:
                json.dump({"duration_sampling_s": 1.0}, f)
            return os.path.join(es.OUTPUT_DIR, "eligibility_report.csv"), path, {"eligible": 1}, {"org/ds": ["c1"]}

        monkeypatch.setattr(es, "run_sampling", fake_run_sampling)
        _patch_run_extraction(monkeypatch, calls)

        result = rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1, input_csv=None,
            skip_version_extraction=False, skip_classification=True, skip_size=False, skip_warehouse=True,
        )

        summary = json.loads((tmp_path / "run_1" / "funnel_summary.json").read_text())
        assert result["run_dir"] == str(tmp_path / "run_1")
        assert {"duration_sampling_s", "duration_versions_s", "duration_total_s"} <= set(summary)
        assert "duration_classification_s" not in summary  # la Fase 2 s'ha saltat
        durations = result["clock"].durations
        assert durations["Fase 2 (classificació de canvis)"] is None and durations["Fase 3 (magatzem)"] is None

    def test_input_csv_skips_run_sampling(self, monkeypatch, tmp_path):
        _patch_base_output_dir(monkeypatch, tmp_path)
        calls = []
        _patch_run_sampling(monkeypatch, calls, "SHOULD_NOT_BE_USED.csv", eligible_total=99)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls)

        input_csv = tmp_path / "existing_eligibility_report.csv"
        pd.DataFrame({"dataset_id": ["org/ds"], "eligible": [True]}).to_csv(input_csv, index=False)

        result = rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=str(input_csv), skip_version_extraction=False, skip_classification=False, skip_size=False,
        )

        assert [c[0] for c in calls] == ["run_extraction", "run_classification"]
        assert calls[0][4] is None  # sense Fase 0, la Fase 1 torna a buscar els commits
        assert result["eligibility_csv"] == str(input_csv)
        assert result["eligible"] == 1
        # Fase 0 saltada -- no hi ha res a llistar per a aquesta fase.
        assert result["generated_files"]["Fase 0 (mostreig i elegibilitat)"] == []

    def test_zero_eligible_skips_extraction_and_classification(self, monkeypatch, tmp_path):
        _patch_base_output_dir(monkeypatch, tmp_path)
        calls = []
        _patch_run_sampling(monkeypatch, calls, str(tmp_path / "run_1" / "eligibility_report.csv"), eligible_total=0)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls)

        result = rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=None, skip_version_extraction=False, skip_classification=False, skip_size=False,
        )

        assert calls == [("run_sampling", {"sample_size": 1, "max_scanned": None, "num_threads": 1})]
        assert result["versions_csv"] is None
        assert result["change_classification_csv"] is None

    def test_skip_version_extraction_also_skips_classification(self, monkeypatch, tmp_path):
        _patch_base_output_dir(monkeypatch, tmp_path)
        calls = []
        _patch_run_sampling(monkeypatch, calls, str(tmp_path / "run_1" / "eligibility_report.csv"), eligible_total=1)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls)

        result = rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=None, skip_version_extraction=True, skip_classification=False, skip_size=False,
        )

        # La Fase 2 compara les versions de la Fase 1: sense elles, no hi ha res a comparar.
        assert [c[0] for c in calls] == ["run_sampling"]
        assert result["versions_csv"] is None
        assert result["change_classification_csv"] is None

    def test_skip_classification_flag(self, monkeypatch, tmp_path):
        _patch_base_output_dir(monkeypatch, tmp_path)
        calls = []
        _patch_run_sampling(monkeypatch, calls, str(tmp_path / "run_1" / "eligibility_report.csv"), eligible_total=1)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls)

        result = rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=None, skip_version_extraction=False, skip_classification=True, skip_size=False,
        )

        assert [c[0] for c in calls] == ["run_sampling", "run_extraction"]
        assert result["change_classification_csv"] is None

    def test_skip_size_passed_through_to_run_extraction(self, monkeypatch, tmp_path):
        _patch_base_output_dir(monkeypatch, tmp_path)
        calls = []
        _patch_run_sampling(monkeypatch, calls, str(tmp_path / "run_1" / "eligibility_report.csv"), eligible_total=1)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls)

        rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=None, skip_version_extraction=False, skip_classification=False, skip_size=True,
        )

        compute_size = next(c[3] for c in calls if c[0] == "run_extraction")
        assert compute_size is False

    def test_max_table_size_reaches_the_classification(self, monkeypatch, tmp_path):
        _patch_base_output_dir(monkeypatch, tmp_path)
        calls = []
        _patch_run_sampling(monkeypatch, calls, str(tmp_path / "run_1" / "eligibility_report.csv"), eligible_total=1)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls)

        rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=None, skip_version_extraction=False, skip_classification=False, skip_size=False,
            max_dataset_mb=2,
        )

        config = next(c[2] for c in calls if c[0] == "run_classification")
        assert config.max_dataset_bytes == 2 * 1024**2

    def test_cli_max_table_size_defaults_to_the_engine_limit(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["run_pipeline.py", "--sample-size", "5"])
        assert rp.parse_args().max_dataset_mb == es.DEFAULT_MAX_DATASET_MB == 500

    def test_min_distribution_distance_reaches_the_classification(self, monkeypatch, tmp_path):
        _patch_base_output_dir(monkeypatch, tmp_path)
        calls = []
        _patch_run_sampling(monkeypatch, calls, str(tmp_path / "run_1" / "eligibility_report.csv"), eligible_total=1)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls)

        rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=None, skip_version_extraction=False, skip_classification=False, skip_size=False,
            min_distribution_distance=0.3,
        )

        config = next(c[2] for c in calls if c[0] == "run_classification")
        assert config.c530_min_distance == 0.3

    def test_cli_min_distribution_distance_defaults_to_the_engine_threshold(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["run_pipeline.py", "--sample-size", "5"])
        assert rp.parse_args().min_distribution_distance == es.DEFAULT_MIN_DISTRIBUTION_DISTANCE == 0.1

    def test_formats_reach_every_phase_without_reading_the_file(self, monkeypatch, tmp_path):
        _patch_base_output_dir(monkeypatch, tmp_path)
        monkeypatch.setattr(es, "load_formats", lambda *a: pytest.fail("amb --formats no es llegeix el fitxer"))
        calls, seen = [], {}
        _patch_run_sampling(monkeypatch, calls, str(tmp_path / "run_1" / "eligibility_report.csv"), eligible_total=1)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls)
        for module, name in ((es, "run_sampling"), (ve, "run_extraction")):  # els formats que veuen les Fases 0 i 1
            def spy(*args, _phase=getattr(module, name), _name=name, **kwargs):
                seen[_name] = es.tabular_formats()
                return _phase(*args, **kwargs)
            monkeypatch.setattr(module, name, spy)

        rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=None, skip_version_extraction=False, skip_classification=False, skip_size=False,
            formats=("json", "csv"),
        )

        config = next(c[2] for c in calls if c[0] == "run_classification")
        assert seen == {"run_sampling": ("json", "csv"), "run_extraction": ("json", "csv")}
        assert config.formats == ("json", "csv")

    def test_a_run_without_formats_uses_the_file(self, monkeypatch, tmp_path):
        _patch_base_output_dir(monkeypatch, tmp_path)
        monkeypatch.setattr(es, "TABULAR_FORMATS", ("json",))  # p.e. d'una execució anterior del mateix procés
        calls = []
        _patch_run_sampling(monkeypatch, calls, str(tmp_path / "run_1" / "eligibility_report.csv"), eligible_total=1)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls)

        rp.run_full_pipeline(
            sample_size=1, max_scanned=None, num_threads=1,
            input_csv=None, skip_version_extraction=False, skip_classification=False, skip_size=False,
        )

        config = next(c[2] for c in calls if c[0] == "run_classification")
        assert config.formats == es.load_formats()

    def test_cli_reads_the_formats(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["run_pipeline.py", "--sample-size", "5", "--formats", "json,csv"])
        assert rp.parse_args().formats == ("json", "csv")
        monkeypatch.setattr(sys, "argv", ["run_pipeline.py", "--sample-size", "5"])
        assert rp.parse_args().formats is None


# ---------------------------------------------------------------------------
# Fase 3: el magatzem (dbt build se simula; no s'executa mai a aquests tests)
# ---------------------------------------------------------------------------

def _patch_build_warehouse(monkeypatch, calls, complete_folder=True, fail=False):
    import subprocess

    import build_warehouse as bw

    def fake_load_run(run_dir, warehouse):
        calls.append(("load_run", run_dir, warehouse))
        if fail:
            raise subprocess.CalledProcessError(1, ["dbt", "build"])
        return warehouse

    if complete_folder:
        monkeypatch.setattr(bw, "missing_files", lambda run_dir: [])
    monkeypatch.setattr(bw, "load_run", fake_load_run)


class TestPhase3:
    def _run(self, monkeypatch, tmp_path, calls, **flags):
        _patch_base_output_dir(monkeypatch, tmp_path)
        _patch_run_sampling(monkeypatch, calls, str(tmp_path / "run_1" / "eligibility_report.csv"), eligible_total=1)
        _patch_run_extraction(monkeypatch, calls)
        _patch_run_classification(monkeypatch, calls)
        args = dict(sample_size=1, max_scanned=None, num_threads=1, input_csv=None,
                    skip_version_extraction=False, skip_classification=False, skip_size=False)
        return rp.run_full_pipeline(**{**args, **flags})

    def test_adds_the_run_folder_to_the_shared_warehouse_after_classification(self, monkeypatch, tmp_path):
        import build_warehouse as bw

        calls = []
        _patch_build_warehouse(monkeypatch, calls)

        result = self._run(monkeypatch, tmp_path, calls)

        assert [c[0] for c in calls] == ["run_sampling", "run_extraction", "run_classification", "load_run"]
        assert calls[-1][1:] == (str(tmp_path / "run_1"), bw.WAREHOUSE)
        assert result["warehouse_path"] == bw.WAREHOUSE
        assert result["generated_files"]["Fase 3 (magatzem)"] == [result["warehouse_path"]]

    def test_a_test_run_with_max_scanned_gets_its_own_warehouse(self, monkeypatch, tmp_path):
        import build_warehouse as bw

        calls = []
        _patch_build_warehouse(monkeypatch, calls)

        result = self._run(monkeypatch, tmp_path, calls, max_scanned=500)

        assert result["warehouse_path"] == bw.warehouse_path(str(tmp_path / "run_1"))
        assert result["warehouse_path"] != bw.WAREHOUSE

    def test_skip_warehouse_flag(self, monkeypatch, tmp_path):
        calls = []
        _patch_build_warehouse(monkeypatch, calls)

        result = self._run(monkeypatch, tmp_path, calls, skip_warehouse=True)

        assert "load_run" not in [c[0] for c in calls]
        assert result["warehouse_path"] is None

    def test_a_folder_without_every_phase_has_no_warehouse(self, monkeypatch, tmp_path):
        # Les fases simulades no escriuen res: a la carpeta hi falten tots els fitxers (com amb --input-csv).
        calls = []
        _patch_build_warehouse(monkeypatch, calls, complete_folder=False)

        result = self._run(monkeypatch, tmp_path, calls)

        assert "load_run" not in [c[0] for c in calls]
        assert result["warehouse_path"] is None

    def test_a_dbt_failure_keeps_the_rest_of_the_run(self, monkeypatch, tmp_path):
        calls = []
        _patch_build_warehouse(monkeypatch, calls, fail=True)

        result = self._run(monkeypatch, tmp_path, calls)

        assert calls[-1][0] == "load_run"
        assert result["warehouse_path"] is None
        assert result["change_classification_csv"] == "change_classification.csv"


CURRENT_SUMMARY = '{"session_gap_hours": 24.0, "max_commits": 500, "max_versions": 10}'


class TestBuildWarehouse:
    @pytest.fixture(autouse=True)
    def no_warehouse_to_read(self, monkeypatch):
        """Aquí dbt és fals i no escriu cap magatzem; l'avís es prova a `test_warehouse_history.py`."""
        import build_warehouse as bw

        monkeypatch.setattr(bw, "_log_repeated", lambda warehouse: None)

    @pytest.fixture
    def run_dir(self, tmp_path):
        import build_warehouse as bw

        run = tmp_path / "data" / "run_7"
        run.mkdir(parents=True)
        for name in bw.REQUIRED_FILES:
            (run / name).write_text("x\n", encoding="utf-8")
        (run / "funnel_summary.json").write_text(CURRENT_SUMMARY, encoding="utf-8")
        return run

    def test_runs_dbt_build_on_the_run_folder_and_writes_outside_it(self, monkeypatch, tmp_path, run_dir):
        import json

        import build_warehouse as bw

        warehouse = str(tmp_path / "data" / "warehouse" / "hf_changes.duckdb")
        seen = {}
        monkeypatch.setattr(bw.subprocess, "run", lambda command, cwd, env, check: seen.update(
            command=command, cwd=cwd, env=env, check=check))

        path = bw.load_run(str(run_dir), warehouse)

        assert path == warehouse
        assert not path.startswith(str(run_dir))
        assert seen["command"][1:6] == ["build", "--project-dir", bw.PROJECT_DIR, "--profiles-dir", bw.PROJECT_DIR]
        assert "--full-refresh" not in seen["command"]
        assert json.loads(seen["command"][-1]) == {"run_dir": str(run_dir)}
        assert seen["env"]["WAREHOUSE_PATH"] == warehouse
        assert (seen["cwd"], seen["check"]) == (bw.REPO_ROOT, True)
        assert os.path.isdir(tmp_path / "data" / "warehouse")

    @pytest.mark.parametrize("summary", ["{}", '{"session_gap_hours": 6.0, "max_commits": 500, "max_versions": 10}'])
    def test_refuses_a_run_made_with_another_criterion(self, monkeypatch, run_dir, summary):
        import build_warehouse as bw

        (run_dir / "funnel_summary.json").write_text(summary, encoding="utf-8")
        monkeypatch.setattr(bw.subprocess, "run", lambda *a, **kw: pytest.fail("no s'havia de cridar dbt"))

        with pytest.raises(ValueError, match="altre criteri"):
            bw.load_run(str(run_dir))
        assert bw.main(["--run-dir", str(run_dir)]) == 1

    def test_refuses_a_folder_without_every_phase(self, monkeypatch, run_dir):
        import build_warehouse as bw

        (run_dir / "versions.csv").unlink()
        monkeypatch.setattr(bw.subprocess, "run", lambda *a, **kw: pytest.fail("no s'havia de cridar dbt"))

        with pytest.raises(FileNotFoundError, match="versions.csv"):
            bw.load_run(str(run_dir))
        assert bw.main(["--run-dir", str(run_dir)]) == 1

    def test_refuses_a_folder_without_a_report(self, monkeypatch, run_dir):
        import build_warehouse as bw

        (run_dir / "eligibility_report.csv").unlink()
        monkeypatch.setattr(bw.subprocess, "run", lambda *a, **kw: pytest.fail("no s'havia de cridar dbt"))

        with pytest.raises(FileNotFoundError, match="report"):
            bw.load_run(str(run_dir))

    def test_rebuild_loads_the_history_of_every_run_and_then_the_stars(self, monkeypatch, tmp_path):
        import json

        import build_warehouse as bw

        data = tmp_path / "data"
        for run_id in (2, 10, 7, 11):
            run = data / f"run_{run_id}"
            run.mkdir(parents=True)
            if run_id == 7:  # run_7 no té report: no es carrega
                continue
            for name in bw.REQUIRED_FILES:
                (run / name).write_text("x\n", encoding="utf-8")
            # run_11 és d'un altre criteri: tampoc no es carrega
            (run / "funnel_summary.json").write_text("{}" if run_id == 11 else CURRENT_SUMMARY, encoding="utf-8")
        warehouse = tmp_path / "w.duckdb"
        commands = []

        def fake_run(command, cwd, env, check):
            commands.append(command)
            open(env["WAREHOUSE_PATH"], "w").close()

        monkeypatch.setattr(bw.subprocess, "run", fake_run)

        assert bw.rebuild(str(data), str(warehouse)) == str(warehouse)

        assert [json.loads(c[-1])["run_dir"] for c in commands] == [str(data / "run_2"), str(data / "run_10")]
        assert "+path:models/history" in commands[0]
        assert "--select" not in commands[1]
        assert warehouse.exists() and not (tmp_path / "w.duckdb.rebuild").exists()

    def test_failures_csv_is_optional(self, run_dir):
        import build_warehouse as bw

        assert bw.missing_files(str(run_dir)) == []

    def test_no_arguments_prints_help_and_exits(self, capsys):
        import build_warehouse as bw

        with pytest.raises(SystemExit) as exc:
            bw.main([])
        assert exc.value.code == 0
        assert "--run-dir" in capsys.readouterr().out
