"""Tests dels intervals k-means del magatzem (`warehouse/models/intermediate/int_dataset_bins.py`)."""

import importlib.util
import os

import numpy as np
import pandas as pd

PATH = os.path.join(os.path.dirname(__file__), "..", "warehouse", "models", "intermediate", "int_dataset_bins.py")
spec = importlib.util.spec_from_file_location("int_dataset_bins", PATH)
bins = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bins)


def test_three_clusters_are_named_by_the_order_of_their_centres():
    values = pd.Series([1, 2, 3, 1000, 1200, 1100, 10**6, 2 * 10**6])
    out = bins.kmeans_bins(values, bins.DOWNLOADS)
    assert out.tolist() == ["Few"] * 3 + ["Medium"] * 3 + ["Many"] * 2


def test_empty_values_have_no_bin():
    out = bins.kmeans_bins(pd.Series([None, 5, None, 500, 50_000]), bins.LEVELS)
    assert out.isna().tolist() == [True, False, True, False, False]
    assert out.dropna().tolist() == ["Low", "Medium", "High"]


def test_fewer_distinct_values_give_fewer_clusters():
    assert bins.kmeans_bins(pd.Series([3, 3, 3]), bins.LEVELS).tolist() == ["Medium"] * 3
    assert bins.kmeans_bins(pd.Series([1, 1, 900]), bins.LEVELS).tolist() == ["Low", "Low", "High"]
    assert bins.kmeans_bins(pd.Series([None, None], dtype=float), bins.LEVELS).isna().all()


def test_the_bands_do_not_depend_on_the_order_of_the_rows():
    # molts valors petits i una cua llarga, com les descàrregues: diversos òptims gairebé iguals (T-71)
    values = pd.Series(np.floor(np.random.default_rng(0).lognormal(2.5, 2, 5000)))
    expected = bins.kmeans_bins(values, bins.DOWNLOADS)
    for seed in range(5):
        found = bins.kmeans_bins(values.sample(frac=1, random_state=seed), bins.DOWNLOADS)
        pd.testing.assert_series_equal(found.sort_index(), expected)
