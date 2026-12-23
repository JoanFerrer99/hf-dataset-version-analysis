"""Tests dels intervals k-means del magatzem (`warehouse/models/intermediate/int_dataset_bands.py`)."""

import importlib.util
import os

import numpy as np
import pandas as pd

PATH = os.path.join(os.path.dirname(__file__), "..", "warehouse", "models", "intermediate", "int_dataset_bands.py")
spec = importlib.util.spec_from_file_location("int_dataset_bands", PATH)
bands = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bands)


def test_three_clusters_are_named_by_the_order_of_their_centres():
    values = pd.Series([1, 2, 3, 1000, 1200, 1100, 10**6, 2 * 10**6])
    out = bands.kmeans_bands(values, bands.DOWNLOADS)
    assert out.tolist() == ["Few"] * 3 + ["Medium"] * 3 + ["Many"] * 2


def test_empty_values_have_no_band():
    out = bands.kmeans_bands(pd.Series([None, 5, None, 500, 50_000]), bands.LEVELS)
    assert out.isna().tolist() == [True, False, True, False, False]
    assert out.dropna().tolist() == ["Low", "Medium", "High"]


def test_fewer_distinct_values_give_fewer_clusters():
    assert bands.kmeans_bands(pd.Series([3, 3, 3]), bands.LEVELS).tolist() == ["Medium"] * 3
    assert bands.kmeans_bands(pd.Series([1, 1, 900]), bands.LEVELS).tolist() == ["Low", "Low", "High"]
    assert bands.kmeans_bands(pd.Series([None, None], dtype=float), bands.LEVELS).isna().all()


def test_the_bands_do_not_depend_on_the_order_of_the_rows():
    # molts valors petits i una cua llarga, com les descàrregues: diversos òptims gairebé iguals (T-71)
    values = pd.Series(np.floor(np.random.default_rng(0).lognormal(2.5, 2, 5000)))
    expected = bands.kmeans_bands(values, bands.DOWNLOADS)
    for seed in range(5):
        found = bands.kmeans_bands(values.sample(frac=1, random_state=seed), bands.DOWNLOADS)
        pd.testing.assert_series_equal(found.sort_index(), expected)
