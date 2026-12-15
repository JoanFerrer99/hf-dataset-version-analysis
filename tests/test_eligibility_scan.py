"""
Tests unitaris per a `src/eligibility_scan.py`.

Cobreixen:
  1. `reservoir_sample_dataset_ids` només conserva identificadors (strings),
     mai els objectes originals -- aquest era el bug de memòria reportat.
  2. `compute_funnel_stats`: denominadors correctes de l'embut
     d'elegibilitat (separant accés restringit i errors dels no elegibles).
"""

import argparse
import os
import random
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

import eligibility_scan as es

REAL_BARE_CLONE = es.bare_clone


class _FakeSibling:
    def __init__(self, rfilename):
        self.rfilename = rfilename


class _FakeCardData:
    def __init__(self, license):
        self.license = license


class _FakeRepoInfo:
    """Resposta simulada de `dataset_info`: la llista de fitxers (`siblings`) i les metadades."""

    def __init__(self, files, created_at=None, license=None, downloads=None):
        self.siblings = [_FakeSibling(f) for f in files]
        self.created_at = created_at
        self.card_data = _FakeCardData(license) if license else None
        self.downloads = downloads


def _current_files(monkeypatch, files, **metadata):
    """Simula els fitxers i les metadades de la versió actual que retorna l'API (`read_current_version`)."""
    calls = []
    monkeypatch.setattr(es, "dataset_info",
                        lambda **kw: calls.append(kw["repo_id"]) or _FakeRepoInfo(files, **metadata))
    return calls


@pytest.fixture(autouse=True)
def _repo_with_a_table(monkeypatch):
    # Per defecte, la versió actual té una taula: cap test fa crides reals a l'API.
    _current_files(monkeypatch, ["README.md", "data/train.csv"])


@pytest.fixture(autouse=True)
def _no_json_probe(monkeypatch):
    # Cap test llegeix el principi d'un JSON del Hub: si no el substitueix, no es pot llegir i compta com a taula.
    monkeypatch.setattr(es, "read_prefix", lambda ds, path, revision=None: (_ for _ in ()).throw(OSError("sense xarxa")))


def _json_prefixes(monkeypatch, prefixes: dict[str, bytes]):
    """Simula el principi de cada JSON (`read_prefix`) i en retorna les crides."""
    calls = []
    monkeypatch.setattr(es, "read_prefix", lambda ds, path, revision=None: calls.append(path) or prefixes[path])
    return calls


@pytest.fixture(autouse=True)
def _no_commit_listing(monkeypatch):
    # Sense el filtre de les branques (T-52), gairebé tots els datasets arriben al pas 3: cap test no
    # llista commits ni clona de debò. Els que en necessiten els substitueixen.
    monkeypatch.setattr(es, "list_repo_commits", lambda **kw: iter([]))
    monkeypatch.setattr(es, "bare_clone", _no_git_clone)


@pytest.fixture(autouse=True)
def _failures_in_tmp(monkeypatch, tmp_path):
    # Les fallades d'un test van a la seva carpeta temporal, mai a data/failures.csv.
    monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))


@contextmanager
def _no_git_clone(dataset_id, depth=None):
    # Sense clon (yield None): cap commit no compta, perquè no se sap quins
    # fitxers toca. Evita una crida de xarxa real a cada test.
    yield None


def _files_by_title(monkeypatch):
    """
    Clon fals on cada commit toca fitxers segons el títol: "README"/"typo" →
    `README.md` (no compta); qualsevol altre → `data/train.csv` (dades tabulars).
    `_FakeCommit` usa el títol com a `commit_id`, que és el que rep `get_changed_files`.
    """
    def changed(clone_dir, sha):
        return ["README.md"] if any(w in sha.lower() for w in ("readme", "typo")) else ["data/train.csv"]

    monkeypatch.setattr(es, "bare_clone", _fake_git_clone)
    monkeypatch.setattr(es, "get_changed_files", changed)


@contextmanager
def _fake_git_clone(dataset_id, depth=None):
    # Com _no_git_clone, però amb un directori (fals): així `is_tabular_commit`
    # consulta `get_changed_files`, que cada test substitueix.
    yield "/fake/clone"


class _FakeDatasetInfo:
    """
    Simula un huggingface_hub.hf_api.DatasetInfo "pesant": porta un atribut
    `.id` (l'únic que hauria de sobreviure al reservori) més un blob gran
    que no hauria de quedar-se enlloc un cop consumit l'iterador.
    """

    def __init__(self, dataset_id: str):
        self.id = dataset_id
        self.cardData = {"heavy": "x" * 10_000}
        self.siblings = list(range(1000))


# ---------------------------------------------------------------------------
# reservoir_sample_dataset_ids — el fix de memòria
# ---------------------------------------------------------------------------

class TestReservoirSampleDatasetIds:
    def test_reservoir_contains_only_string_ids_never_the_objects(self):
        items = [_FakeDatasetInfo(f"org/ds-{i}") for i in range(50)]
        reservoir, n_seen = es.reservoir_sample_dataset_ids(
            iter(items), sample_size=10, rng=random.Random(42), show_progress=False
        )

        assert n_seen == 50
        assert len(reservoir) == 10
        for entry in reservoir:
            assert isinstance(entry, str)
            assert not isinstance(entry, _FakeDatasetInfo)

    def test_population_smaller_than_sample_size_returns_everything(self):
        items = [_FakeDatasetInfo(f"org/ds-{i}") for i in range(3)]
        reservoir, n_seen = es.reservoir_sample_dataset_ids(
            iter(items), sample_size=10, rng=random.Random(1), show_progress=False
        )

        assert n_seen == 3
        assert sorted(reservoir) == ["org/ds-0", "org/ds-1", "org/ds-2"]

    def test_population_equal_to_sample_size(self):
        items = [_FakeDatasetInfo(f"org/ds-{i}") for i in range(10)]
        reservoir, n_seen = es.reservoir_sample_dataset_ids(
            iter(items), sample_size=10, rng=random.Random(7), show_progress=False
        )

        assert n_seen == 10
        assert len(reservoir) == 10
        assert sorted(reservoir) == sorted(f"org/ds-{i}" for i in range(10))

    def test_max_scanned_stops_iteration_early(self):
        items = [_FakeDatasetInfo(f"org/ds-{i}") for i in range(1000)]
        reservoir, n_seen = es.reservoir_sample_dataset_ids(
            iter(items), sample_size=5, max_scanned=20, rng=random.Random(3), show_progress=False
        )

        assert n_seen == 20
        assert len(reservoir) == 5

    def test_deterministic_with_seeded_rng(self):
        def make_items():
            return [_FakeDatasetInfo(f"org/ds-{i}") for i in range(200)]

        reservoir_a, _ = es.reservoir_sample_dataset_ids(
            iter(make_items()), sample_size=10, rng=random.Random(123), show_progress=False
        )
        reservoir_b, _ = es.reservoir_sample_dataset_ids(
            iter(make_items()), sample_size=10, rng=random.Random(123), show_progress=False
        )

        assert reservoir_a == reservoir_b

    def test_accepts_plain_strings_without_id_attribute(self):
        # iter_all_dataset_ids() ja produeix strings directament (no
        # DatasetInfo objects), així que el reservori ha de funcionar igual.
        reservoir, n_seen = es.reservoir_sample_dataset_ids(
            iter(["a", "b", "c"]), sample_size=2, rng=random.Random(5), show_progress=False
        )

        assert n_seen == 3
        assert len(reservoir) == 2
        assert all(isinstance(x, str) for x in reservoir)


# ---------------------------------------------------------------------------
# has_time_dispersed_substantive_commits — PROPOSTA revisió Criteri B (US-108)
# ---------------------------------------------------------------------------

class TestHasTimeDispersedSubstantiveCommits:
    def test_less_than_two_valid_times_is_false(self):
        assert es.has_time_dispersed_substantive_commits([]) is False
        assert es.has_time_dispersed_substantive_commits([datetime(2026, 1, 1)]) is False

    def test_none_values_are_ignored_when_counting(self):
        assert es.has_time_dispersed_substantive_commits([None, datetime(2026, 1, 1), None]) is False

    def test_commits_within_the_minimum_gap_are_not_dispersed(self):
        base = datetime(2026, 1, 1, 12, 0, 0)
        times = [base, base - timedelta(minutes=59)]
        assert es.has_time_dispersed_substantive_commits(times, min_gap_hours=1.0) is False

    def test_commits_beyond_the_minimum_gap_are_dispersed(self):
        base = datetime(2026, 1, 1, 12, 0, 0)
        times = [base, base - timedelta(hours=1, seconds=1)]
        assert es.has_time_dispersed_substantive_commits(times, min_gap_hours=1.0) is True

    def test_commits_exactly_at_the_gap_are_still_one_session(self):
        # cluster_commit_times exigeix MES DE gap_hours per obrir una
        # sessio nova ("mes de", no "com a minim") -- exactament al
        # llindar es queda a la MATEIXA sessio. Abans aquesta funcio
        # comprovava `span >= gap_hours` (inclusiu), inconsistent amb
        # cluster_commit_times -- ara delega a la mateixa funcio i
        # hereta el mateix criteri estricte arreu del pipeline.
        base = datetime(2026, 1, 1, 12, 0, 0)
        times = [base, base - timedelta(hours=1)]
        assert es.has_time_dispersed_substantive_commits(times, min_gap_hours=1.0) is False

    def test_dense_commits_spanning_a_wide_interval_are_still_one_session(self):
        # Regressio real: abans, una UNICA sessio densa (cap buit intern
        # per sobre del llindar) amb un interval TOTAL ampli (per sobre
        # del llindar) es comptava incorrectament com "dispersa" --
        # nomes mirava l'interval entre extrems, no si real ment hi havia
        # >=2 sessions. 20 commits cada 5h (gaps sempre <6h) sumen 95h
        # d'interval total, per sobre del llindar de 6h, PERO segueix
        # sent UNA sola sessio real (cap buit intern supera les 6h).
        base = datetime(2026, 1, 1, 12, 0, 0)
        times = [base - timedelta(hours=5 * i) for i in range(20)]
        assert es.has_time_dispersed_substantive_commits(times, min_gap_hours=6.0) is False

    def test_two_real_sessions_are_dispersed(self):
        base = datetime(2026, 1, 1, 12, 0, 0)
        session_a = [base - timedelta(minutes=m) for m in range(0, 30, 10)]
        session_b = [base - timedelta(hours=10, minutes=m) for m in range(0, 30, 10)]
        assert es.has_time_dispersed_substantive_commits(session_a + session_b, min_gap_hours=6.0) is True


# ---------------------------------------------------------------------------
# is_substantive_path / get_changed_files / is_tabular_commit /
# bare_clone — US-302: detecció real de fitxers modificats per commit
# ---------------------------------------------------------------------------

class TestIsSubstantivePath:
    def test_metadata_files_are_not_substantive(self):
        assert es.is_substantive_path("README.md") is False
        assert es.is_substantive_path(".gitattributes") is False
        assert es.is_substantive_path("dataset_infos.json") is False
        assert es.is_substantive_path("changelog.json") is False

    def test_nested_metadata_files_are_not_substantive(self):
        assert es.is_substantive_path("some/dir/README.md") is False

    def test_github_folder_is_not_substantive(self):
        assert es.is_substantive_path(".github") is False
        assert es.is_substantive_path(".github/workflows/ci.yml") is False

    def test_data_files_are_substantive(self):
        assert es.is_substantive_path("data/chunk-000/file-000.parquet") is True
        assert es.is_substantive_path("videos/observation.images.top/chunk-000/file-000.mp4") is True

    def test_unknown_extensions_default_to_substantive(self):
        # Extensió genuïnament no prevista (ni allowlist ni denylist):
        # fail-open, però registrat (log.debug) per revisió futura.
        assert es.is_substantive_path("some/dir/notes.xyz") is True

    def test_meta_prefix_files_are_not_substantive_regardless_of_extension(self):
        # Trobat empíricament (calibratge agost 2026): tot el que penja de
        # meta/ és metadada a LeRobot, encara que l'extensió normalment
        # indiqui dades reals (.parquet, .jsonl).
        assert es.is_substantive_path("meta/info.json") is False
        assert es.is_substantive_path("meta/stats.json") is False
        assert es.is_substantive_path("meta/episodes.jsonl") is False
        assert es.is_substantive_path("meta/episodes_stats.jsonl") is False
        assert es.is_substantive_path("meta/tasks.parquet") is False
        assert es.is_substantive_path("meta/episodes/chunk-000/file-000.parquet") is False
        assert es.is_substantive_path("meta_data/info.json") is False

    def test_metadata_folders_and_names_follow_the_engine(self):
        """T-58: la mateixa regla que `datafiles.is_metadata_path`, a qualsevol nivell."""
        assert es.is_substantive_path("envs/_metadata/a/sources.json") is False
        assert es.is_substantive_path("provenance/build.parquet") is False
        assert es.is_substantive_path("manifest.jsonl") is False
        assert es.is_tabular_data_path("registry.json") is False
        assert es.is_tabular_data_path("data/train.csv") is True

    def test_parquet_outside_meta_is_still_substantive(self):
        # Contrast directe amb el cas anterior: el mateix format
        # (.parquet) SÍ és substantiu fora del prefix meta/.
        assert es.is_substantive_path("data/chunk-000/episode_000015.parquet") is True

    def test_generalized_documentation_and_config_extensions_are_not_substantive(self):
        # Generalitza més enllà de README.md/setup.cfg (noms exactes):
        # qualsevol fitxer amb aquestes extensions és documentació/config,
        # no dades, independentment del nom.
        assert es.is_substantive_path("CARD.md") is False
        assert es.is_substantive_path("docs/CONTRIBUTING.md") is False
        assert es.is_substantive_path("pyproject.toml") is False
        assert es.is_substantive_path(".pre-commit-config.yaml") is False
        assert es.is_substantive_path("poetry.lock") is False


class TestGetChangedFiles:
    def test_parses_added_modified_deleted_lines(self, monkeypatch):
        fake_output = "A\tdata/new_file.parquet\nM\tmeta/info.json\nD\tdata/old_file.parquet\n"
        monkeypatch.setattr(
            es.subprocess, "run",
            lambda *a, **kw: _FakeCompletedProcess(returncode=0, stdout=fake_output),
        )
        result = es.get_changed_files("/fake/clone", "abc123")
        assert result == ["data/new_file.parquet", "meta/info.json", "data/old_file.parquet"]

    def test_parses_rename_lines_keeping_new_path(self, monkeypatch):
        fake_output = "R100\told_name.csv\tnew_name.csv\n"
        monkeypatch.setattr(
            es.subprocess, "run",
            lambda *a, **kw: _FakeCompletedProcess(returncode=0, stdout=fake_output),
        )
        result = es.get_changed_files("/fake/clone", "abc123")
        assert result == ["new_name.csv"]

    def test_returns_none_on_nonzero_returncode(self, monkeypatch):
        monkeypatch.setattr(
            es.subprocess, "run",
            lambda *a, **kw: _FakeCompletedProcess(returncode=128, stdout=""),
        )
        assert es.get_changed_files("/fake/clone", "abc123") is None

    def test_returns_none_on_timeout(self, monkeypatch):
        def boom(*a, **kw):
            raise es.subprocess.TimeoutExpired(cmd="git show", timeout=10)

        monkeypatch.setattr(es.subprocess, "run", boom)
        assert es.get_changed_files("/fake/clone", "abc123") is None

    def test_empty_output_returns_empty_list(self, monkeypatch):
        monkeypatch.setattr(
            es.subprocess, "run",
            lambda *a, **kw: _FakeCompletedProcess(returncode=0, stdout=""),
        )
        assert es.get_changed_files("/fake/clone", "abc123") == []


class TestIsTabularCommit:
    """Un commit compta si toca algun fitxer de dades tabular; sense clon, no compta."""

    def test_without_clone_the_commit_does_not_count(self):
        assert es.is_tabular_commit(_FakeCommit("Add new records"), None) is False

    def test_uses_real_files_when_clone_available(self, monkeypatch):
        commit = _FakeCommit("Merge pull request #3")
        monkeypatch.setattr(es, "get_changed_files", lambda clone_dir, sha: ["data/file.parquet", "README.md"])
        assert es.is_tabular_commit(commit, "/fake/clone") is True

    def test_metadata_only_files_do_not_count(self, monkeypatch):
        commit = _FakeCommit("Update stuff")
        monkeypatch.setattr(es, "get_changed_files", lambda clone_dir, sha: ["README.md", ".gitattributes"])
        assert es.is_tabular_commit(commit, "/fake/clone") is False

    def test_non_tabular_data_files_do_not_count(self, monkeypatch):
        # Àudio, vídeo, imatges, tensors o arxius són dades, però el motor no
        # les compara: no fan elegible el dataset ni arriben mai a la Fase 2.
        binary_paths = [
            "audio/sample.wav", "audio/sample.mp3", "audio/sample.flac",
            "video/clip.mp4", "video/clip.avi", "video/clip.mov",
            "images/frame.png", "images/frame.jpg", "images/frame.webp",
            "tensors/weights.safetensors", "tensors/array.npy", "tensors/array.npz",
            "archive/data.tar.gz", "archive/data.zip",
        ]
        monkeypatch.setattr(es, "get_changed_files", lambda clone_dir, sha: binary_paths)
        assert es.is_tabular_commit(_FakeCommit("Add episodes"), "/fake/clone") is False

    def test_lerobot_meta_tables_do_not_count(self, monkeypatch):
        commit = _FakeCommit("Update meta")
        monkeypatch.setattr(es, "get_changed_files", lambda clone_dir, sha: ["meta/episodes.jsonl"])
        assert es.is_tabular_commit(commit, "/fake/clone") is False

    def test_when_git_show_fails_the_commit_does_not_count(self, monkeypatch):
        monkeypatch.setattr(es, "get_changed_files", lambda clone_dir, sha: None)
        assert es.is_tabular_commit(_FakeCommit("Add new records"), "/fake/clone") is False


class TestFindTabularCommits:
    def test_returns_the_tabular_commits_in_order(self, monkeypatch):
        _files_by_title(monkeypatch)
        commits = [_FakeCommit("Add rows"), _FakeCommit("Update README"), _FakeCommit("Fix labels")]
        assert es.find_tabular_commits(commits, "/fake/clone") == [commits[0], commits[2]]


class TestEligibilityCriterion:
    def test_criterion_a_needs_two_tags_and_two_tabular_commits(self):
        assert es.eligibility_criterion(2, [_FakeCommit("a"), _FakeCommit("b")]) == "A"
        assert es.eligibility_criterion(2, [_FakeCommit("a")]) is None

    def test_criterion_b_needs_two_sessions(self):
        base = datetime(2026, 1, 1, 12, 0, 0)
        gap = timedelta(hours=es.MIN_SUBSTANTIVE_GAP_HOURS + 1)
        two_sessions = [_FakeCommit("a", created_at=base), _FakeCommit("b", created_at=base - gap)]
        one_session = [_FakeCommit("a", created_at=base), _FakeCommit("b", created_at=base - timedelta(minutes=5))]
        assert es.eligibility_criterion(0, two_sessions) == "B"
        assert es.eligibility_criterion(0, one_session) is None
        assert es.eligibility_criterion(0, two_sessions, tags_only=True) is None

    def test_one_tag_and_two_sessions_is_criterion_b(self):
        # Un sol tag no fa el Criteri A, però les sessions sí que fan el B (T-52).
        base = datetime(2026, 1, 1, 12, 0, 0)
        gap = timedelta(hours=es.MIN_SUBSTANTIVE_GAP_HOURS + 1)
        two_sessions = [_FakeCommit("a", created_at=base), _FakeCommit("b", created_at=base - gap)]
        assert es.eligibility_criterion(1, two_sessions) == "B"

    def test_the_gap_between_sessions_is_read_on_every_call(self, monkeypatch):
        base = datetime(2026, 1, 1, 12, 0, 0)
        commits = [_FakeCommit("a", created_at=base), _FakeCommit("b", created_at=base - timedelta(hours=12))]
        monkeypatch.setattr(es, "MIN_SUBSTANTIVE_GAP_HOURS", 6.0)
        assert es.eligibility_criterion(0, commits) == "B"
        monkeypatch.setattr(es, "MIN_SUBSTANTIVE_GAP_HOURS", 24.0)
        assert es.eligibility_criterion(0, commits) is None

    def test_sessions_are_24_hours_apart_by_default(self):
        # El llindar del director i de MLEvol (T-53): 12 h és la mateixa sessió; 25 h, una altra.
        base = datetime(2026, 1, 1, 12, 0, 0)
        assert es.MIN_SUBSTANTIVE_GAP_HOURS == 24.0
        same_day = [_FakeCommit("a", created_at=base), _FakeCommit("b", created_at=base - timedelta(hours=12))]
        next_day = [_FakeCommit("a", created_at=base), _FakeCommit("b", created_at=base - timedelta(hours=25))]
        assert es.eligibility_criterion(0, same_day) is None
        assert es.eligibility_criterion(0, next_day) == "B"


class TestFormatsFile:
    """`config/formats.toml`: quins formats són tabulars, i en quin ordre (decisió T-36)."""

    @staticmethod
    def _write(tmp_path, text):
        path = tmp_path / "formats.toml"
        path.write_text(text + "\n", encoding="utf-8")
        return str(path)

    def test_the_file_of_the_repository_is_valid(self, monkeypatch):
        monkeypatch.setattr(es, "TABULAR_FORMATS", None)
        formats = es.load_formats()
        assert set(formats) <= set(es.datafiles.READABLE_FORMATS)
        assert es.tabular_formats() == formats

    def test_reads_the_order(self, tmp_path):
        assert es.load_formats(self._write(tmp_path, 'order = ["Parquet", ".csv"]')) == ("parquet", "csv")

    @pytest.mark.parametrize("text", ['order = []', 'order = "csv"', 'formats = ["csv"]', 'order = ["csv", "xlsx"]',
                                      'order = ["csv", "CSV"]'])
    def test_rejects_a_wrong_list(self, tmp_path, text):
        with pytest.raises(ValueError):
            es.load_formats(self._write(tmp_path, text))

    def test_phase_0_counts_only_the_listed_formats(self, monkeypatch):
        monkeypatch.setattr(es, "TABULAR_FORMATS", ("csv",))
        assert es.is_tabular_data_path("data/train.csv")
        assert not es.is_tabular_data_path("data/train.parquet")
        assert es.tabular_file_share(["data/a.csv", "data/b.parquet"]) == (2, 0.5)

    def test_phase_2_gets_the_formats(self, monkeypatch):
        monkeypatch.setattr(es, "TABULAR_FORMATS", ("parquet", "csv"))
        assert es.engine_config().formats == ("parquet", "csv")


class TestFormatsOption:
    """`--formats`: els formats d'una execució, en lloc dels de `config/formats.toml` (decisió T-42)."""

    @staticmethod
    def _without_file(monkeypatch):
        monkeypatch.setattr(es, "TABULAR_FORMATS", None)
        monkeypatch.setattr(es, "load_formats", lambda *a: pytest.fail("amb --formats no es llegeix el fitxer"))

    def test_reads_the_list(self):
        assert es.format_list("Parquet, .csv") == ("parquet", "csv")

    @pytest.mark.parametrize("text", ["", "csv,,json", "csv,xlsx", "csv,CSV"])
    def test_rejects_a_wrong_list(self, text):
        with pytest.raises(argparse.ArgumentTypeError):
            es.format_list(text)

    def test_replaces_the_file_in_every_phase_without_reading_it(self, monkeypatch):
        self._without_file(monkeypatch)

        assert es.use_formats(("json", "csv")) == ("json", "csv")

        assert es.is_tabular_data_path("data/train.json")
        assert not es.is_tabular_data_path("data/train.parquet")
        assert es.tabular_file_share(["data/a.json", "data/b.parquet"]) == (2, 0.5)
        assert es.engine_config().formats == ("json", "csv")

    def test_without_the_option_the_formats_are_those_of_the_file(self, monkeypatch):
        monkeypatch.setattr(es, "TABULAR_FORMATS", ("json",))  # p.e. d'una execució anterior del mateix procés
        assert es.use_formats(None) == es.load_formats()
        assert es.engine_config().formats == es.load_formats()

    def test_until_they_are_fixed_the_formats_are_those_of_the_file(self, monkeypatch):
        monkeypatch.setattr(es, "TABULAR_FORMATS", None)
        assert es.tabular_formats() == es.load_formats()

    def test_cli_reads_the_formats(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["eligibility_scan.py", "--classify-versions", "v.csv", "--formats", "json,csv"])
        assert es.parse_args().formats == ("json", "csv")

    def test_cli_without_the_option_uses_the_file(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["eligibility_scan.py", "--sample-size", "5"])
        assert es.parse_args().formats is None

    def test_cli_rejects_an_unknown_format(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["eligibility_scan.py", "--sample-size", "5", "--formats", "csv,xlsx"])
        with pytest.raises(SystemExit):
            es.parse_args()


class TestTabularFileShare:
    def test_share_of_data_files_that_are_tabular(self):
        paths = ["README.md", "data/train.parquet", "videos/a.mp4", "videos/b.mp4", "meta/info.json"]
        assert es.tabular_file_share(paths) == (3, round(1 / 3, 4))

    def test_no_data_files(self):
        assert es.tabular_file_share(["README.md", ".gitattributes"]) == (0, None)


class TestBareClone:
    @pytest.fixture(autouse=True)
    def _real_bare_clone(self, monkeypatch, _no_commit_listing):
        # Aquí es prova el clon de debò (amb `subprocess.run` substituït), sense esperar entre intents.
        monkeypatch.setattr(es, "bare_clone", REAL_BARE_CLONE)
        monkeypatch.setattr(es, "CLONE_RETRY_WAITS_S", (0, 0))

    def test_clones_without_content_and_the_whole_history(self, monkeypatch):
        captured = []
        monkeypatch.setattr(es.subprocess, "run", lambda args, **kw: captured.append(args) or _FakeCompletedProcess())

        with es.bare_clone("org/ds", depth=7):
            pass

        assert "--bare" in captured[0] and "--filter=blob:none" in captured[0]
        assert "--depth=7" in captured[0]

    def test_yields_directory_on_success_and_cleans_up_after(self, monkeypatch):
        monkeypatch.setattr(es.subprocess, "run", lambda *a, **kw: _FakeCompletedProcess(returncode=0))

        with es.bare_clone("org/ds", depth=2) as clone_dir:
            assert os.path.isdir(clone_dir)
            captured_dir = clone_dir

        assert not os.path.exists(captured_dir)

    def test_a_failed_clone_is_tried_again(self, monkeypatch):
        codes = iter([128, 0])
        monkeypatch.setattr(es.subprocess, "run", lambda *a, **kw: _FakeCompletedProcess(returncode=next(codes)))

        with es.bare_clone("org/ds", depth=2) as clone_dir:
            assert os.path.isdir(clone_dir)

    def test_three_failures_raise_and_still_clean_up(self, monkeypatch):
        calls = []

        def boom(args, **kw):
            calls.append(args[-1])
            raise es.subprocess.TimeoutExpired(cmd="git clone", timeout=30)

        monkeypatch.setattr(es.subprocess, "run", boom)

        with pytest.raises(es.CloneFailed):
            with es.bare_clone("org/ds", depth=2):
                pass

        assert len(calls) == 3
        assert not os.path.exists(calls[0])

    def test_raises_when_git_binary_is_missing(self, monkeypatch):
        # Sense 'git' al PATH cap dataset es pot clonar: no es torna a provar.
        calls = []

        def boom(*a, **kw):
            calls.append(a)
            raise FileNotFoundError("git no trobat")

        monkeypatch.setattr(es.subprocess, "run", boom)

        with pytest.raises(es.CloneFailed):
            with es.bare_clone("org/ds", depth=2):
                pass
        assert len(calls) == 1

    def test_a_failed_clone_leaves_the_dataset_as_an_error(self, monkeypatch, tmp_path):
        """Sense clon no se sap quins commits són tabulars: el dataset no es pot donar per no elegible."""
        now = datetime(2026, 1, 1, 12, 0, 0)
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs())
        monkeypatch.setattr(es, "list_repo_commits", lambda **kw: iter([
            _FakeCommit("a", created_at=now), _FakeCommit("b", created_at=now - timedelta(days=2))]))
        monkeypatch.setattr(es.subprocess, "run", lambda *a, **kw: _FakeCompletedProcess(returncode=128))

        result = es.classify_dataset("org/ds")

        assert (result["status"], result["eligible"], result["num_commits"]) == ("error", False, 2)
        assert "clonar" in result["error"]


class TestCommitLimits:
    """El pas 3 de `classify_dataset`: es llisten tots els commits i, sense clonar, es descarten els datasets
    amb massa commits i els que no poden tenir 2 versions (decisions T-54 i T-56)."""

    @staticmethod
    def _commits(n, hours_apart):
        now = datetime(2026, 1, 1, 12, 0, 0)
        return [_FakeCommit(f"c{i}", created_at=now - timedelta(hours=i * hours_apart)) for i in range(n)]

    def _classify(self, monkeypatch, commits, tags=()):
        clones = []

        @contextmanager
        def clone(dataset_id, depth):
            clones.append(depth)
            yield None

        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=list(tags)))
        monkeypatch.setattr(es, "list_repo_commits", lambda **kw: iter(commits))
        monkeypatch.setattr(es, "bare_clone", clone)
        return es.classify_dataset("org/ds"), clones

    def test_more_than_max_commits_is_not_eligible_and_is_not_cloned(self, monkeypatch):
        result, clones = self._classify(monkeypatch, self._commits(es.MAX_COMMITS + 1, 48), tags=["v1", "v2"])

        assert result["eligibility_reason"] == es.ELIGIBILITY_REASONS["too_many_commits"]
        assert (result["num_commits"], clones) == (es.MAX_COMMITS + 1, [])

    def test_the_whole_history_is_cloned(self, monkeypatch):
        result, clones = self._classify(monkeypatch, self._commits(es.MAX_COMMITS, 48))

        assert clones == [es.MAX_COMMITS + 1]
        assert result["num_commits"] == es.MAX_COMMITS

    def test_commits_within_a_day_without_tags_are_one_session(self, monkeypatch):
        result, clones = self._classify(monkeypatch, self._commits(5, 5))

        assert result["eligibility_reason"] == es.ELIGIBILITY_REASONS["one_session"]
        assert clones == []

    def test_a_single_commit_is_one_session_even_with_tags(self, monkeypatch):
        result, clones = self._classify(monkeypatch, self._commits(1, 0), tags=["v1", "v2"])

        assert result["eligibility_reason"] == es.ELIGIBILITY_REASONS["one_session"]
        assert clones == []

    def test_with_two_tags_commits_within_a_day_are_cloned(self, monkeypatch):
        _, clones = self._classify(monkeypatch, self._commits(3, 1), tags=["v1", "v2"])

        assert clones == [4]

    @pytest.mark.parametrize("times, n_tags, expected", [
        ([], 0, False),
        ([datetime(2026, 1, 1)], 2, False),
        ([datetime(2026, 1, 1), datetime(2026, 1, 1, 23)], 0, False),
        ([datetime(2026, 1, 1), datetime(2026, 1, 2, 1)], 0, True),
        ([datetime(2026, 1, 1), datetime(2026, 1, 1, 1)], 2, True),
        ([None, None], 2, True),
        ([None, datetime(2026, 1, 3)], 0, False),
    ])
    def test_may_have_versions(self, times, n_tags, expected):
        assert es.may_have_versions(times, n_tags) is expected


# ---------------------------------------------------------------------------
# compute_funnel_stats — correcció dels bugs de denominador
# ---------------------------------------------------------------------------

class TestComputeFunnelStats:
    def test_eligible_proportion_excludes_errors_and_access_restricted(self):
        # Reproduint el cas real observat: 1000 mostrats, 591 errors,
        # 22 dels quals eren en realitat 403 (access_restricted).
        counts = es.FunnelCounts(
            total_scanned=1000,
            eligible=6,
            ineligible=1000 - 6 - 22 - 569,
            access_restricted=22,
            errors=569,
        )
        stats = es.compute_funnel_stats(counts)

        # El denominador vàlid exclou errors i access_restricted.
        assert stats["eligible_proportion"] == round(6 / (6 + counts.ineligible), 4)
        # Molt més alt que 6/1000 = 0.006 (l'estimació esbiaixada d'abans).
        assert stats["eligible_proportion"] > 6 / 1000

    def test_ineligible_is_not_always_zero(self):
        counts = es.FunnelCounts(
            total_scanned=100, eligible=3, ineligible=90, access_restricted=2, errors=5
        )
        stats = es.compute_funnel_stats(counts)
        assert stats["ineligible"] == 90

    def test_eligible_proportion_of_attempts_includes_everything(self):
        counts = es.FunnelCounts(
            total_scanned=100, eligible=10, ineligible=70, access_restricted=10, errors=10
        )
        stats = es.compute_funnel_stats(counts)
        assert stats["eligible_proportion_of_attempts"] == round(10 / 100, 4)

    def test_estimate_and_sample_planning_use_all_attempts(self):
        # Xifres de run_6: 11 elegibles en 2.000 intents (87 inaccessibles, 8 errors).
        counts = es.FunnelCounts(
            total_scanned=1_068_504, eligible=11, ineligible=1894, access_restricted=87, errors=8
        )
        stats = es.compute_funnel_stats(counts)
        assert stats["estimated_eligible_in_scanned_population"] == round(11 / 2000 * 1_068_504)
        assert stats["attempts_per_eligible"] == round(2000 / 11, 1)

    def test_handles_zero_classified_without_dividing_by_zero(self):
        counts = es.FunnelCounts(
            total_scanned=50, eligible=0, ineligible=0, access_restricted=10, errors=40
        )
        stats = es.compute_funnel_stats(counts)
        assert stats["eligible_proportion"] == 0.0
        assert stats["eligible_proportion_of_attempts"] == 0.0
        assert stats["estimated_eligible_in_scanned_population"] == 0
        assert stats["attempts_per_eligible"] is None


# ---------------------------------------------------------------------------
# classify_dataset — el "status" ha d'estar sempre present
# ---------------------------------------------------------------------------
#
# write_results() fa df["status"] == "error"/"access_restricted" sobre TOTES
# les files. Si una fila d'èxit no tingués la clau "status", pd.DataFrame
# podria acabar sense aquesta columna quan cap fila del lot ha fallat mai,
# provocant un KeyError. Aquests tests exerceixen classify_dataset() de
# veritat (amb list_repo_refs/list_repo_commits substituïts per fakes, sense
# cap crida real a l'API) per comprovar que "status" hi és sempre.

class _FakeRefs:
    def __init__(self, tags=None, branches=None):
        self.tags = tags or []
        self.branches = branches or []


class _FakeCommit:
    def __init__(self, title, created_at=None, commit_id=None):
        self.title = title
        self.created_at = created_at
        self.commit_id = commit_id or title


class _FakeCompletedProcess:
    def __init__(self, returncode=0, stdout=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = ""


class TestClassifyDatasetFilters:
    """Els tres filtres de `classify_dataset`, del més barat al més car."""

    def test_tags_only_without_two_tags_nothing_else_is_queried(self, monkeypatch, tmp_path):
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=["v1"], branches=["main", "dev"]))
        files_calls = _current_files(monkeypatch, ["data/train.csv"])
        monkeypatch.setattr(es, "list_repo_commits", lambda **kw: (_ for _ in ()).throw(AssertionError("no")))
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds", tags_only=True)

        assert result["eligible"] is False
        assert result["eligibility_reason"] == es.ELIGIBILITY_REASONS["no_tags"]
        assert files_calls == []
        assert (result["num_data_files"], result["created_at"], result["downloads"]) == (None, None, None)

    def test_a_single_branch_and_no_tags_does_not_stop_the_dataset(self, monkeypatch, tmp_path):
        # Les branques ja no filtren (T-52): es mira igualment la versió actual i els commits.
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(branches=["main"]))
        files_calls = _current_files(monkeypatch, ["data/train.csv"])
        commit_calls = []
        monkeypatch.setattr(es, "list_repo_commits", lambda **kw: commit_calls.append(kw["repo_id"]) or iter([]))

        result = es.classify_dataset("org/ds")

        assert files_calls == ["org/ds"] and commit_calls == ["org/ds"]
        assert result["num_branches"] == 1
        assert result["eligibility_reason"] == es.ELIGIBILITY_REASONS["one_session"]

    def test_without_tabular_files_there_is_no_commit_listing_nor_clone(self, monkeypatch, tmp_path):
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=["v1", "v2"]))
        _current_files(monkeypatch, ["README.md", "videos/ep_0.mp4", "videos/ep_1.mp4"])
        monkeypatch.setattr(es, "list_repo_commits", lambda **kw: (_ for _ in ()).throw(AssertionError("no")))
        monkeypatch.setattr(es, "bare_clone", lambda ds, depth: (_ for _ in ()).throw(AssertionError("no")))
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds")

        assert result["eligible"] is False
        assert result["eligibility_reason"] == es.ELIGIBILITY_REASONS["no_tabular_files"]
        assert (result["num_data_files"], result["tabular_file_share"]) == (2, 0.0)

    def test_tabular_share_is_reported_for_candidates(self, monkeypatch, tmp_path):
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=["v1", "v2"]))
        _current_files(monkeypatch, ["README.md", "data/train.csv", "videos/ep_0.mp4", "videos/ep_1.mp4"])
        monkeypatch.setattr(es, "list_repo_commits",
                            lambda **kw: iter([_FakeCommit("Update README"), _FakeCommit("fix typo")]))
        _files_by_title(monkeypatch)
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds")

        assert (result["num_data_files"], result["tabular_file_share"]) == (3, round(1 / 3, 4))
        assert result["eligibility_reason"] == es.ELIGIBILITY_REASONS["no_tabular_commits"]

    def test_dataset_metadata_is_reported_for_candidates(self, monkeypatch, tmp_path):
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=["v1", "v2"]))
        _current_files(monkeypatch, ["data/train.csv"], created_at=datetime(2025, 3, 1, tzinfo=timezone.utc),
                       license=["mit", "cc-by-4.0"], downloads=42)
        monkeypatch.setattr(es, "list_repo_commits", lambda **kw: iter([]))
        _files_by_title(monkeypatch)
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds")

        assert (result["created_at"], result["license"], result["downloads"]) == (
            "2025-03-01T00:00:00+00:00", "mit,cc-by-4.0", 42)

    def test_metadata_missing_in_the_api_is_empty(self):
        assert es.dataset_metadata(_FakeRepoInfo([])) == {"created_at": None, "license": None, "downloads": None}

    def test_the_metadata_of_the_listing_is_kept_for_every_sampled_dataset(self):
        """La mostra guarda les metadades del llistat; la llicència surt de les etiquetes `license:*`."""
        from types import SimpleNamespace

        listed = [SimpleNamespace(id=f"org/ds{i}", created_at=datetime(2025, 3, 1, tzinfo=timezone.utc),
                                  downloads=i, tags=["task:qa", "license:mit", "license:cc-by-4.0"])
                  for i in range(3)]
        sample, n_seen = es.reservoir_sample_dataset_ids(iter(listed), 5, show_progress=False, keep=es.sample_entry)

        assert n_seen == 3
        assert sample[0] == ("org/ds0", {"created_at": "2025-03-01T00:00:00+00:00", "license": "mit,cc-by-4.0",
                                         "downloads": 0})
        assert es.listing_metadata(SimpleNamespace(id="x", tags=None)) == {
            "created_at": None, "license": None, "downloads": None}

    def test_the_metadata_of_the_listing_wins_over_dataset_info(self, monkeypatch, tmp_path):
        """Un dataset restringit o no candidat també té les metadades del llistat."""
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=["v1"]))
        listing = {"created_at": "2024-01-01T00:00:00+00:00", "license": "mit", "downloads": 7}

        result = es.classify_dataset("org/ds", metadata=listing)

        assert (result["created_at"], result["license"], result["downloads"]) == (
            "2024-01-01T00:00:00+00:00", "mit", 7)


class TestClassifyDatasetResultShape:
    def test_eligible_via_tags_requires_two_substantive_commits(self, monkeypatch, tmp_path):
        # >=2 tags amb >=2 commits substantius (mateix llindar que el
        # Criteri B) -> elegible via Criteri A.
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=["v1", "v2"]))
        monkeypatch.setattr(
            es, "list_repo_commits",
            lambda **kw: iter([
                _FakeCommit("Update README"),
                _FakeCommit("Add new records"),
                _FakeCommit("Fix labeling errors"),
            ]),
        )
        _files_by_title(monkeypatch)
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds")

        assert result["status"] == "classified"
        assert result["eligible"] is True
        assert result["eligibility_reason"] == "Criteri A: tags>=2 i >=2 commits amb dades tabulars"

    def test_tags_with_only_one_substantive_commit_are_not_eligible(self, monkeypatch, tmp_path):
        # >=2 tags però només 1 commit substantiu (per sota del llindar de
        # 2) -> NO elegible via Criteri A.
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=["v1", "v2"]))
        monkeypatch.setattr(
            es, "list_repo_commits",
            lambda **kw: iter([_FakeCommit("Update README"), _FakeCommit("Add new records")]),
        )
        _files_by_title(monkeypatch)
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds")

        assert result["status"] == "classified"
        assert result["eligible"] is False

    def test_tags_without_any_substantive_commit_are_not_eligible(self, monkeypatch, tmp_path):
        # >=2 tags però TOTS els commits són purament de metadades/documentació
        # (el cas improbable que motiva aquest guard) -> NO elegible via Criteri A.
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=["v1", "v2"]))
        monkeypatch.setattr(
            es, "list_repo_commits",
            lambda **kw: iter([_FakeCommit("Update README"), _FakeCommit("fix typo")]),
        )
        _files_by_title(monkeypatch)
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds")

        assert result["status"] == "classified"
        assert result["eligible"] is False

    def test_tags_only_still_verifies_substantive_commits_for_criteria_a(self, monkeypatch, tmp_path):
        # tags_only=True NO evita list_repo_commits: el Criteri A es
        # verifica amb el mateix rigor que en mode normal.
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=["v1", "v2"]))
        monkeypatch.setattr(
            es, "list_repo_commits",
            lambda **kw: iter([_FakeCommit("Add new records"), _FakeCommit("Fix labeling errors")]),
        )
        _files_by_title(monkeypatch)
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds", tags_only=True)

        assert result["eligible"] is True
        assert result["eligibility_reason"] == "Criteri A: tags>=2 i >=2 commits amb dades tabulars"

    def test_tags_only_with_insufficient_substantive_commits_is_not_eligible(self, monkeypatch, tmp_path):
        # >=2 tags per si sols ja NO n'hi ha prou (a diferència del
        # comportament antic de "camí ràpid").
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=["v1", "v2"]))
        monkeypatch.setattr(
            es, "list_repo_commits",
            lambda **kw: iter([_FakeCommit("Update README"), _FakeCommit("Add new records")]),
        )
        _files_by_title(monkeypatch)
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds", tags_only=True)

        assert result["eligible"] is False

    def test_tags_only_never_eligible_via_criteria_b(self, monkeypatch, tmp_path):
        # tags<2 amb tags_only=True: el Criteri B mai pot aplicar-se en
        # aquest mode, així que el dataset s'atura al pas 1, tingui les
        # branques que tingui (list_repo_commits no s'hauria de cridar).
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(branches=["main", "dev"]))
        monkeypatch.setattr(
            es, "list_repo_commits",
            lambda **kw: (_ for _ in ()).throw(AssertionError("no s'hauria de cridar")),
        )
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds", tags_only=True)

        assert result["eligible"] is False

    def test_status_is_classified_when_ineligible(self, monkeypatch, tmp_path):
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs())
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds")

        assert result["status"] == "classified"
        assert result["eligible"] is False
        assert result["eligibility_reason"] != ""

    def test_status_is_access_restricted_on_403(self, monkeypatch, tmp_path):
        import httpx
        from huggingface_hub.utils import HfHubHTTPError

        def gated(**kw):
            request = httpx.Request("GET", "https://huggingface.co/api/datasets/org/ds/refs")
            response = httpx.Response(403, request=request)
            raise HfHubHTTPError("gated", response=response)

        monkeypatch.setattr(es, "list_repo_refs", gated)
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds")

        assert result["status"] == "access_restricted"
        assert result["eligible"] is False

    def test_status_is_error_on_unexpected_exception(self, monkeypatch, tmp_path):
        def boom(**kw):
            raise ValueError("something unexpected")

        monkeypatch.setattr(es, "list_repo_refs", boom)
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds")

        assert result["status"] == "error"
        assert result["eligible"] is False

    def test_eligible_via_sessions_with_a_single_branch(
        self, monkeypatch, tmp_path
    ):
        # Només `main`, sense tags, i commits tabulars separats per més del
        # llindar (MIN_SUBSTANTIVE_GAP_HOURS) -> elegible via Criteri B (T-52).
        now = datetime(2026, 1, 1, 12, 0, 0)
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(branches=["main"]))
        monkeypatch.setattr(
            es, "list_repo_commits",
            lambda **kw: iter([
                _FakeCommit("Add new records", created_at=now),
                _FakeCommit("Update README", created_at=now - timedelta(minutes=30)),
                _FakeCommit("Fix labeling errors", created_at=now - timedelta(days=2)),
            ]),
        )
        _files_by_title(monkeypatch)
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds")

        assert result["status"] == "classified"
        assert result["eligible"] is True
        assert result["eligibility_reason"].startswith("Criteri B")

    def test_substantive_commits_clustered_in_time_are_not_eligible(
        self, monkeypatch, tmp_path
    ):
        # Patró LeRobot: desenes de commits substantius (segons la
        # heurística de títol) però tots dins d'una única sessió de pujada
        # de pocs minuts -> NO elegible via Criteri B (US-108), encara que
        # tingui més d'una branca. El README de fa dies fa que es cloni.
        now = datetime(2026, 1, 1, 12, 0, 0)
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(branches=["main", "v2.0"]))
        monkeypatch.setattr(
            es, "list_repo_commits",
            lambda **kw: iter([
                _FakeCommit("Add new episode 3", created_at=now),
                _FakeCommit("Add new episode 2", created_at=now - timedelta(minutes=2)),
                _FakeCommit("Add new episode 1", created_at=now - timedelta(minutes=5)),
                _FakeCommit("Update README", created_at=now - timedelta(days=3)),
            ]),
        )
        _files_by_title(monkeypatch)
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds")

        assert result["status"] == "classified"
        assert result["eligibility_reason"] == es.ELIGIBILITY_REASONS["no_tabular_commits"]

    def test_result_has_status_key_regardless_of_path(self, monkeypatch, tmp_path):
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))
        monkeypatch.setattr(
            es, "list_repo_commits", lambda **kw: iter([_FakeCommit("Add new records")])
        )
        monkeypatch.setattr(es, "bare_clone", _no_git_clone)

        for fake_refs_fn in (
            lambda **kw: _FakeRefs(tags=["v1", "v2"]),
            lambda **kw: _FakeRefs(),
            lambda **kw: (_ for _ in ()).throw(ValueError("boom")),
        ):
            monkeypatch.setattr(es, "list_repo_refs", fake_refs_fn)
            result = es.classify_dataset("org/ds")
            assert "status" in result
            assert result["status"] in ("classified", "access_restricted", "error")


# ---------------------------------------------------------------------------
# compare_change_units -- Fase 2: cada parella de revisions passa pel motor
# ---------------------------------------------------------------------------

class TestCompareChangeUnits:
    """Fase 2 amb el motor: una comparació del dataset per parella de revisions (`diffengine.pairs`)."""

    @staticmethod
    def _comparison(status="ok", result=None, old=("data/train.csv",), new=("data/train.csv",), size=300):
        from diffengine.datafiles import DatasetFiles, file_format
        from diffengine.pairs import Comparison

        def files(paths):
            return DatasetFiles(paths, (file_format(paths[0]),) if paths else ())
        return Comparison(files(old), files(new), size, status, result)

    def test_returns_one_row_per_change(self, monkeypatch):
        from diffengine.output import Change, DiffResult

        result = DiffResult("ok", [Change("C221", column="b", subtype="unexplained")])
        monkeypatch.setattr(es.pairs, "compare_revisions", lambda *a, **kw: self._comparison(result=result))

        changes, _ = es.compare_change_units("org/ds", [("sha1", "sha2")], "tok", es.RETRY_CONFIG)

        assert changes == [{"dataset_id": "org/ds", "version_from": "sha1", "version_to": "sha2", "code": "C221"}]

    def test_download_failure_gives_no_changes(self, monkeypatch):
        monkeypatch.setattr(es.pairs, "compare_revisions", lambda *a, **kw: self._comparison("download_failed"))

        changes, _ = es.compare_change_units("org/ds", [("sha1", "sha2")], "tok", es.RETRY_CONFIG)

        assert changes == []

    def test_every_pair_of_versions_has_a_status_even_without_codes(self, monkeypatch):
        from diffengine.output import Change, DiffResult

        compared = {
            # El mateix codi en dues columnes compta un sol cop, com a change_classification.csv.
            "sha2": self._comparison(result=DiffResult("ok", [Change("C221", column="a"), Change("C221", column="b"),
                                                              Change("C223", column="c")])),
            "sha3": self._comparison("too_large", size=900),
            # Un dataset que desapareix no té fitxers a la versió nova.
            "sha4": self._comparison("absent_new", old=("a-0.parquet", "a-1.parquet"), new=(), size=200),
        }
        monkeypatch.setattr(es.pairs, "compare_revisions", lambda dataset_id, old, new, *a, **kw: compared[new])

        _, statuses = es.compare_change_units("org/ds", [("sha1", "sha2"), ("sha2", "sha3"), ("sha3", "sha4")],
                                              "tok", es.RETRY_CONFIG)

        assert [(r["version_to"], r["status"], r["n_codes"], r["format_from"], r["format_to"], r["n_files_from"],
                 r["n_files_to"], r["size_bytes"]) for r in statuses] == [
            ("sha2", "ok", 2, "csv", "csv", 1, 1, 300),
            ("sha3", "too_large", 0, "csv", "csv", 1, 1, 900),
            ("sha4", "absent_new", 0, "parquet", None, 2, 0, 200),
        ]

    def test_no_units_means_no_hub_calls(self, monkeypatch):
        def must_not_be_called(*a, **kw):
            raise AssertionError("no s'havia de consultar el Hub")

        monkeypatch.setattr(es.pairs, "compare_revisions", must_not_be_called)
        assert es.compare_change_units("org/ds", [], "tok", es.RETRY_CONFIG) == ([], [])

    def test_passes_the_engine_config_to_the_engine(self, monkeypatch):
        seen = []
        monkeypatch.setattr(es.pairs, "compare_revisions",
                            lambda *a, **kw: seen.append(kw["config"]) or TestCompareChangeUnits._comparison("ok"))
        config = es.engine_config(1)

        es.compare_change_units("org/ds", [("sha1", "sha2")], "tok", es.RETRY_CONFIG, config)

        assert seen == [config]


class TestMaxTableSize:
    """La mida màxima d'una taula és un paràmetre de l'execució (`--max-dataset-mb`)."""

    def test_the_default_is_the_engine_default(self):
        assert es.DEFAULT_MAX_DATASET_MB == 500
        assert es.engine_config().max_dataset_bytes == es.DEFAULT_CONFIG.max_dataset_bytes

    def test_megabytes_become_bytes_and_nothing_else_changes(self):
        from dataclasses import replace

        config = es.engine_config(1.5)

        assert config.max_dataset_bytes == int(1.5 * 1024**2)
        assert replace(config, max_dataset_bytes=es.DEFAULT_CONFIG.max_dataset_bytes,
                       formats=es.DEFAULT_CONFIG.formats, max_memory_bytes=None) == es.DEFAULT_CONFIG

    def test_cli_reads_the_limit(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["eligibility_scan.py", "--classify-versions", "v.csv", "--max-dataset-mb",
                                          "1000"])
        assert es.parse_args().max_dataset_mb == 1000

    @pytest.mark.parametrize("value", ["0", "-5", "molt"])
    def test_cli_rejects_a_limit_that_is_not_a_positive_number(self, monkeypatch, value):
        monkeypatch.setattr(sys, "argv", ["eligibility_scan.py", "--classify-versions", "v.csv", "--max-dataset-mb",
                                          value])
        with pytest.raises(SystemExit):
            es.parse_args()

    def test_run_classification_uses_the_limit(self, monkeypatch, tmp_path):
        versions = _write_versions(tmp_path, {"org/ds": [("sha1", 1), ("sha2", 2)]})
        monkeypatch.setattr(es, "OUTPUT_DIR", str(tmp_path))
        seen = []
        monkeypatch.setattr(es, "compare_change_units", lambda *a: seen.append(a[4]) or ([], []))

        es.run_classification(versions, es.engine_config(3))

        assert [c.max_dataset_bytes for c in seen] == [3 * 1024**2]


    def test_run_classification_passes_the_json_documents_of_the_report(self, monkeypatch, tmp_path):
        """T-47: la Fase 2 llegeix els documents JSON de l'`eligibility_report.csv` de la mateixa carpeta."""
        versions = _write_versions(tmp_path, {ds: [("sha1", 1), ("sha2", 2)] for ds in ("org/a", "org/b")})
        pd.DataFrame({"dataset_id": ["org/a", "org/b"],
                      "json_documents": ["dataset_metadata.json;web/#.json", None]}).to_csv(
            tmp_path / "eligibility_report.csv", index=False)
        monkeypatch.setattr(es, "OUTPUT_DIR", str(tmp_path))
        seen = {}
        monkeypatch.setattr(es, "compare_change_units", lambda *a: seen.update({a[0]: a[5]}) or ([], []))

        es.run_classification(versions)

        assert seen == {"org/a": {"dataset_metadata.json", "web/#.json"}, "org/b": frozenset()}

    def test_without_a_report_nothing_is_skipped(self, tmp_path):
        assert es.report_documents(str(tmp_path)) == {}
        pd.DataFrame({"dataset_id": ["org/a"]}).to_csv(tmp_path / "eligibility_report.csv", index=False)
        assert es.report_documents(str(tmp_path)) == {}


class TestMaxMemory:
    """T-59: la memòria màxima de cada comparació és un paràmetre de l'execució (`--max-memory-mb`)."""

    def test_the_pipeline_compares_with_a_memory_limit_by_default(self):
        assert es.DEFAULT_MAX_MEMORY_MB == 6144
        assert es.engine_config().max_memory_bytes == 6144 * 1024**2
        assert es.engine_config(max_memory_mb=512).max_memory_bytes == 512 * 1024**2

    def test_cli_reads_the_limit(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["eligibility_scan.py", "--classify-versions", "v.csv", "--max-memory-mb",
                                          "4096"])
        assert es.parse_args().max_memory_mb == 4096

    @pytest.mark.parametrize("value", ["0", "-1", "molt"])
    def test_cli_rejects_a_limit_that_is_not_a_positive_number(self, monkeypatch, value):
        monkeypatch.setattr(sys, "argv", ["eligibility_scan.py", "--classify-versions", "v.csv", "--max-memory-mb",
                                          value])
        with pytest.raises(SystemExit):
            es.parse_args()


class TestMinDistributionDistance:
    """El llindar de distribució (C530) és un paràmetre de l'execució (`--min-distribution-distance`)."""

    def test_the_default_is_the_engine_default(self):
        assert es.DEFAULT_MIN_DISTRIBUTION_DISTANCE == 0.1
        assert es.engine_config().c530_min_distance == es.DEFAULT_CONFIG.c530_min_distance

    def test_only_the_threshold_changes(self):
        from dataclasses import replace

        config = es.engine_config(min_distribution_distance=0.25)

        assert config.c530_min_distance == 0.25
        assert replace(config, c530_min_distance=es.DEFAULT_CONFIG.c530_min_distance,
                       formats=es.DEFAULT_CONFIG.formats, max_memory_bytes=None) == es.DEFAULT_CONFIG

    def test_cli_reads_the_threshold(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["eligibility_scan.py", "--classify-versions", "v.csv",
                                          "--min-distribution-distance", "0.2"])
        assert es.parse_args().min_distribution_distance == 0.2

    @pytest.mark.parametrize("value", ["0", "-0.1", "1.5", "molt"])
    def test_cli_rejects_a_threshold_outside_0_and_1(self, monkeypatch, value):
        monkeypatch.setattr(sys, "argv", ["eligibility_scan.py", "--classify-versions", "v.csv",
                                          "--min-distribution-distance", value])
        with pytest.raises(SystemExit):
            es.parse_args()


# ---------------------------------------------------------------------------
# Commits tabulars: la Fase 0 els retorna en memòria i la Fase 1 els reaprofita
# ---------------------------------------------------------------------------

def _record_units(monkeypatch):
    """Substitueix la comparació per una que només apunta les parelles rebudes."""
    calls = []

    def fake(dataset_id, units_to_compare, hf_token, retry_config, config=None, documents=frozenset()):
        calls.extend(units_to_compare)
        return [{"dataset_id": dataset_id, "version_from": o, "version_to": n, "code": "C421"}
                for o, n in units_to_compare], []

    monkeypatch.setattr(es, "compare_change_units", fake)
    return calls


class TestTabularCommitsFromPhase0:
    def test_eligible_dataset_keeps_its_tabular_commits(self, monkeypatch, tmp_path):
        commits = [_FakeCommit(f"Add batch {i}", commit_id=f"c{i}") for i in (4, 3, 2, 1)]
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=["v1", "v2"]))
        monkeypatch.setattr(es, "list_repo_commits", lambda **kw: commits)
        _files_by_title(monkeypatch)
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds")

        assert result["eligible"] is True
        assert result["num_tabular_commits"] == 4
        assert result["tabular_commits"] == commits

    def test_ineligible_dataset_keeps_no_commits(self, monkeypatch, tmp_path):
        # Commits amb dades, però tots en una sola sessió i sense tags: no és elegible.
        now = datetime(2026, 1, 1, 12, 0, 0)
        commits = [_FakeCommit(f"Add episode {i}", created_at=now - timedelta(minutes=i)) for i in range(5)]
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(branches=["main"]))
        monkeypatch.setattr(es, "list_repo_commits", lambda **kw: commits)
        _files_by_title(monkeypatch)
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        result = es.classify_dataset("org/ds")

        assert result["eligible"] is False
        assert result["tabular_commits"] == []

    def test_report_keeps_tabular_share_and_metadata_but_not_the_commits(self, monkeypatch, tmp_path):
        import pandas as pd

        monkeypatch.setattr(es, "OUTPUT_DIR", str(tmp_path))
        row = {
            "dataset_id": "org/ds", "num_tags": 2, "num_branches": 1, "num_tabular_commits": 1,
            "eligible": True, "eligibility_reason": es.ELIGIBILITY_REASONS["A"], "status": "classified",
            "error_category": "", "error": "", "num_data_files": 3, "tabular_file_share": 0.5,
            "created_at": "2025-03-01T00:00:00+00:00", "license": "mit", "downloads": 42,
            "tabular_commits": [_FakeCommit("Add rows", commit_id="c2")],
        }

        csv_path, _, summary = es.write_results([row], total_scanned=1)

        report = pd.read_csv(csv_path)
        assert "tabular_commits" not in report.columns
        assert report[["num_data_files", "tabular_file_share", "created_at", "license", "downloads"]].values.tolist() == [
            [3, 0.5, "2025-03-01T00:00:00+00:00", "mit", 42]]
        assert sorted(os.listdir(tmp_path)) == ["eligibility_report.csv", "funnel_summary.json"]
        # Cada execució diu amb quin buit entre sessions s'ha fet (T-53).
        assert summary["session_gap_hours"] == es.MIN_SUBSTANTIVE_GAP_HOURS
        assert {"eligible", "ineligible", "access_restricted", "errors"} <= set(summary)
        assert not any(k.startswith("with_") for k in summary)

    def test_phase1_run_alone_looks_the_commits_up_again(self, monkeypatch):
        commits = [_FakeCommit("Add rows", commit_id="c1")]
        monkeypatch.setattr(es, "classify_dataset", lambda ds: {"dataset_id": ds, "tabular_commits": commits})

        assert es.tabular_commits_of("org/ds") == commits


def _write_versions(tmp_path, versions_by_dataset):
    """Escriu un `versions.csv` com el de la Fase 1: una fila per versió, `(SHA, ordre)`."""
    import pandas as pd

    path = tmp_path / "versions.csv"
    pd.DataFrame([{"dataset_id": ds, "version_order": order, "commit_sha": sha, "status": "ok"}
                  for ds, shas in versions_by_dataset.items() for sha, order in shas]).to_csv(path, index=False)
    return str(path)


class TestVersionPairs:
    @staticmethod
    def _versions(*rows):
        import pandas as pd

        return pd.DataFrame(rows, columns=["commit_sha", "version_order"])

    def test_each_version_is_compared_with_the_next_one(self):
        # L'ordre és el de `version_order`, no el de les files.
        assert es.version_pairs(self._versions(("c3", 3), ("c1", 1), ("c2", 2))) == [("c1", "c2"), ("c2", "c3")]

    def test_versions_without_commit_are_skipped(self):
        assert es.version_pairs(self._versions(("c1", 1), (None, 2), ("", 3), ("c4", 4))) == [("c1", "c4")]

    def test_two_tags_on_the_same_commit_are_not_compared(self):
        assert es.version_pairs(self._versions(("c1", 1), ("c2", 2), ("c2", 3), ("c3", 4))) == [
            ("c1", "c2"), ("c2", "c3")]

    def test_a_single_version_gives_no_pairs(self):
        assert es.version_pairs(self._versions(("c1", 1))) == []


class TestRunClassification:
    def test_compares_consecutive_versions_of_each_dataset(self, monkeypatch, tmp_path):
        versions = _write_versions(tmp_path, {"org/a": [("a1", 1), ("a2", 2), ("a3", 3)], "org/b": [("b1", 1)]})
        monkeypatch.setattr(es, "OUTPUT_DIR", str(tmp_path))
        monkeypatch.setattr(es, "classify_dataset", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("no")))
        calls = _record_units(monkeypatch)

        es.run_classification(versions)

        # org/b té una sola versió: no hi ha res a comparar.
        assert calls == [("a1", "a2"), ("a2", "a3")]

    def test_a_failing_dataset_is_logged_and_the_rest_continue(self, monkeypatch, tmp_path):
        import pandas as pd

        versions = _write_versions(tmp_path, {ds: [("c1", 1), ("c2", 2)] for ds in ("org/bad", "org/ok")})
        monkeypatch.setattr(es, "OUTPUT_DIR", str(tmp_path))
        monkeypatch.setattr(es, "FAILURES_LOG_PATH", str(tmp_path / "failures.csv"))

        def compare(dataset_id, units_to_compare, hf_token, retry_config, config=None, documents=frozenset()):
            if dataset_id == "org/bad":
                raise ValueError("boom")
            return [{"dataset_id": dataset_id, "version_from": "c1", "version_to": "c2", "code": "C421"}], []

        monkeypatch.setattr(es, "compare_change_units", compare)

        output_csv = es.run_classification(versions)

        assert pd.read_csv(output_csv)["dataset_id"].tolist() == ["org/ok"]
        failures = pd.read_csv(tmp_path / "failures.csv")
        assert failures[["dataset_id", "source"]].values.tolist() == [["org/bad", "classification"]]

    def test_rows_of_finished_datasets_survive_a_run_stopped_halfway(self, monkeypatch, tmp_path):
        # Execució run_9: el procés es va aturar al quart dataset i no en va quedar cap fila.
        import pandas as pd

        versions = _write_versions(tmp_path, {ds: [("c1", 1), ("c2", 2)] for ds in ("org/done", "org/killed")})
        monkeypatch.setattr(es, "OUTPUT_DIR", str(tmp_path))

        def compare(dataset_id, units_to_compare, hf_token, retry_config, config=None, documents=frozenset()):
            if dataset_id == "org/killed":
                raise KeyboardInterrupt
            return ([{"dataset_id": dataset_id, "version_from": "c1", "version_to": "c2", "code": "C421"}],
                    [{"dataset_id": dataset_id, "version_from": "c1", "version_to": "c2", "status": "ok",
                      "n_codes": 1}])

        monkeypatch.setattr(es, "compare_change_units", compare)

        with pytest.raises(KeyboardInterrupt):
            es.run_classification(versions)

        out = pd.read_csv(tmp_path / "change_classification.csv")
        assert out["dataset_id"].tolist() == ["org/done"]
        status = pd.read_csv(tmp_path / "comparison_status.csv")
        assert status["dataset_id"].tolist() == ["org/done"]

    def test_a_stopped_run_is_resumed_without_comparing_again(self, monkeypatch, tmp_path):
        # run_16: el procés es va aturar a la Fase 2 en tancar-se la sessió; `--resume` la continua.
        import pandas as pd

        versions = _write_versions(tmp_path, {ds: [("c1", 1), ("c2", 2)] for ds in ("org/done", "org/killed")})
        monkeypatch.setattr(es, "OUTPUT_DIR", str(tmp_path))
        compared = []

        def compare(dataset_id, units_to_compare, hf_token, retry_config, config=None, documents=frozenset()):
            compared.append(dataset_id)
            return ([{"dataset_id": dataset_id, "version_from": "c1", "version_to": "c2", "code": "C421"}],
                    [{"dataset_id": dataset_id, "version_from": "c1", "version_to": "c2", "status": "ok",
                      "n_codes": 1}])

        monkeypatch.setattr(es, "compare_change_units", compare)
        es.run_classification(versions)
        status = pd.read_csv(tmp_path / "comparison_status.csv")
        status[status["dataset_id"] == "org/done"].to_csv(tmp_path / "comparison_status.csv", index=False)
        compared.clear()

        es.run_classification(versions, resume=True)

        assert compared == ["org/killed"]
        assert pd.read_csv(tmp_path / "comparison_status.csv")["dataset_id"].tolist() == ["org/done", "org/killed"]

    def test_resume_writes_in_the_folder_of_the_versions(self, monkeypatch, tmp_path):
        monkeypatch.setattr(sys, "argv", ["eligibility_scan.py", "--classify-versions", "x/versions.csv", "--resume"])
        assert es.parse_args().resume is True
        monkeypatch.setattr(es, "OUTPUT_DIR", es.OUTPUT_DIR)  # es restaura en acabar el test
        assert es.use_run_dir(str(tmp_path)) == str(tmp_path)
        assert es.FAILURES_LOG_PATH == str(tmp_path / "failures.csv")

    def test_resume_needs_the_versions_to_classify(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["eligibility_scan.py", "--sample-size", "10", "--resume"])
        with pytest.raises(SystemExit):
            es.parse_args()

    def test_writes_one_row_per_pair_of_versions_and_code(self, monkeypatch, tmp_path):
        import pandas as pd

        versions = _write_versions(tmp_path, {"org/ds": [("sha1", 1), ("sha2", 2)]})

        def row(code):
            return {"dataset_id": "org/ds", "version_from": "sha1", "version_to": "sha2", "code": code}

        monkeypatch.setattr(es, "OUTPUT_DIR", str(tmp_path))
        # El mateix codi en dues columnes surt un sol cop.
        monkeypatch.setattr(es, "compare_change_units", lambda *a: ([row("C421"), row("C223"), row("C223")], []))

        output_csv = es.run_classification(versions)

        out = pd.read_csv(output_csv)
        assert output_csv == str(tmp_path / "change_classification.csv")
        assert list(out.columns) == ["dataset_id", "version_from", "version_to", "code", "description"]
        assert out["code"].tolist() == ["C421", "C223"]
        assert out.iloc[0]["description"] == "Afegir fila"

    def test_writes_the_status_of_every_comparison(self, monkeypatch, tmp_path):
        import pandas as pd

        from diffengine.output import Change, DiffResult

        versions = _write_versions(tmp_path, {"org/ds": [("sha1", 1), ("sha2", 2), ("sha3", 3)]})
        monkeypatch.setattr(es, "OUTPUT_DIR", str(tmp_path))

        def compare_revisions(dataset_id, old_rev, new_rev, token, call, config=None, documents=frozenset()):
            changes = [Change("C421"), Change("C510", column="a")] if new_rev == "sha2" else []
            return TestCompareChangeUnits._comparison(result=DiffResult("ok", changes))

        monkeypatch.setattr(es.pairs, "compare_revisions", compare_revisions)

        es.run_classification(versions)

        status = pd.read_csv(tmp_path / "comparison_status.csv")
        assert list(status.columns) == ["dataset_id", "version_from", "version_to", "status", "n_codes", "format_from",
                                        "format_to", "n_files_from", "n_files_to", "n_files_dropped_from",
                                        "n_files_dropped_to", "n_rows_from", "n_rows_to", "n_columns_from",
                                        "n_columns_to", "size_bytes"]
        assert status[["version_to", "status", "n_codes"]].values.tolist() == [["sha2", "ok", 2], ["sha3", "ok", 0]]
        # n_codes és el nombre de files de la parella de versions a change_classification.csv.
        changes = pd.read_csv(tmp_path / "change_classification.csv")
        per_pair = changes.groupby("version_to").size()
        assert all(per_pair.get(r.version_to, 0) == r.n_codes for r in status.itertuples())

    def test_never_produces_c100(self, monkeypatch, tmp_path):
        # Un canvi de format (CSV -> parquet) seria C100, que és fora d'abast.
        import io

        import pandas as pd

        from diffengine.engine import diff_bytes

        df = pd.DataFrame({"a": range(30), "b": ["x", "y", "z"] * 10})
        buf = io.BytesIO()
        df.to_parquet(buf, index=False)
        result = diff_bytes(df.to_csv(index=False).encode(), ".csv", buf.getvalue(), ".parquet")
        comparison = TestCompareChangeUnits._comparison(result=result, old=("data.csv",), new=("data.parquet",))
        monkeypatch.setattr(es.pairs, "compare_revisions", lambda *a, **kw: comparison)

        labels, _ = es.compare_change_units("org/ds", [("c1", "c2")], "tok", es.RETRY_CONFIG)

        assert all(label["code"] != "C100" for label in labels)

    def test_no_versions_writes_an_empty_table(self, monkeypatch, tmp_path):
        # La Fase 1 escriu un versions.csv buit (sense capçalera) si no extreu cap versió.
        import pandas as pd

        versions = tmp_path / "versions.csv"
        pd.DataFrame([]).to_csv(versions, index=False)
        monkeypatch.setattr(es, "OUTPUT_DIR", str(tmp_path))

        output_csv = es.run_classification(str(versions))

        assert pd.read_csv(output_csv).empty
        assert pd.read_csv(tmp_path / "comparison_status.csv").empty


# ---------------------------------------------------------------------------
# run_sampling -- retorna (csv_path, json_path, summary, tabular_commits) perquè un cridant
# extern (src/run_pipeline.py) pugui encadenar altres fases amb el
# mateix CSV sense re-derivar-ne la ruta, i passar els commits tabulars a la
# Fase 1 sense escriure'ls. NOMÉS fa mostreig/elegibilitat --
# encadenar la classificació de canvis és responsabilitat de l'orquestrador,
# no d'aquesta funció (vegeu tests/test_run_pipeline.py).
# ---------------------------------------------------------------------------

class TestRunSamplingReturnValue:
    def test_returns_csv_path_json_path_summary_and_tabular_commits(self, monkeypatch, tmp_path):
        commits = [_FakeCommit("Add rows", commit_id="c1")]
        monkeypatch.setattr(es, "iter_all_dataset_ids", lambda: iter(["org/ds", "org/no"]))
        monkeypatch.setattr(es, "reservoir_sample_dataset_ids", lambda ids, n, m, **kw: (["org/ds", "org/no"], 2))
        monkeypatch.setattr(
            es, "classify_dataset_safe",
            lambda item: {
                "dataset_id": item[1], "num_tags": 0, "num_branches": 0,
                "num_tabular_commits": 0, "eligible": item[1] == "org/ds",
                "eligibility_reason": "x", "status": "classified",
                "error_category": "", "error": "", "tabular_commits": commits if item[1] == "org/ds" else [],
            },
        )
        monkeypatch.setattr(es, "OUTPUT_DIR", str(tmp_path))

        csv_path, json_path, summary, tabular_commits = es.run_sampling(sample_size=2, max_scanned=None,
                                                                        num_threads=1)

        assert csv_path == os.path.join(str(tmp_path), "eligibility_report.csv")
        assert json_path == os.path.join(str(tmp_path), "funnel_summary.json")
        assert summary["eligible"] == 1
        assert "eligible_total" not in summary
        assert os.path.exists(csv_path)
        assert tabular_commits == {"org/ds": commits}  # només dels elegibles


# ---------------------------------------------------------------------------
# cluster_commit_times -- moguda de validate_eligible.py (US-108, ara
# eliminat) perquè és una funció pura reutilitzada per version_extractor.py
# ---------------------------------------------------------------------------

class TestClusterCommitTimes:
    def test_empty_list_returns_no_clusters(self):
        assert es.cluster_commit_times([]) == []

    def test_none_values_are_ignored(self):
        assert es.cluster_commit_times([None, None]) == []

    def test_single_time_is_one_cluster(self):
        t = datetime(2026, 1, 1, 12, 0, 0)
        assert es.cluster_commit_times([t]) == [[t]]

    def test_times_within_gap_form_one_cluster(self):
        base = datetime(2026, 1, 1, 12, 0, 0)
        times = [base, base + timedelta(minutes=5), base + timedelta(minutes=10)]
        clusters = es.cluster_commit_times(times, gap_hours=1.0)
        assert len(clusters) == 1
        assert len(clusters[0]) == 3

    def test_times_beyond_gap_form_separate_clusters(self):
        base = datetime(2026, 1, 1, 12, 0, 0)
        times = [base, base + timedelta(minutes=5), base + timedelta(days=2)]
        clusters = es.cluster_commit_times(times, gap_hours=1.0)
        assert len(clusters) == 2
        assert len(clusters[0]) == 2
        assert len(clusters[1]) == 1

    def test_clusters_are_chronologically_ordered_regardless_of_input_order(self):
        base = datetime(2026, 1, 1, 12, 0, 0)
        unordered = [base + timedelta(days=2), base, base + timedelta(minutes=5)]
        clusters = es.cluster_commit_times(unordered, gap_hours=1.0)
        assert clusters == [[base, base + timedelta(minutes=5)], [base + timedelta(days=2)]]


# ---------------------------------------------------------------------------
# json_documents — els documents JSON no són dades (decisió T-47)
# ---------------------------------------------------------------------------

DOCUMENT = b'{"model": "bge-m3", "dims": 1024, "doc": [0, 0, 1], "chunk": [0, 1, 0]}'
RECORDS = b'[{"id": 1, "text": "a"}, {"id": 2, "text": "b"}]'


class TestJsonDocuments:
    def test_each_group_is_read_once_and_documents_are_kept(self, monkeypatch):
        files = ["README.md", "data/train-00000-of-00002.json", "data/train-00001-of-00002.json",
                 "bge-m3/chunks.json", "logs/run.jsonl", "data/test.parquet"]
        calls = _json_prefixes(monkeypatch, {"data/train-00000-of-00002.json": RECORDS,
                                             "bge-m3/chunks.json": DOCUMENT, "logs/run.jsonl": b'{"a": 1}\n'})
        assert es.json_documents("org/ds", files) == {"bge-m#/chunks.json"}
        assert calls == ["bge-m3/chunks.json", "data/train-00000-of-00002.json", "logs/run.jsonl"]

    def test_metadata_files_and_other_formats_are_not_read(self, monkeypatch):
        calls = _json_prefixes(monkeypatch, {})
        assert es.json_documents("org/ds", ["dataset_info.json", "meta/info.json", "data/a.csv"]) == frozenset()
        assert calls == []

    def test_only_the_first_groups_are_read_and_the_rest_are_tables(self, monkeypatch):
        monkeypatch.setattr(es, "MAX_JSON_PROBES", 20)
        files = [f"part_{c}/data.json" for c in "abcdefghijklmnopqrstuvwxy"]  # 25 grups
        calls = _json_prefixes(monkeypatch, {f: DOCUMENT for f in files})
        documents = es.json_documents("org/ds", files)
        assert len(calls) == es.MAX_JSON_PROBES and len(documents) == es.MAX_JSON_PROBES
        assert "part_y/data.json" not in documents

    def test_a_json_that_cannot_be_read_counts_as_a_table(self):
        assert es.json_documents("org/ds", ["data/a.json"]) == frozenset()

    def test_the_report_cell_round_trips(self):
        text = es.join_documents({"b/#.json", "a.json"})
        assert text == "a.json;b/#.json"
        assert es.split_documents(text) == {"a.json", "b/#.json"}
        assert es.split_documents(float("nan")) == es.split_documents("") == frozenset()


class TestClassifyDatasetJsonDocuments:
    def test_a_repo_with_only_json_documents_is_not_eligible(self, monkeypatch):
        """run_13, dekmATtud/consilia-embeddings: un `chunks.json` (índex) al costat de cada `.bin` d'embeddings."""
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=["v0.2", "v0.3", "v0.4"]))
        files = ["README.md", "bge-m3/chunks.f16.bin", "bge-m3/chunks.json", "qwen3-4b/chunks.f16.bin",
                 "qwen3-4b/chunks.json"]
        _current_files(monkeypatch, files)
        _json_prefixes(monkeypatch, {"bge-m3/chunks.json": DOCUMENT, "qwen3-4b/chunks.json": DOCUMENT})
        monkeypatch.setattr(es, "list_repo_commits", lambda **kw: (_ for _ in ()).throw(AssertionError("no")))

        result = es.classify_dataset("org/ds")

        assert result["eligibility_reason"] == es.ELIGIBILITY_REASONS["no_tabular_files"]
        assert (result["num_data_files"], result["tabular_file_share"]) == (2, 0.0)
        assert result["num_json_documents"] == 2
        assert es.split_documents(result["json_documents"]) == {"bge-m#/chunks.json", "qwen#-#b/chunks.json"}

    def test_a_commit_that_only_touches_a_json_document_does_not_count(self, monkeypatch):
        """run_12, sambodhan/misclassified_urgency_dataset: parquet i `dataset_metadata.json`."""
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=["v1", "v2"]))
        _current_files(monkeypatch, ["README.md", "data/train.parquet", "dataset_metadata.json"])
        _json_prefixes(monkeypatch, {"dataset_metadata.json": b'{"version_tag": "v2", "splits": {"train": 6740}}'})
        touched = {"both": ["data/train.parquet", "dataset_metadata.json"], "meta": ["dataset_metadata.json"],
                   "data": ["data/train.parquet"]}
        monkeypatch.setattr(es, "list_repo_commits",
                            lambda **kw: iter([_FakeCommit("both"), _FakeCommit("meta"), _FakeCommit("data")]))
        monkeypatch.setattr(es, "bare_clone", _fake_git_clone)
        monkeypatch.setattr(es, "get_changed_files", lambda clone_dir, sha: touched[sha])

        result = es.classify_dataset("org/ds")

        assert result["eligible"] is True
        assert [c.title for c in result["tabular_commits"]] == ["both", "data"]
        assert (result["num_data_files"], result["tabular_file_share"], result["num_json_documents"]) == (1, 1.0, 1)


# ---------------------------------------------------------------------------
# Pas 5 de `classify_dataset`: les dades tabulars han de canviar entre dues versions seguides (decisió T-56)
# ---------------------------------------------------------------------------

class TestHasTabularChange:
    """La regla de `pairs.pair_datasets`, sobre els arbres del clon."""

    def test_a_changed_file_is_a_change(self):
        assert es.has_tabular_change([{"data.csv": "a", "README.md": "r"}, {"data.csv": "b", "README.md": "r"}])

    def test_an_added_file_is_a_change(self):
        assert es.has_tabular_change([{"a.csv": "a"}, {"a.csv": "a", "b.csv": "b"}])

    def test_the_same_content_is_not_a_change(self):
        assert not es.has_tabular_change([{"data.csv": "a", "README.md": "r1"}, {"data.csv": "a", "README.md": "r2"}])

    def test_a_version_without_data_cannot_be_compared(self):
        assert not es.has_tabular_change([{"README.md": "r"}, {"data.csv": "a"}])
        assert not es.has_tabular_change([{"data.csv": "a"}, {"videos/x.mp4": "v"}])

    def test_any_pair_is_enough(self):
        assert es.has_tabular_change([{"README.md": "r"}, {"data.csv": "a"}, {"data.csv": "a"}, {"data.csv": "b"}])

    def test_a_single_version_has_no_pair(self):
        assert not es.has_tabular_change([{"data.csv": "a"}])

    def test_json_documents_are_not_data(self):
        # Les metadades (`meta/`, `stats.json`) mai no compten; un document JSON, només si se sap que ho és.
        trees = [{"data.csv": "a", "meta/x/info.json": "1", "stats.json": "1", "labels.json": "1"},
                 {"data.csv": "a", "meta/x/info.json": "2", "stats.json": "2", "labels.json": "2"}]
        assert es.has_tabular_change(trees)
        assert not es.has_tabular_change(trees, frozenset({"labels.json"}))


class TestVersionTrees:
    def test_repeated_versions_in_a_row_are_compared_once(self, monkeypatch):
        monkeypatch.setattr(es, "read_tree", lambda clone_dir, sha: {"data.csv": sha})

        assert [sha for sha, _ in es.version_trees("/clone", ["a", "a", "b", "a"])] == ["a", "b", "a"]

    def test_only_the_most_recent_versions(self, monkeypatch):
        monkeypatch.setattr(es, "read_tree", lambda clone_dir, sha: {})
        shas = [f"c{i}" for i in range(es.MAX_VERSIONS + 3)]

        assert [sha for sha, _ in es.version_trees("/clone", shas)] == shas[3:]

    def test_without_clone_or_a_tree_there_is_no_answer(self, monkeypatch):
        monkeypatch.setattr(es, "read_tree", lambda clone_dir, sha: None if sha == "b" else {})

        assert es.version_trees(None, ["a"]) is None
        assert es.version_trees("/clone", None) is None
        assert es.version_trees("/clone", ["a", "b"]) is None


class TestSessionEndCommits:
    def test_the_last_commit_of_each_session(self):
        t = datetime(2026, 1, 1)
        commits = [_FakeCommit("c3", created_at=t + timedelta(days=3)), _FakeCommit("c2", created_at=t + timedelta(hours=1)),
                   _FakeCommit("c1", created_at=t), _FakeCommit("c0", created_at=None)]

        assert [c.commit_id for c in es.session_end_commits(commits)] == ["c2", "c3"]

    def test_commits_at_the_same_time_are_counted_once(self):
        t = datetime(2026, 1, 1)
        sessions = es.commit_sessions([_FakeCommit("a", created_at=t), _FakeCommit("b", created_at=t)])

        assert [[c.commit_id for c in s] for s in sessions] == [["a", "b"]]


class _LocalRepo:
    """Un repositori git de debò, a la carpeta del test, amb dates fixes: fa de clon."""

    def __init__(self, path):
        self.path = str(path)
        self.git("init", "-q", "-b", "main")

    def git(self, *args, date="2026-01-01T12:00:00"):
        env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date, "GIT_AUTHOR_NAME": "t",
               "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        return subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                              cwd=self.path, env=env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, files, date):
        """Escriu (o esborra, amb `None`) els fitxers i en fa un commit; en retorna un `_FakeCommit`."""
        for name, content in files.items():
            full = os.path.join(self.path, name)
            if content is None:
                os.remove(full)
                continue
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as f:
                f.write(content)
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "--allow-empty", "-m", "commit", date=date.isoformat())
        return _FakeCommit("commit", created_at=date, commit_id=self.git("rev-parse", "HEAD"))


@pytest.mark.skipif(subprocess.run(["git", "--version"], capture_output=True).returncode != 0, reason="sense git")
class TestVersionsInTheClone:
    """`tag_commits`, `read_tree` i el pas 5 sencer, amb un repositori local en lloc del clon."""

    DAY_1, DAY_3, DAY_5 = datetime(2026, 1, 1, 12), datetime(2026, 1, 3, 12), datetime(2026, 1, 5, 12)

    def _classify(self, monkeypatch, repo, commits, tags=()):
        @contextmanager
        def clone(dataset_id, depth):
            yield repo.path

        _current_files(monkeypatch, ["README.md", "data.csv"])
        monkeypatch.setattr(es, "list_repo_refs", lambda **kw: _FakeRefs(tags=list(tags)))
        monkeypatch.setattr(es, "list_repo_commits", lambda **kw: iter(reversed(commits)))
        monkeypatch.setattr(es, "bare_clone", clone)
        return es.classify_dataset("org/ds")

    def test_tags_are_ordered_by_date_and_annotated_tags_give_their_commit(self, tmp_path):
        repo = _LocalRepo(tmp_path)
        c1 = repo.commit({"data.csv": "a\n1\n"}, self.DAY_1)
        c2 = repo.commit({"data.csv": "a\n2\n"}, self.DAY_3)
        repo.git("tag", "-a", "v-old", "-m", "anotat", c1.commit_id)
        repo.git("tag", "a-new", c2.commit_id)

        assert es.tag_commits(repo.path) == [c1.commit_id, c2.commit_id]
        assert es.tag_commits(None) is None

    def test_read_tree_gives_the_blob_of_each_file(self, tmp_path):
        repo = _LocalRepo(tmp_path)
        c1 = repo.commit({"data.csv": "a\n1\n", "sub dir/x.csv": "b\n"}, self.DAY_1)

        tree = es.read_tree(repo.path, c1.commit_id)

        assert set(tree) == {"data.csv", "sub dir/x.csv"}
        assert tree["data.csv"] == repo.git("rev-parse", f"{c1.commit_id}:data.csv")
        assert es.read_tree(repo.path, "0" * 40) is None

    def test_sessions_that_end_with_the_same_data_are_not_eligible(self, monkeypatch, tmp_path):
        repo = _LocalRepo(tmp_path)
        commits = [repo.commit({"data.csv": "a\n1\n"}, self.DAY_1),
                   repo.commit({"data.csv": "a\n2\n"}, self.DAY_3),
                   repo.commit({"data.csv": "a\n1\n"}, self.DAY_3 + timedelta(hours=1))]

        result = self._classify(monkeypatch, repo, commits)

        assert result["eligibility_reason"] == es.ELIGIBILITY_REASONS["no_tabular_change"]
        assert (result["num_tabular_commits"], result["num_versions"], result["eligible"]) == (3, 2, False)

    def test_sessions_that_change_the_data_are_eligible(self, monkeypatch, tmp_path):
        repo = _LocalRepo(tmp_path)
        commits = [repo.commit({"data.csv": "a\n1\n"}, self.DAY_1), repo.commit({"data.csv": "a\n2\n"}, self.DAY_3)]

        result = self._classify(monkeypatch, repo, commits)

        assert result["eligibility_reason"].startswith("Criteri B")
        assert result["num_versions"] == 2

    def test_two_tags_on_the_same_commit_are_not_eligible(self, monkeypatch, tmp_path):
        repo = _LocalRepo(tmp_path)
        commits = [repo.commit({"data.csv": "a\n1\n"}, self.DAY_1), repo.commit({"data.csv": "a\n2\n"}, self.DAY_3)]
        repo.git("tag", "v1")
        repo.git("tag", "v2")

        result = self._classify(monkeypatch, repo, commits, tags=["v1", "v2"])

        assert result["eligibility_reason"] == es.ELIGIBILITY_REASONS["no_tabular_change"]
        assert result["num_versions"] == 2

    def test_a_tag_missing_from_the_clone_does_not_exclude_the_dataset(self, monkeypatch, tmp_path):
        # El clon només porta els tags dels commits de `main`: si en falta algun, no es pot decidir.
        repo = _LocalRepo(tmp_path)
        commits = [repo.commit({"data.csv": "a\n1\n"}, self.DAY_1), repo.commit({"data.csv": "a\n2\n"}, self.DAY_3)]
        repo.git("tag", "v1")
        repo.git("tag", "v2")

        result = self._classify(monkeypatch, repo, commits, tags=["v1", "v2", "v3"])

        assert result["eligibility_reason"].startswith("Criteri A")

    def test_json_documents_of_older_versions_are_found_at_their_revision(self, monkeypatch, tmp_path):
        # huggingface/label-files: els JSON d'una versió antiga, amb un altre nom, no són a la versió actual.
        repo = _LocalRepo(tmp_path)
        commits = [repo.commit({"data.csv": "a\n1\n", "labels/old.json": "{}"}, self.DAY_1),
                   repo.commit({"data.csv": "a\n1\n", "labels/old.json": "{ }"}, self.DAY_3),
                   repo.commit({"labels/old.json": None}, self.DAY_5)]
        probes = []

        def prefix(ds, path, revision=None):
            probes.append((path, revision))
            return DOCUMENT

        monkeypatch.setattr(es, "read_prefix", prefix)

        result = self._classify(monkeypatch, repo, commits)

        assert probes == [("labels/old.json", commits[1].commit_id)]
        assert es.split_documents(result["json_documents"]) == {"labels/old.json"}
        assert result["eligibility_reason"] == es.ELIGIBILITY_REASONS["no_tabular_change"]
