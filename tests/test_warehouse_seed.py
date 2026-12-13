"""
La seed de la taxonomia del magatzem (`warehouse/seeds/taxonomy.csv`) ha de
tenir els 15 codis del motor (`diffengine.output`) i els 7 de metadades i
emmagatzematge, que venen d'una altra font (T-48).
"""

import os

import pandas as pd

from diffengine.output import CODE_DESCRIPTIONS, TABULAR_CODES

SEED = os.path.join(os.path.dirname(__file__), "..", "warehouse", "seeds", "taxonomy.csv")


METADATA_CODES = ("C000", "C100", "C610", "C621", "C622", "C710", "C720")


def _seed() -> pd.DataFrame:
    return pd.read_csv(SEED)


def test_seed_has_the_tabular_codes_and_then_the_metadata_ones():
    assert tuple(_seed()["code"]) == TABULAR_CODES + METADATA_CODES


def test_levels_follow_the_digits_of_the_code():
    seed = _seed()
    # Mateixa primera xifra -> mateix level_1; mateixes dues xifres -> mateix level_2.
    assert (seed.groupby(seed["code"].str[:2])["level_1"].nunique() == 1).all()
    assert (seed.groupby(seed["code"].str[:3])["level_2"].nunique() == 1).all()
    assert seed["level_1"].nunique() == seed["perspective"].nunique() == 6


def test_every_code_has_an_english_name():
    assert _seed()[["name_en", "level_2_en"]].notna().all(axis=None)


def test_every_code_of_the_engine_has_a_name_in_the_seed():
    assert set(_seed()["code"]) == set(CODE_DESCRIPTIONS) | set(METADATA_CODES)
