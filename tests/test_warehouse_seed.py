"""
La seed de la taxonomia del magatzem (`warehouse/seeds/taxonomy.csv`, v0.2) ha
de tenir els 15 codis del motor (`diffengine.output`) i els 7 de metadades i
emmagatzematge, que venen d'una altra font (T-48), amb la jerarquia de la v0.2
(T-63): dimensió i categories de nivell 1, 2 i 3.
"""

import os

import pandas as pd

from diffengine.output import CODE_DESCRIPTIONS, TABULAR_CODES

SEED = os.path.join(os.path.dirname(__file__), "..", "warehouse", "seeds", "taxonomy.csv")


METADATA_CODES = ("C000", "C100", "C610", "C621", "C622", "C710", "C720")
DIMENSIONS = {"C0": "Related Information", "C1": "Related Information", "C2": "Schema", "C3": "Schema",
              "C4": "Instances", "C5": "Instances", "C6": "Storage", "C7": "Storage"}


def _seed() -> pd.DataFrame:
    return pd.read_csv(SEED)


def test_seed_has_the_tabular_codes_and_then_the_metadata_ones():
    assert tuple(_seed()["code"]) == TABULAR_CODES + METADATA_CODES


def test_each_code_is_under_the_dimension_and_categories_of_its_digits():
    seed = _seed()
    assert (seed["dimension"] == seed["code"].str[:2].map(DIMENSIONS)).all()
    assert (seed["level_1_code"] == seed["code"].str[:2] + "00").all()
    assert (seed["level_3_code"] == seed["code"]).all()
    # El nivell 2 és el grup de dues xifres (C220) o, a les branques curtes, el mateix codi (C210, C510).
    assert seed.apply(lambda r: r["level_2_code"] in (r["code"][:3] + "0", r["code"]), axis=1).all()
    assert seed["dimension"].nunique() == 4 and seed["level_1_code"].nunique() == 8


def test_each_category_has_one_name():
    seed = _seed()
    for level in ("level_1", "level_2", "level_3"):
        assert (seed.groupby(f"{level}_code")[level].nunique() == 1).all(), level


def test_every_code_has_an_english_name():
    assert _seed()[["name_en", "level_1", "level_2", "level_3"]].notna().all(axis=None)


def test_every_code_of_the_engine_has_a_name_in_the_seed():
    assert set(_seed()["code"]) == set(CODE_DESCRIPTIONS) | set(METADATA_CODES)
