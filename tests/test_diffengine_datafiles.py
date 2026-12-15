"""Tests de `diffengine.datafiles`: quins fitxers formen el dataset en una revisió, sense xarxa."""

import pytest

from diffengine import datafiles
from diffengine.datafiles import dataset_files


class TestDatasetFiles:
    def test_every_data_file_of_the_repository_is_part_of_the_dataset(self):
        data = dataset_files(["README.md", "data/train-00000-of-00002.parquet", "data/train-00001-of-00002.parquet",
                              "data/test-00000-of-00001.parquet", "notes.parquet"])
        assert data.files == ("data/test-00000-of-00001.parquet", "data/train-00000-of-00002.parquet",
                              "data/train-00001-of-00002.parquet", "notes.parquet")
        assert data.fmt == "parquet"

    def test_one_file_per_year_or_per_document_is_one_dataset(self):
        assert dataset_files(["data/sales_2020.csv", "data/sales_2019.csv"]).files == (
            "data/sales_2019.csv", "data/sales_2020.csv")
        # `pulsia/fr-bench-pdf2md` (run_9): una carpeta per document.
        files = ["pdfs/charts/thesis_page3/tests_graphics.jsonl", "pdfs/forms/Scan_12_page0/tests.jsonl"]
        assert dataset_files(files).files == tuple(sorted(files))

    def test_files_are_in_natural_order(self):
        data = dataset_files(["data/part_10.csv", "data/part_2.csv", "data/part_1.csv"])
        assert data.files == ("data/part_1.csv", "data/part_2.csv", "data/part_10.csv")

    def test_metadata_is_not_part_of_the_dataset(self):
        """LeRobot: les dades són a `data/`; `meta/` són índexs d'episodis i estadístiques."""
        files = ["data/chunk-000/episode_000000.parquet", "meta/episodes/chunk-000/file-000.parquet",
                 "meta/tasks.parquet", "meta/info.json", "dataset_infos.json", "videos/chunk-000/a.mp4"]
        assert dataset_files(files).files == ("data/chunk-000/episode_000000.parquet",)

    def test_every_listed_format_is_part_of_the_dataset(self):
        """Decisió T-44: el format ja no importa; tots els fitxers de dades es llegeixen."""
        data = dataset_files(["b.parquet", "a.parquet", "c.csv", "README.md"])
        assert data.files == ("a.parquet", "b.parquet", "c.csv")
        assert (data.formats, data.fmt) == (("csv", "parquet"), "csv+parquet")

    def test_formats_follow_the_order_of_the_list(self):
        assert dataset_files(["data.csv", "data.parquet"], formats=("parquet", "csv")).fmt == "parquet+csv"

    def test_a_format_left_out_of_the_list_is_not_data(self):
        assert dataset_files(["a.json", "b.parquet"], formats=("json",)).files == ("a.json",)
        assert dataset_files(["b.parquet"], formats=("json",)) == datafiles.DatasetFiles((), ())
        assert dataset_files(["b.parquet"], formats=("json",)).fmt is None


class TestFormats:
    def test_a_file_is_tabular_only_in_a_listed_format_and_outside_metadata(self):
        assert datafiles.is_tabular_path("data/train.CSV")
        assert datafiles.is_tabular_path("data/train.csv", ("csv",))
        assert not datafiles.is_tabular_path("data/train.parquet", ("csv",))
        assert not datafiles.is_tabular_path("meta/info.json", ("json",))
        assert not datafiles.is_tabular_path("meta/episodes.jsonl")
        assert not datafiles.is_tabular_path("changelog.json")

    def test_metadata_folders_count_at_any_depth(self):
        """T-58: `ThisIsSoMe/science_agent_envs_v0.1` i `supanthadey1/glycorpus` (run_16)."""
        assert datafiles.in_metadata_dir("envs/_metadata/a/sources.json")
        assert datafiles.in_metadata_dir("data/Provenance/runs.tsv")
        assert not datafiles.in_metadata_dir("meta.csv")
        assert not datafiles.in_metadata_dir("metadata/train.csv")  # imagefolder: `metadata.csv` són les dades
        assert not datafiles.is_tabular_path("envs/_metadata/a/sources.json")

    @pytest.mark.parametrize("path", ["manifest.jsonl", "update-2026-11/manifest.parquet", "MANIFEST_SHA256.tsv",
                                      "registry.json", "REPORTS/INDEX.tsv", "objects/chair/meta.json",
                                      "sha256sums.csv"])
    def test_files_that_describe_the_others_are_metadata(self, path):
        """T-58: els manifests, registres, índexs i sumes de control de run_16."""
        assert datafiles.is_metadata_path(path)
        assert not datafiles.is_tabular_path(path)

    @pytest.mark.parametrize("path", ["manifestos.csv", "indexed_prices.csv", "metabolites.parquet",
                                      "data/train.index.csv", "metadata.jsonl"])
    def test_names_that_only_start_like_metadata_are_data(self, path):
        assert datafiles.is_tabular_path(path)


class TestJsonContent:
    """T-47: la regla barata del principi d'un JSON (la Fase 0) i els documents a `dataset_files`."""

    @pytest.mark.parametrize("prefix, fmt, kind", [
        (b'[{"id": 1}, {"id": 2}]', "json", datafiles.TABLE),
        (b'\xef\xbb\xbf\n  [\n  {"id": 1', "json", datafiles.TABLE),  # BOM, espais i tallat
        (b'{"version": "v1", "splits": {"train": 10}}', "json", datafiles.DOCUMENT),
        (b'[]', "json", datafiles.DOCUMENT),
        (b'["train", "test"]', "json", datafiles.DOCUMENT),
        (b'42', "json", datafiles.DOCUMENT),
        (b'[', "json", None),
        (b'', "json", None),
        (b'\n{"id": 1}\n{"id": 2}\n', "jsonl", datafiles.TABLE),
        (b'[1, 2]\n', "jsonl", datafiles.DOCUMENT),
    ])
    def test_json_prefix_kind(self, prefix, fmt, kind):
        assert datafiles.json_prefix_kind(prefix, fmt) == kind

    def test_shards_and_numbered_folders_are_one_group(self):
        assert datafiles.document_pattern("data/train-00001-of-00003.json") == "data/train-#-of-#.json"
        assert datafiles.document_pattern("v2026.09.05/audits/17.json") == "v#.#.#/*/#.json"
        assert datafiles.document_pattern("labels.json") == "labels.json"

    def test_the_same_file_in_every_folder_is_one_group(self):
        """T-58: `g-ronimo/objects` (run_16) té un `meta.json` a cadascuna de les 10.778 carpetes."""
        patterns = {datafiles.document_pattern(p) for p in
                    ["google-scanned-objects/Chair/scene.json", "google-scanned-objects/Mug_2/scene.json",
                     "google-scanned-objects/a/b/scene.json"]}
        assert patterns == {"google-scanned-objects/*/scene.json", "google-scanned-objects/*/*/scene.json"}

    def test_documents_are_not_dataset_files(self):
        paths = ["data/train.parquet", "dataset_metadata.json", "web/audits/1.json", "web/audits/2.json",
                 "data/rows.json"]
        files = dataset_files(paths, formats=("parquet", "json"),
                              documents=frozenset({"dataset_metadata.json", "web/*/#.json"}))
        assert files.files == ("data/rows.json", "data/train.parquet")
