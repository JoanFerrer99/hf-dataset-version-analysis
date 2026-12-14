"""
Tests unitaris per a `src/version_extractor.py` (US-201 + US-202).

Cobreixen:
  1. Funcions pures: ordenació cronològica, suma de mides, format d'autors.
  2. `build_sessions_from_commits`: agrupació en sessions (Criteri B) dels
     commits tabulars que va trobar la Fase 0, amb `cluster_commit_times` real.
  3. `extract_versions_for_dataset`: bifurcació tag/sessió segons
     `eligibility_reason`, tolerància a errors parcials.
  4. `fetch_tree_size_bytes`: `list_repo_tree` (generador lazy) es consumeix
     DINS de la crida reintentada -- no abans (Finding B).
  5. `run_extraction`: una fallada de dataset sencer no atura els altres.
  6. La CLI: `--formats` (decisió T-42).

Cap d'aquests tests fa crides reals a l'API de Hugging Face ni espera temps
real (s'injecten `sleep_fn`/`jitter_fn` fake quan cal exercir `with_retry`).
"""

import sys
from datetime import datetime, timedelta

import httpx
import pandas as pd
import pytest
from huggingface_hub.utils import HfHubHTTPError

import version_extractor as ve
from eligibility_scan import MIN_SUBSTANTIVE_GAP_HOURS


def make_http_error(status_code: int, message: str = "boom") -> HfHubHTTPError:
    request = httpx.Request("GET", "https://huggingface.co/api/datasets/foo/tree/main")
    response = httpx.Response(status_code, request=request)
    return HfHubHTTPError(message, response=response)


class _FakeCommit:
    def __init__(self, title, created_at=None, commit_id="abc123", authors=None):
        self.title = title
        self.created_at = created_at
        self.commit_id = commit_id
        self.authors = authors or []


def _tabular_commit(commit_id, created_at, authors=()):
    """Un commit tabular com els que retorna la Fase 0 (`list_repo_commits`)."""
    return _FakeCommit("Add rows", created_at=created_at, commit_id=commit_id, authors=list(authors))


class _FakeTag:
    def __init__(self, name, target_commit="sha-tag"):
        self.name = name
        self.target_commit = target_commit


class _FakeRefs:
    def __init__(self, tags=None, branches=None):
        self.tags = tags or []
        self.branches = branches or []


class _FakeRepoFile:
    def __init__(self, size, path="file.dat"):
        self.size = size
        self.path = path


class _FakeRepoFolder:
    pass


NO_RETRY_CONFIG = {
    "max_retries": 2,
    "base_wait_s": 0.0,
    "max_wait_s": 0.0,
    "sleep_fn": lambda seconds: None,
    "jitter_fn": lambda: 0.0,
}


# ---------------------------------------------------------------------------
# Funcions pures
# ---------------------------------------------------------------------------


class TestOrderVersionsByDate:
    def test_orders_chronologically_oldest_first(self):
        versions = [
            {"commit_date": "2024-03-01T00:00:00"},
            {"commit_date": "2024-01-01T00:00:00"},
            {"commit_date": "2024-02-01T00:00:00"},
        ]
        ordered = ve.order_versions_by_date(versions)
        assert [v["commit_date"] for v in ordered] == [
            "2024-01-01T00:00:00", "2024-02-01T00:00:00", "2024-03-01T00:00:00",
        ]
        assert [v["version_order"] for v in ordered] == [1, 2, 3]

    def test_none_dates_sort_last_but_are_kept(self):
        versions = [{"commit_date": None}, {"commit_date": "2024-01-01T00:00:00"}]
        ordered = ve.order_versions_by_date(versions)
        assert len(ordered) == 2
        assert ordered[0]["commit_date"] == "2024-01-01T00:00:00"
        assert ordered[1]["commit_date"] is None
        assert ordered[1]["version_order"] == 2

    def test_empty_list(self):
        assert ve.order_versions_by_date([]) == []

    def test_only_the_most_recent_versions_are_kept_and_numbered_again(self):
        versions = [{"commit_date": f"2024-01-{d:02d}T00:00:00"} for d in (5, 1, 4, 2, 3)]
        ordered = ve.order_versions_by_date(versions, max_versions=3)
        assert [v["commit_date"][8:10] for v in ordered] == ["03", "04", "05"]
        assert [v["version_order"] for v in ordered] == [1, 2, 3]


class TestSumTreeSize:
    def test_sums_file_sizes_and_ignores_folders(self):
        entries = [_FakeRepoFile(100), _FakeRepoFolder(), _FakeRepoFile(50)]
        assert ve.sum_tree_size(entries) == 150

    def test_empty_is_zero(self):
        assert ve.sum_tree_size([]) == 0


class TestSplitTree:
    def test_data_files_are_the_dataset_files_and_the_rest_is_metadata(self):
        from types import SimpleNamespace as F

        entries = [F(path="data/train.csv", size=1000), F(path="data/test.csv", size=400), F(path="README.md", size=50),
                   F(path="meta/info.json", size=20), F(path="images/a.png", size=300), F(path="data", size=None)]

        assert ve.split_tree(entries, ("csv", "parquet")) == {
            "approx_size_bytes": 1770, "data_size_bytes": 1400, "metadata_size_bytes": 370,
            "n_data_files": 2, "n_metadata_files": 3}

    def test_json_documents_from_sampling_are_metadata(self):
        """T-47: `dataset_metadata.json`, que la Fase 0 ha vist que és un document, compta com a metadada."""
        from types import SimpleNamespace as F

        entries = [F(path="data/train.parquet", size=100), F(path="dataset_metadata.json", size=5)]
        sizes = ve.split_tree(entries, ("parquet", "json"), frozenset({"dataset_metadata.json"}))
        assert (sizes["data_size_bytes"], sizes["metadata_size_bytes"], sizes["n_data_files"]) == (100, 5, 1)

    def test_only_the_formats_of_the_run_are_data(self):
        from types import SimpleNamespace as F

        sizes = ve.split_tree([F(path="a.csv", size=10), F(path="b.json", size=5)], ("json",))
        assert (sizes["data_size_bytes"], sizes["n_data_files"]) == (5, 1)


class TestFormatAuthors:
    def test_joins_unique_authors_preserving_order(self):
        assert ve.format_authors(["alice", "bob", "alice"]) == "alice,bob"

    def test_none_or_empty_is_empty_string(self):
        assert ve.format_authors(None) == ""
        assert ve.format_authors([]) == ""


# ---------------------------------------------------------------------------
# build_sessions_from_commits — Criteri B: sessió = versió
# ---------------------------------------------------------------------------


class TestBuildSessionsFromCommits:
    """Les sessions es fan amb els commits tabulars que va trobar la Fase 0."""

    def test_commits_within_gap_form_one_session(self):
        base = datetime(2026, 1, 1, 12, 0, 0)
        commits = [
            _tabular_commit("c1", base, ("alice",)),
            _tabular_commit("c2", base + timedelta(hours=1), ("bob",)),
        ]
        sessions = ve.build_sessions_from_commits(commits)
        assert len(sessions) == 1
        assert sessions[0]["commit_sha"] == "c2"
        assert sessions[0]["session_commit_count"] == 2
        assert sessions[0]["authors"] == ["alice", "bob"]

    def test_commits_beyond_gap_form_separate_sessions(self):
        base = datetime(2026, 1, 1, 0, 0, 0)
        commits = [
            _tabular_commit("c1", base),
            _tabular_commit("c2", base + timedelta(hours=MIN_SUBSTANTIVE_GAP_HOURS + 1)),
        ]
        sessions = ve.build_sessions_from_commits(commits)
        assert [s["commit_sha"] for s in sessions] == ["c1", "c2"]

    def test_no_commits_means_no_sessions(self):
        assert ve.build_sessions_from_commits([]) == []

    def test_commits_without_created_at_are_ignored(self):
        assert ve.build_sessions_from_commits([_tabular_commit("c1", None)]) == []

    def test_sessions_are_returned_in_chronological_order(self):
        base = datetime(2026, 1, 1)
        gap = timedelta(hours=MIN_SUBSTANTIVE_GAP_HOURS + 1)
        commits = [_tabular_commit("late", base + 2 * gap), _tabular_commit("early", base)]
        sessions = ve.build_sessions_from_commits(commits)
        assert [s["commit_sha"] for s in sessions] == ["early", "late"]


# ---------------------------------------------------------------------------
# extract_versions_for_dataset — bifurcació tag vs sessió
# ---------------------------------------------------------------------------


class TestExtractVersionsForDataset:
    def test_criteria_a_uses_tags_as_versions(self, monkeypatch):
        monkeypatch.setattr(ve, "fetch_tags", lambda *a, **kw: [_FakeTag("v1", "sha1"), _FakeTag("v2", "sha2")])
        monkeypatch.setattr(
            ve, "fetch_commit_metadata",
            lambda dataset_id, revision, token, cfg: _FakeCommit(
                "tag commit", created_at=datetime(2026, 1, 1) if revision == "v1" else datetime(2026, 2, 1),
                authors=["alice"],
            ),
        )
        rows = ve.extract_versions_for_dataset(
            "org/ds", "Criteri A: tags>=2 amb commits substantius", "tok", ve.RETRY_CONFIG, compute_size=False
        )
        assert [r.version_label for r in rows] == ["v1", "v2"]
        assert all(r.version_source == "tag" for r in rows)
        assert all(r.status == "ok_no_size" for r in rows)
        assert rows[0].version_order == 1 and rows[1].version_order == 2

    def test_an_annotated_tag_keeps_the_commit_it_points_to(self, monkeypatch):
        """T-46: en un tag anotat, `target_commit` és l'objecte tag (consilia-embeddings: v0.4 → 8142e07, commit
        32dfec1). Es guarda el commit; si no se'n té la metadada, el SHA del tag."""
        monkeypatch.setattr(ve, "fetch_tags", lambda *a, **kw: [_FakeTag("v0.3", "4d01efc"), _FakeTag("v0.4", "8142e07")])

        def metadata(dataset_id, revision, token, cfg):
            if revision == "v0.3":
                raise make_http_error(403)
            return _FakeCommit("v0.4", created_at=datetime(2026, 10, 29), commit_id="32dfec1")

        monkeypatch.setattr(ve, "fetch_commit_metadata", metadata)
        rows = ve.extract_versions_for_dataset(
            "org/ds", "Criteri A: tags>=2 amb commits substantius", "tok", ve.RETRY_CONFIG, compute_size=False
        )
        assert {r.version_label: r.commit_sha for r in rows} == {"v0.3": "4d01efc", "v0.4": "32dfec1"}

    def test_criteria_a_with_zero_tags_is_legitimately_empty(self, monkeypatch):
        monkeypatch.setattr(ve, "fetch_tags", lambda *a, **kw: [])
        rows = ve.extract_versions_for_dataset(
            "org/ds", "Criteri A: tags>=2 amb commits substantius", "tok", ve.RETRY_CONFIG, compute_size=False
        )
        assert rows == []

    def test_criteria_b_uses_the_sessions_of_the_saved_commits(self, monkeypatch):
        # Els commits venen de la Fase 0: no s'han de tornar a llistar ni clonar.
        monkeypatch.setattr(ve, "list_repo_commits", lambda **kw: (_ for _ in ()).throw(AssertionError("no")))
        commits = [_tabular_commit("c1", datetime(2026, 1, 1), ("alice",))]

        rows = ve.extract_versions_for_dataset(
            "org/ds", "Criteri B: commits amb dades tabulars en >=2 sessions", "tok", ve.RETRY_CONFIG,
            compute_size=False, tabular_commits=commits,
        )
        assert len(rows) == 1
        assert rows[0].version_source == "commit_session"
        assert rows[0].version_label == "session-1"
        assert rows[0].commit_sha == "c1"

    def test_only_the_ten_most_recent_sessions_are_versions(self, monkeypatch):
        """Decisió T-55: un dataset amb moltes sessions no domina les parelles de la Fase 2."""
        gap = timedelta(hours=MIN_SUBSTANTIVE_GAP_HOURS + 1)
        commits = [_tabular_commit(f"c{i}", datetime(2026, 1, 1) + i * gap) for i in range(ve.es.MAX_VERSIONS + 2)]

        rows = ve.extract_versions_for_dataset(
            "org/ds", "Criteri B: commits amb dades tabulars en >=2 sessions", "tok", ve.RETRY_CONFIG,
            compute_size=False, tabular_commits=commits,
        )
        assert [r.commit_sha for r in rows] == [f"c{i}" for i in range(2, ve.es.MAX_VERSIONS + 2)]
        assert [r.version_order for r in rows] == list(range(1, ve.es.MAX_VERSIONS + 1))
        assert rows[0].version_label == "session-3"

    def test_partial_tag_metadata_failure_keeps_other_versions(self, monkeypatch):
        monkeypatch.setattr(ve, "fetch_tags", lambda *a, **kw: [_FakeTag("v1", "sha1"), _FakeTag("v2", "sha2")])

        def flaky_metadata(dataset_id, revision, token, cfg):
            if revision == "v1":
                raise make_http_error(403)
            return _FakeCommit("ok", created_at=datetime(2026, 1, 1), authors=["alice"])

        monkeypatch.setattr(ve, "fetch_commit_metadata", flaky_metadata)
        rows = ve.extract_versions_for_dataset(
            "org/ds", "Criteri A: tags>=2 amb commits substantius", "tok", ve.RETRY_CONFIG, compute_size=False
        )
        assert len(rows) == 2
        by_label = {r.version_label: r for r in rows}
        assert by_label["v1"].status == "commit_error"
        assert by_label["v2"].status == "ok_no_size"

    def test_fetch_tags_failure_propagates(self, monkeypatch):
        def boom(*a, **kw):
            raise make_http_error(403)

        monkeypatch.setattr(ve, "fetch_tags", boom)
        with pytest.raises(HfHubHTTPError):
            ve.extract_versions_for_dataset(
                "org/ds", "Criteri A: tags>=2 amb commits substantius", "tok", ve.RETRY_CONFIG, compute_size=False
            )

    def test_size_error_does_not_drop_the_version(self, monkeypatch):
        monkeypatch.setattr(ve, "fetch_tags", lambda *a, **kw: [_FakeTag("v1", "sha1")])
        monkeypatch.setattr(
            ve, "fetch_commit_metadata",
            lambda *a, **kw: _FakeCommit("ok", created_at=datetime(2026, 1, 1), authors=["alice"]),
        )

        def boom_size(*a, **kw):
            raise make_http_error(500)

        monkeypatch.setattr(ve, "fetch_tree_entries", boom_size)
        rows = ve.extract_versions_for_dataset(
            "org/ds", "Criteri A: tags>=2 amb commits substantius", "tok", ve.RETRY_CONFIG, compute_size=True
        )
        assert len(rows) == 1
        assert rows[0].status == "size_error"
        assert rows[0].approx_size_bytes is None


# ---------------------------------------------------------------------------
# fetch_tree_size_bytes — Finding B: list_repo_tree és un generador lazy
# ---------------------------------------------------------------------------


class TestFetchTreeSizeBytes:
    def test_generator_result_is_fully_consumed_and_summed(self, monkeypatch):
        monkeypatch.setattr(
            ve, "list_repo_tree",
            lambda **kw: iter([_FakeRepoFile(10), _FakeRepoFolder(), _FakeRepoFile(5)]),
        )
        total = ve.fetch_tree_size_bytes("org/ds", "sha123", "tok", NO_RETRY_CONFIG)
        assert total == 15

    def test_lazy_failure_on_iteration_is_retried_not_missed(self, monkeypatch):
        # list_repo_tree és un generador: l'excepció real no surt en
        # CRIDAR-lo, sinó en ITERAR-lo. Aquest test simula exactament això
        # -- si fetch_tree_size_bytes passés la funció crua a with_retry
        # sense embolicar-la en un tancament que la consumeixi, aquest
        # 429 mai es capturaria i el test fallaria amb HfHubHTTPError sense
        # cap reintent.
        calls = {"n": 0}

        def flaky_list_repo_tree(**kwargs):
            calls["n"] += 1
            attempt = calls["n"]

            def gen():
                if attempt == 1:
                    raise make_http_error(429)
                yield _FakeRepoFile(42)

            return gen()

        monkeypatch.setattr(ve, "list_repo_tree", flaky_list_repo_tree)
        total = ve.fetch_tree_size_bytes("org/ds", "sha123", "tok", NO_RETRY_CONFIG)
        assert total == 42
        assert calls["n"] == 2


class TestRunExtraction:
    def test_one_dataset_failure_does_not_stop_the_others(self, monkeypatch, tmp_path):
        input_csv = tmp_path / "eligibility_report.csv"
        pd.DataFrame([
            {"dataset_id": "org/broken", "eligible": True, "eligibility_reason": "Criteri A: tags>=2 amb commits substantius"},
            {"dataset_id": "org/ok", "eligible": True, "eligibility_reason": "Criteri A: tags>=2 amb commits substantius"},
            {"dataset_id": "org/skip", "eligible": False, "eligibility_reason": "ineligible: ..."},
        ]).to_csv(input_csv, index=False)

        def fake_extract(dataset_id, eligibility_reason, token, cfg, compute_size=True, tabular_commits=None,
                         documents=frozenset()):
            if dataset_id == "org/broken":
                raise make_http_error(403)
            return [
                ve.VersionRow(
                    dataset_id=dataset_id, version_label="v1", version_order=1, version_source="tag",
                    commit_sha="sha1", commit_date="2026-01-01T00:00:00", authors="alice",
                    approx_size_bytes=None, session_commit_count=1, status="ok_no_size",
                )
            ]

        monkeypatch.setattr(ve, "extract_versions_for_dataset", fake_extract)
        monkeypatch.setattr(ve, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        output_csv = tmp_path / "versions.csv"
        summary = ve.run_extraction(str(input_csv), str(output_csv), "tok", ve.RETRY_CONFIG, compute_size=False)

        assert summary["n_eligible"] == 2
        assert summary["n_dataset_level_failures"] == 1
        assert summary["n_rows_written"] == 1

        out_df = pd.read_csv(output_csv)
        assert list(out_df["dataset_id"]) == ["org/ok"]

        failures_df = pd.read_csv(tmp_path / "failures.csv")
        assert failures_df.iloc[0]["source"] == "version_extraction"
        assert failures_df.iloc[0]["dataset_id"] == "org/broken"

    def test_commits_from_phase0_reach_their_dataset(self, monkeypatch, tmp_path):
        # Amb la Fase 0 a la mateixa execució, els commits arriben en memòria; sense, `None` (es tornen a buscar).
        input_csv = tmp_path / "eligibility_report.csv"
        reason = "Criteri B: commits amb dades tabulars en >=2 sessions"
        pd.DataFrame([{"dataset_id": ds, "eligible": True, "eligibility_reason": reason}
                      for ds in ("org/a", "org/b")]).to_csv(input_csv, index=False)
        received = {}

        def fake_extract(dataset_id, eligibility_reason, token, cfg, compute_size=True, tabular_commits=None,
                         documents=frozenset()):
            received[dataset_id] = tabular_commits
            return []

        monkeypatch.setattr(ve, "extract_versions_for_dataset", fake_extract)
        commits = [_tabular_commit("c1", datetime(2026, 1, 1))]

        ve.run_extraction(str(input_csv), str(tmp_path / "versions.csv"), "tok", ve.RETRY_CONFIG,
                          compute_size=False, tabular_commits={"org/a": commits})

        assert received == {"org/a": commits, "org/b": None}


class TestCli:
    def test_reads_the_formats(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["version_extractor.py", "--input", "e.csv", "--formats", "json,csv"])
        assert ve.parse_args().formats == ("json", "csv")

    def test_without_the_option_uses_the_file(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["version_extractor.py", "--input", "e.csv"])
        assert ve.parse_args().formats is None
