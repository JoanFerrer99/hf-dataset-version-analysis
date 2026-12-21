"""
Casos FP/FN coneguts del motor antic (prompt del motor v2) i casos reals trobats
després (Census Income, execucions del pipeline), un test per cas. Les decisions
que en canvien l'expectativa (una transformació no genera també C530, cas 15; C100 fora
d'abast, cas 8; C530 sense target, cas 17) són a `docs/decisions_tfg.txt` (T-20). Els C5xx
només miren les files aparellades (casos 16, 25 i 36-41, T-43).
Els casos 11 i 13 (fallada de descàrrega, dos fitxers) són del pas 1 (trobar les taules):
`tests/test_diffengine_pairs.py`.
"""

import io
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from diffengine.config import DEFAULT_CONFIG
from diffengine.engine import diff_bytes


def csv_bytes(df: pd.DataFrame, **kw) -> bytes:
    return df.to_csv(index=False, **kw).encode()


def parquet_bytes(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    df.to_parquet(buf, index=False)
    return buf.getvalue()


def labels(old: bytes, new: bytes, old_ext=".csv", new_ext=".csv") -> set[tuple[str, str | None]]:
    """Etiquetes detectades: `(codi, subtipus)`."""
    result = diff_bytes(old, old_ext, new, new_ext)
    return {(c.code, c.subtype.split(":")[0] if c.subtype else None) for c in result.changes}


def codes(old: bytes, new: bytes, old_ext=".csv", new_ext=".csv") -> set[str]:
    return {code for code, _ in labels(old, new, old_ext, new_ext)}


@pytest.fixture
def base() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    n = 400
    age = rng.integers(18, 80, n)
    return pd.DataFrame({
        "id": np.arange(n),
        "age": age,
        "score": np.round(age * 0.8 + rng.normal(0, 8, n), 3),
        "sex": rng.choice(["Male", "Female"], n),
        "workclass": rng.choice(["Private", "Gov", "Self", "Unknown"], n),
        "label": rng.choice(["no", "yes"], n, p=[0.8, 0.2]),
    })


def test_01_rename_with_recode_is_rename_plus_relabel(base):
    new = base.rename(columns={"sex": "is_male"})
    new["is_male"] = new["is_male"].map({"Male": "yes", "Female": "no"})
    got = labels(csv_bytes(base), csv_bytes(new))
    assert ("C223", None) in got and ("C312", "relabel") in got
    assert not {"C221", "C222"} & {c for c, _ in got}


def test_02_rename_with_identical_content_is_only_c223(base):
    assert codes(csv_bytes(base), csv_bytes(base.rename(columns={"workclass": "employment"}))) == {"C223"}


def test_03_shuffled_and_added_rows(base):
    extra = base.head(5).assign(id=lambda d: d["id"] + 10_000, age=33)
    new = pd.concat([base.sample(frac=1, random_state=1), extra])
    assert {"C410", "C421"} <= codes(csv_bytes(base), csv_bytes(new))


def test_04_same_count_removed_and_added_rows(base):
    extra = base.head(10).assign(id=lambda d: d["id"] + 5_000, score=1.0)
    new = pd.concat([base.iloc[10:], extra])
    got = codes(csv_bytes(base), csv_bytes(new))
    assert {"C421", "C422"} <= got


def test_05_edited_cells_are_column_changes_not_row_changes(base):
    new = base.copy()
    new.loc[:4, "age"] = new.loc[:4, "age"] + 1
    got = labels(csv_bytes(base), csv_bytes(new))
    assert ("C322", "cell_edits") in got
    assert not {"C421", "C422"} & {c for c, _ in got}


def test_06_int_column_gaining_nans_is_only_c510(base):
    new = base.copy()
    new["age"] = new["age"].astype(float)
    new.loc[:2, "age"] = np.nan
    assert codes(csv_bytes(base), csv_bytes(new)) == {"C510"}


def test_07_resaved_with_other_quoting_and_line_endings_is_nothing(base):
    assert codes(csv_bytes(base), csv_bytes(base, quoting=1, lineterminator="\r\n")) == set()


def test_08_csv_to_parquet_is_nothing_because_c100_is_out_of_scope(base):
    assert codes(csv_bytes(base), parquet_bytes(base), ".csv", ".parquet") == set()


@pytest.mark.parametrize("old_token,new_token", [("?", ""), ("?", "NA"), ("", "null"), ("NA", "?")])
def test_09_changing_the_missing_value_symbol_is_not_a_change(base, old_token, new_token):
    """`?`, una cel·la buida, `NA`... són el mateix buit: canviar-ne el símbol no és cap canvi, ni de
    valors absents (C510) ni de tipus o valors (C311/C312/C321/C322), en categòriques i numèriques."""
    old = base.copy()
    old.loc[:5, "workclass"] = np.nan
    old.loc[10:15, "score"] = np.nan
    assert labels(csv_bytes(old, na_rep=old_token), csv_bytes(old, na_rep=new_token)) == set()


def test_10_stripped_whitespace_is_c312_representation(base):
    old = base.copy()
    old["workclass"] = " " + old["workclass"]
    assert labels(csv_bytes(old), csv_bytes(base)) == {("C312", "representation")}


def test_12_reorder_with_an_image_column_is_detected(base):
    old = base.copy()
    old["image"] = [{"bytes": bytes([i % 256, i // 256])} for i in range(len(old))]
    new = old.sample(frac=1, random_state=3).reset_index(drop=True)
    assert "C410" in codes(parquet_bytes(old), parquet_bytes(new), ".parquet", ".parquet")


def test_14_column_inserted_in_the_middle_is_c221_without_c210(base):
    new = base.copy()
    new.insert(2, "extra", np.random.default_rng(1).normal(size=len(base)).round(4))
    assert codes(csv_bytes(base), csv_bytes(new)) == {"C221"}


def test_14_swapped_columns_is_c210(base):
    new = base[["id", "sex", "age", "score", "workclass", "label"]]
    assert codes(csv_bytes(base), csv_bytes(new)) == {"C210"}


def test_15_standardized_feature_is_c322_without_c530(base):
    new = base.copy()
    new["score"] = ((new["score"] - new["score"].mean()) / new["score"].std()).round(6)
    got = labels(csv_bytes(base), csv_bytes(new))
    assert ("C322", "standardization") in got
    assert not {"C530", "C321"} & {c for c, _ in got}


def test_16_oversampled_minority_is_only_c421_duplicate(base):
    """T-43: duplicar la classe minoritària canvia la distribució de la taula, però les files que hi eren no
    canvien. És C421, sense C530 (abans de T-43, també C530)."""
    new = pd.concat([base, base[base["label"] == "yes"]], ignore_index=True)
    assert labels(csv_bytes(base), csv_bytes(new)) == {("C421", "duplicate_of_existing")}


def test_17_flipped_labels_for_a_subgroup(base):
    new = base.copy()
    mask = new["workclass"] == "Gov"
    new.loc[mask, "label"] = new.loc[mask, "label"].map({"yes": "no", "no": "yes"})
    got = codes(csv_bytes(base), csv_bytes(new))
    assert "C312" in got


def test_18_identical_content_has_status_and_no_codes(base):
    result = diff_bytes(csv_bytes(base), ".csv", csv_bytes(base), ".csv")
    assert result.status == "identical_content" and result.changes == []


def test_19_one_copy_of_a_duplicated_row_removed(base):
    old = pd.concat([base, base.iloc[[7]]], ignore_index=True)
    result = diff_bytes(csv_bytes(old), ".csv", csv_bytes(base), ".csv")
    c422 = [c for c in result.changes if c.code == "C422"]
    assert {c.code for c in result.changes} == {"C422"}
    assert [c.subtype for c in c422] == ["duplicate_removed"]


def test_20_new_categories_around_cardinality_threshold_is_not_a_type_change(base):
    rng = np.random.default_rng(2)
    old = base.copy()
    old["city"] = rng.choice([f"city_{i:02d}" for i in range(19)], len(old))
    new = old.copy()
    new.loc[[3, 9], "city"] = ["new_city_a", "new_city_b"]
    got = codes(csv_bytes(old), csv_bytes(new))
    assert not {"C311", "C321"} & got
    assert "C312" in got


def test_21_renumbered_row_index_is_not_a_key_nor_a_value_change():
    """LeRobot: `index` és la posició global del frame; inserir un episodi al mig el renumera."""
    rng = np.random.default_rng(1)

    def episode(ep):
        return pd.DataFrame({"episode_index": ep, "frame_index": np.arange(30),
                             "state": np.round(rng.normal(size=30), 4)})

    old = pd.concat([episode(e) for e in range(4)], ignore_index=True)
    new = pd.concat([old.iloc[:60], episode(9), old.iloc[60:]], ignore_index=True)
    old.insert(0, "index", np.arange(len(old)))
    new.insert(0, "index", np.arange(len(new)))
    got = labels(parquet_bytes(old), parquet_bytes(new), ".parquet", ".parquet")
    assert ("C421", "new") in got
    # Sense C322 (index renumerat), C410 ni C422 (files mal aparellades). L'episodi nou és
    # C421, i no C530 a `episode_index`: les files que hi eren no canvien (T-43).
    assert {c for c, _ in got} == {"C421"}


def _lerobot(episodes: list[int], lengths: list[int], seed: int) -> pd.DataFrame:
    """Taula tipus LeRobot: vectors opacs (`state`) i comptadors de posició."""
    rng = np.random.default_rng(seed)
    parts = []
    for ep, n in zip(episodes, lengths):
        parts.append(pd.DataFrame({
            "state": [rng.normal(size=3).round(4) for _ in range(n)],
            "timestamp": np.arange(n) / 10, "frame_index": np.arange(n), "episode_index": ep,
        }))
    df = pd.concat(parts, ignore_index=True)
    df["index"] = np.arange(len(df))
    return df


def test_22_episode_inserted_in_the_middle_renumbers_counters_but_rows_are_paired():
    """Cas real `stlee601/cube_pick1`: s'insereix un episodi i es renumeren `index` i `episode_index`."""
    old = _lerobot([0, 1, 2, 3], [40, 40, 40, 40], seed=0)
    inserted = _lerobot([0], [25], seed=9)
    new = pd.concat([old.iloc[:80], inserted, old.iloc[80:]], ignore_index=True)
    new["episode_index"] = np.repeat([0, 1, 2, 3, 4], [40, 40, 25, 40, 40])
    new["index"] = np.arange(len(new))
    got = labels(parquet_bytes(old), parquet_bytes(new), ".parquet", ".parquet")
    assert got == {("C421", "new"), ("C322", "renumbered")}


def test_23_re_recorded_table_is_not_paired_by_repeated_counters():
    """Cas real `nuoyihan/eval_lerobot-pick-red-pen`: mateixos comptadors, vectors nous."""
    old = _lerobot(list(range(6)), [50] * 6, seed=0)
    new = _lerobot(list(range(4)), [45] * 4, seed=1)
    got = labels(parquet_bytes(old), parquet_bytes(new), ".parquet", ".parquet")
    assert ("C422", "all_rows") in got and ("C421", "new") in got
    assert not {"C322", "C410"} & {c for c, _ in got}


def test_24_rename_on_another_sample_of_rows_is_c223():
    """Census D3: `fnlwgt` → `final_weight` en una altra mostra de files (part noves)."""
    rng = np.random.default_rng(3)

    def people(n):
        return pd.DataFrame({"age": rng.integers(18, 80, n), "sex": rng.choice(["Male", "Female"], n),
                             "fnlwgt": rng.integers(10_000, 30_000, n)})

    old = people(3000)
    new = pd.concat([old.sample(1500, random_state=1), people(700)], ignore_index=True)
    new = new.rename(columns={"fnlwgt": "final_weight"})
    got = labels(csv_bytes(old), csv_bytes(new))
    assert ("C223", None) in got
    assert not {"C221", "C222"} & {c for c, _ in got}


def test_25_null_rate_change_caused_only_by_removed_rows_is_only_c422(base):
    """T-43: eliminar les files amb buits és C422 `had_nulls`. A les files que queden no es buida ni s'omple cap
    cel·la: sense C5xx (abans de T-43, també C510 `rate`, seguint el paper, §4)."""
    old = base.copy()
    old.loc[old.index[::10], "workclass"] = None
    new = old.dropna(subset=["workclass"]).reset_index(drop=True)
    got = labels(csv_bytes(old), csv_bytes(new))
    assert ("C422", "had_nulls") in got
    assert not {"C510", "C520", "C530"} & {c for c, _ in got}


def test_26_label_encoding_is_a_type_change_and_a_recoding(base):
    """Paper §4 i Taula 1 (D3/D4): categòriques codificades com a enters → C311 + C312."""
    new = base.copy()
    new["workclass"] = new["workclass"].map({"Private": 0, "Gov": 1, "Self": 2, "Unknown": 3})
    got = labels(csv_bytes(base), csv_bytes(new))
    assert ("C311", "to_numeric") in got and ("C312", "recoded") in got


def test_27_numbers_written_as_text_are_not_a_recoding(base):
    """Un canvi de format ("1" → 1) no canvia els valors del domini: sense C312."""
    old = base.assign(level=(base["age"] % 4).astype(str))  # parquet: text "0".."3"
    new = old.assign(level=old["level"].astype(int))
    got = labels(parquet_bytes(old), parquet_bytes(new), ".parquet", ".parquet")
    assert ("C311", "to_numeric") in got
    assert "C312" not in {c for c, _ in got}


def test_28_removed_null_rows_matching_new_rows_are_not_a_reorder(base):
    """Census Income D7: s'eliminen les files amb un buit i s'afegeixen files noves al final. Si
    alguna fila nova coincideix amb una d'eliminada en tota la resta, la parella no és segura
    (la cel·la buida no ho confirma) i no és un canvi d'ordre."""
    # Sense cap columna clau, com a D7: les files s'aparellen per hash.
    old = base.drop(columns="id").assign(score=base["score"].round())
    old.loc[old.index[::10], "workclass"] = None
    removed = old[old["workclass"].isna()]
    reappears = removed.iloc[:3].assign(workclass="Private")
    new = pd.concat([old.dropna(subset=["workclass"]), reappears], ignore_index=True)
    # Com a D7, les categòriques passen a nombres: no serveixen per aparellar files.
    new["workclass"] = new["workclass"].map({"Private": 0, "Gov": 1, "Self": 2, "Unknown": 3})
    got = codes(csv_bytes(old), csv_bytes(new))
    assert "C410" not in got
    # Les files eliminades són C422, no C510 (T-43). Les tres que s'aparellen amb una fila nova no donen
    # C520: `workclass` canvia de tipus i les seves cel·les no es comparen.
    assert "C422" in got and not {"C510", "C520"} & got


def test_29_rows_removed_by_a_rule_are_c422_predicate(base):
    """Les files eliminades són les que compleixen una regla de dues condicions."""
    new = base[~((base["workclass"] == "Unknown") & (base["age"] >= 40))]
    assert ("C422", "predicate") in labels(csv_bytes(base), csv_bytes(new))


@pytest.mark.parametrize("rule, expected", [(True, "predicate"), (False, "unexplained")])
def test_30_removal_rule_on_a_sample_of_kept_rows(base, rule, expected):
    """Execució run_9 (qld-unclaimed-money, 2,5 M de files): la regla s'entrena amb una mostra de les files
    conservades, amb pes, i troba el mateix que amb la taula sencera, sense inventar-ne cap."""
    removed = (base["workclass"] == "Unknown") & (base["age"] >= 40) if rule else base.index % 9 == 4
    config = replace(DEFAULT_CONFIG, max_rule_rows=50)
    result = diff_bytes(csv_bytes(base), ".csv", csv_bytes(base[~removed]), ".csv", config)
    assert [c.subtype for c in result.changes if c.code == "C422"] == [expected]


def test_31_a_csv_per_year_that_adds_a_column_is_not_compared(tmp_path):
    """Reunió de seguiment (T-37 i T-44): un CSV per any és un sol dataset si tots tenen les mateixes columnes. Si
    l'any nou n'afegeix una, la versió no es compara (`MixedColumns`)."""
    import pytest

    from diffengine.engine import diff_tables
    from diffengine.load import MixedColumns, load_files

    rng = np.random.default_rng(0)

    def year(y, extra=False):
        df = pd.DataFrame({"id": range(y * 1000, y * 1000 + 60), "region": rng.choice(["N", "S", "E"], 60),
                           "sales": rng.integers(10, 99, 60)})
        if extra:
            df["channel"] = rng.choice(["web", "shop"], 60)
        path = tmp_path / f"sales_{y}.csv"
        df.to_csv(path, index=False)
        return str(path)

    old = [year(2019), year(2020)]
    result = diff_tables(load_files(old), load_files(old + [year(2021)]))
    assert {c.code for c in result.changes} == {"C421"}
    with pytest.raises(MixedColumns):
        load_files(old + [year(2022, extra=True)])


def test_32_decimal_comma_is_c323(base):
    """Taxonomia revisada (T-38): els mateixos valors escrits amb coma decimal són C323, no C322."""
    assert labels(csv_bytes(base), csv_bytes(base, sep=";", decimal=",")) == {("C323", "representation")}


def test_33_scientific_notation_is_c323_unless_the_values_change(base):
    old = csv_bytes(base)
    assert labels(old, csv_bytes(base, float_format="%.10e")) == {("C323", "representation")}
    got = labels(old, csv_bytes(base.assign(score=base["score"] * 2.5), float_format="%.10e"))
    assert ("C322", "factor") in got and "C323" not in {c for c, _ in got}


def test_34_columns_empty_on_every_paired_row_are_not_a_rename():
    """Col·laborador de MLEvol, P09 (PDL-Bench): s'eliminen `Pz` i `HM`, s'afegeixen `task_version` i
    `TASK FILES`, i a les files comunes totes quatre són buides. Buit contra buit no fa que siguin la mateixa
    columna: ni C223 ni C210."""
    def version(ids):
        return pd.DataFrame({"ID": [f"t{i:03d}" for i in ids], "SOURCE": [["web", "book"][i % 2] for i in ids],
                             "PROMPT": [f"prompt {i}" for i in ids]})

    old = version(range(60))
    old.insert(1, "Pz", np.where(np.arange(60) >= 40, "Y", None))  # les marques, en files que no continuen
    old.insert(2, "HM", None)
    new = version(list(range(33)) + list(range(100, 160)))
    filled = np.arange(len(new)) >= 40  # només les files noves tenen valor
    new["task_version"] = np.where(filled, [str(1 + i % 3) for i in range(len(new))], "")
    new["TASK FILES"] = np.where(filled, [f"tasks/{i}/files" for i in range(len(new))], "")
    result = diff_bytes(parquet_bytes(old), ".parquet", parquet_bytes(new), ".parquet")
    got = {(c.code, c.old_column or c.column) for c in result.changes if c.code in ("C210", "C221", "C222", "C223")}
    assert got == {("C222", "Pz"), ("C222", "HM"), ("C221", "task_version"), ("C221", "TASK FILES")}


def test_35_lerobot_rows_that_move_to_the_next_file_are_one_dataset(tmp_path):
    """Col·laborador de MLEvol, P20 (armnetbench, LeRobot): s'afegeixen episodis i, a partir d'un fitxer, les
    files passen al següent. Fitxer a fitxer sortien C410, C422 i C520 (llavors, correlacions) falsos; com un
    sol dataset (T-37), només hi ha files noves."""
    from diffengine.datafiles import dataset_files
    from diffengine.engine import diff_tables
    from diffengine.load import load_files

    rng = np.random.default_rng(0)

    def episode(e, n=40):
        last = np.arange(n) == n - 1
        return pd.DataFrame({"action": np.round(rng.normal(size=n), 4),
                             "observation.state": np.round(rng.normal(size=n), 4), "timestamp": np.arange(n) / 30,
                             "frame_index": np.arange(n), "episode_index": e, "next.reward": last.astype(float),
                             "next.done": last, "task_index": 0})

    def version(name, episodes):
        df = pd.concat(episodes, ignore_index=True)
        df.insert(0, "index", np.arange(len(df)))
        paths = ["meta/tasks.parquet"]
        for i, start in enumerate(range(0, len(df), 100)):  # fitxers de 100 files
            paths.append(f"data/chunk-000/file-{i:03d}.parquet")
            (tmp_path / name / "data" / "chunk-000").mkdir(parents=True, exist_ok=True)
            df.iloc[start:start + 100].to_parquet(tmp_path / name / paths[-1], index=False)
        (tmp_path / name / "meta").mkdir()
        pd.DataFrame({"task_index": [0], "task": ["pick"]}).to_parquet(tmp_path / name / paths[0], index=False)
        files = dataset_files(paths).files
        assert not any(f.startswith("meta/") for f in files)
        return load_files([str(tmp_path / name / f) for f in files])

    old_episodes = [episode(e) for e in range(10)]
    new_episodes = old_episodes[:3] + [episode(e) for e in range(10, 14)] + old_episodes[3:]
    result = diff_tables(version("a", old_episodes), version("b", new_episodes))
    got = {c.code for c in result.changes}
    assert "C421" in got and not {"C410", "C422", "C520", "C530"} & got


def _changes(old: bytes, new: bytes, config=DEFAULT_CONFIG) -> set[tuple[str, str | None, str | None]]:
    """Canvis detectats: `(codi, columna, subtipus sense el detall)`."""
    result = diff_bytes(old, ".csv", new, ".csv", config)
    return {(c.code, c.column, c.subtype.split(":")[0] if c.subtype else None) for c in result.changes}


def test_36_emptied_cells_are_c510_and_filled_cells_are_c520(base):
    """T-43 (Data Value): a les files aparellades, una cel·la que es buida és C510 (Add missing) i una que
    s'omple, C520 (Remove missing). No són canvis de valor (C312/C322) ni de distribució (C530)."""
    old, new = base.copy(), base.copy()
    old.loc[10:14, "workclass"] = None
    new.loc[:4, "score"] = np.nan
    assert _changes(csv_bytes(old), csv_bytes(new)) == {("C510", "score", "masking"),
                                                        ("C520", "workclass", "imputed")}


def test_37_a_column_can_gain_and_lose_missing_values_at_once(base):
    """T-43: per cel·les, una columna on unes cel·les es buiden i d'altres s'omplen té C510 i C520. Amb
    `missing_by_cell = False`, només compta el percentatge net de buits de les files aparellades."""
    old, new = base.copy(), base.copy()
    old.loc[10:12, "age"] = np.nan
    new.loc[:4, "age"] = np.nan
    old_csv, new_csv = csv_bytes(old), csv_bytes(new)
    assert {c for c, *_ in _changes(old_csv, new_csv)} == {"C510", "C520"}
    by_rate = replace(DEFAULT_CONFIG, missing_by_cell=False)
    assert _changes(old_csv, new_csv, by_rate) == {("C510", "age", "rate")}
    assert _changes(old_csv, csv_bytes(old), by_rate) == set()


def test_38_added_rows_with_missing_values_are_only_c421(base):
    """T-43: les files noves, encara que tinguin buits, són C421. Les que hi eren no canvien: sense C510."""
    extra = base.head(60).assign(id=lambda d: d["id"] + 10_000, workclass=None)
    got = labels(csv_bytes(base), csv_bytes(pd.concat([base, extra], ignore_index=True)))
    assert {c for c, _ in got} == {"C421"}


def test_39_c530_only_looks_at_cells_with_a_value_in_both_versions(base):
    """T-43: si es buiden les edats grans, la distribució de les edats que queden canvia, però és la
    conseqüència del C510. El C530 només mira les cel·les amb valor a totes dues versions, que no canvien."""
    new = base.copy()
    new["age"] = new["age"].where(new["age"] <= 60)
    assert _changes(csv_bytes(base), csv_bytes(new)) == {("C510", "age", "masking")}


def test_40_shuffled_values_change_the_correlation_not_the_distribution(base):
    """T-43: barrejar els valors d'una columna entre files no en canvia la distribució, però sí la relació
    amb les altres columnes: C530 `correlation` (abans de T-43, C520), a més dels valors editats (C322)."""
    old = base.assign(id=base["id"] + 1000)  # una clau que no és el número de fila
    new = old.assign(score=np.random.default_rng(5).permutation(old["score"].to_numpy()))
    got = _changes(csv_bytes(old), csv_bytes(new))
    assert ("C530", "age|score", "correlation") in got
    assert not {c for c in got if c[2] == "distribution"}


def test_41_without_paired_rows_the_whole_table_decides():
    """T-43: si cap fila no es pot aparellar, es mira la taula sencera. La proporció de buits de `x` puja (C510
    `rate`) i, per això, no s'hi busca C530; `y` canvia de distribució (C530)."""
    rng = np.random.default_rng(4)
    old = pd.DataFrame({"x": rng.normal(0, 1, 300).round(4), "y": rng.normal(0, 1, 300).round(4)})
    new = pd.DataFrame({"x": rng.normal(0, 1, 300).round(4), "y": rng.normal(2, 1, 300).round(4)})
    new.loc[new.index[::3], "x"] = np.nan
    got = _changes(csv_bytes(old), csv_bytes(new))
    assert {c for c in got if c[0].startswith("C5")} == {("C510", "x", "rate"), ("C530", "y", "distribution")}
    assert {"C421", "C422"} <= {c for c, *_ in got}


def test_42_a_file_that_repeats_the_others_does_not_hide_the_key(tmp_path):
    """PDL-Bench (T-41, T-44): un fitxer per categoria (algunes preguntes en diverses) i `overall`. Sense `overall`
    repetit, l'ID torna a ser la clau i no surt cap C422 `duplicate_removed`."""
    from diffengine.engine import diff_tables, match_columns_and_rows
    from diffengine.load import load_files

    def version(name, ids, categories, edited=()):
        rows = pd.DataFrame({"ID": [f"P{i:03d}" for i in ids],
                             "PROMPT": [f"Solve problem number {i} with all the steps written down" +
                                        (" (revised)" if i in edited else "") for i in ids],
                             "level": [i % 3 for i in ids]})
        folder = tmp_path / name
        folder.mkdir()
        paths = []
        for cat, members in categories.items():
            path = folder / f"benchmark_{cat}.csv"
            rows[rows["ID"].isin([f"P{i:03d}" for i in members])].to_csv(path, index=False)
            paths.append(str(path))
        path = folder / "benchmark_overall.csv"
        rows.to_csv(path, index=False)
        return sorted(paths + [str(path)])

    old = version("v1", range(60), {"algebra": range(0, 30), "geometry": range(20, 50)})
    new = version("v2", range(10, 70), {"algebra": range(10, 40), "geometry": range(40, 70)}, edited={15, 16})
    a, b = load_files(old), load_files(new)
    assert (a.n_rows, b.n_rows, len(a.dropped_files), len(b.dropped_files)) == (60, 60, 2, 2)
    _, rows = match_columns_and_rows(a, b, DEFAULT_CONFIG)
    assert (rows.method, rows.key_columns) == ("key", ["ID"])
    got = {(c.code, c.subtype) for c in diff_tables(a, b).changes}
    assert ("C422", "duplicate_removed") not in got and {"C421", "C422"} <= {code for code, _ in got}


def test_45_a_metadata_json_next_to_the_parquet_does_not_stop_the_comparison(tmp_path):
    """run_12, `sambodhan/misclassified_urgency_dataset` (T-45): cada versió té tres parquet i
    `dataset_metadata.json`, un objecte que pandas llegia com una taula de 3 files i 9 columnes. Les 5 comparacions
    eren `mixed_columns`; ara el JSON és un document i es comparen els parquet."""
    import json
    import os

    from diffengine.engine import diff_tables
    from diffengine.load import load_files

    def version(name, n):
        folder = tmp_path / name
        (folder / "data").mkdir(parents=True)
        paths = []
        for split, share in (("eval", 0.1), ("test", 0.1), ("train", 0.8)):
            k = int(n * share)
            rows = pd.DataFrame({"grievance": [f"{split} grievance number {i}" for i in range(k)],
                                 "label": [i % 3 for i in range(k)]})
            path = folder / "data" / f"{split}-00000-of-00001.parquet"
            rows.to_parquet(path, index=False)
            paths.append(str(path))
        meta = {"dataset_name": "sambodhan/misclassified_urgency_dataset", "version_tag": name, "num_samples": n,
                "splits": {"train": int(n * 0.8), "eval": int(n * 0.1), "test": int(n * 0.1)}, "author": "mr-kush"}
        path = folder / "dataset_metadata.json"
        path.write_text(json.dumps(meta, indent=4))
        return paths + [str(path)]

    a, b = load_files(version("v20251028_013035", 1000)), load_files(version("v20251030_115250", 200))
    assert (a.n_rows, b.n_rows) == (1000, 200) and list(a.values.columns) == ["grievance", "label"]
    assert [os.path.basename(p) for p in a.dropped_files + b.dropped_files] == ["dataset_metadata.json"] * 2
    assert "C422" in {c.code for c in diff_tables(a, b).changes}


@pytest.mark.parametrize("extreme", [np.inf, 1e39])
def test_46_removal_rule_with_a_value_too_large_for_float32(base, extreme):
    old = base.assign(score=base["score"].astype(float))
    old.loc[old.index[5], "score"] = extreme
    new = old[~((old["workclass"] == "Unknown") & (old["age"] >= 40))]
    assert ("C422", "predicate") in labels(parquet_bytes(old), parquet_bytes(new), ".parquet", ".parquet")
