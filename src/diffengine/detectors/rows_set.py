"""
C4xx, canvis en el conjunt de files: ordre (C410), files afegides (C421) i
eliminades (C422).

Les files ja les ha aparellat `rows.align_rows`. L'ordre es jutja només amb
les parelles segures. Per a les files eliminades es busca què tenen en comú
(totes, les que tenien nuls, valors extrems o una regla senzilla), i per a
les afegides, si són còpies de files que ja hi eren.
"""

from functools import reduce

import numpy as np
import pandas as pd

from diffengine.detectors.common import Context, change
from diffengine.load import NULL_TOKEN, NUMERIC, OPAQUE, TEXT, Table
from diffengine.output import Change
from diffengine.rows import cell_tokens


def detect_order(ctx: Context) -> list[Change]:
    """
    Canvi d'ordre de les files (C410): les parelles segures, ordenades per la
    posició antiga, ja no van en ordre creixent de posició nova. Si la versió
    nova està ordenada per una columna, el subtipus és `sorted_by:<columna>`.

    :param ctx: context de la comparació: les dues taules, els aparellaments i els llindars.
    :return: zero o un canvi.
    """
    pairs = ctx.rows.certain_pairs
    if len(pairs) < 2:
        return []
    order = pairs[np.argsort(pairs[:, 0], kind="stable")]
    seq = order[:, 1]
    if np.all(np.diff(seq) > 0):
        return []
    new_sorted = _sorted_by(ctx.new, [m.new for m in ctx.cols.matches])
    old_sorted = _sorted_by(ctx.old, [m.old for m in ctx.cols.matches if m.new == new_sorted]) if new_sorted else None
    subtype = f"sorted_by:{new_sorted}" if new_sorted and not old_sorted else None
    return [change("C410", subtype=subtype)]


def _sorted_by(table: Table, columns: list[str]) -> str | None:
    """
    Busca una columna per la qual la taula estigui ordenada.

    :param table: la taula.
    :param columns: columnes candidates.
    :return: el nom de la primera columna ordenada, o `None`.
    """
    for c in columns:
        s = table.values[c].dropna()
        if len(s) > 2 and s.nunique() > 2 and (s.is_monotonic_increasing or s.is_monotonic_decreasing):
            return c
    return None


def detect_rows(ctx: Context) -> list[Change]:
    """
    Files afegides (C421) i eliminades (C422): les que no tenen parella. Les
    afegides poden ser còpies d'una fila que ja hi era (`duplicate_of_existing`)
    o noves (`new`). De les eliminades es busca què tenen en comú.

    :param ctx: context de la comparació: les dues taules, els aparellaments i els llindars.
    :return: els canvis trobats.
    """
    out = []
    old_rows = _row_tokens(ctx.old, [m.old for m in ctx.cols.matches])
    new_rows = _row_tokens(ctx.new, [m.new for m in ctx.cols.matches])

    added = ctx.rows.unmatched_new
    if len(added):
        # Amb text, `np.isin` compara cada fila amb totes (cost quadràtic); `isin` de pandas fa servir un hash.
        is_copy = pd.Series(new_rows[added]).isin(old_rows).to_numpy()
        for flag, subtype in ((True, "duplicate_of_existing"), (False, "new")):
            n = int(np.sum(is_copy == flag))
            if n:
                out.append(change("C421", subtype=subtype))

    removed = ctx.rows.unmatched_old
    if len(removed):
        is_copy = pd.Series(old_rows[removed]).isin(new_rows).to_numpy()
        if is_copy.any():
            n = int(is_copy.sum())
            out.append(change("C422", subtype="duplicate_removed"))
        rest = removed[~is_copy]
        if len(rest):
            kept = np.setdiff1d(np.arange(ctx.old.n_rows), removed)
            subtype = _why_removed(ctx, rest, kept)
            out.append(change("C422", subtype=subtype))
    return out


def _row_tokens(table: Table, columns: list[str]) -> np.ndarray:
    """
    Cada fila com un sol text, unint els valors de les columnes, per reconèixer
    files idèntiques.

    :param table: la taula.
    :param columns: columnes a unir.
    :return: un text per fila.
    """
    if not columns:
        return np.array([""] * table.n_rows, dtype=object)
    return reduce(lambda a, b: a + "\x1f" + b, (cell_tokens(table, c) for c in columns)).to_numpy()


def _why_removed(ctx: Context, removed: np.ndarray, kept: np.ndarray) -> str:
    """
    Què tenen en comú les files eliminades: totes (`all_rows`), les que tenien
    algun buit (`had_nulls`), valors extrems d'una columna (`outlier`) o una regla
    senzilla (`predicate`). Si no es troba res, `unexplained`.

    :param ctx: context de la comparació: les dues taules, els aparellaments i els llindars.
    :param removed: posicions de les files eliminades.
    :param kept: posicions de les files que es conserven.
    :return: el subtipus.
    """
    cfg, old = ctx.config, ctx.old
    cols = [m.old for m in ctx.cols.matches if old.columns[m.old].kind != OPAQUE]
    if not len(kept):
        return "all_rows"
    if not len(removed) or not cols:
        return "unexplained"
    nulls = old.values[cols].isna().any(axis=1).to_numpy()
    if nulls[removed].mean() >= cfg.row_subtype_min_validity and nulls[kept].mean() <= 1 - cfg.row_subtype_min_validity:
        return "had_nulls"
    for c in cols:
        if old.columns[c].kind != NUMERIC or c in ctx.identifiers:
            continue
        x = old.values[c].to_numpy(float)
        sd = np.nanstd(x)
        if not sd:
            continue
        z = np.abs((x - np.nanmean(x)) / sd)
        if np.nanmean(z[removed] > 2.5) >= cfg.row_subtype_min_validity and np.nanmean(z[kept] > 2.5) <= 0.01:
            return "outlier"
    if len(removed) >= 5:
        if _has_removal_rule(ctx, cols, removed, kept):
            return "predicate"
    return "unexplained"


def _has_removal_rule(ctx: Context, cols: list[str], removed: np.ndarray, kept: np.ndarray) -> bool:
    """
    Entrena un arbre de decisió de profunditat 2 que separi les files eliminades
    de les conservades. Si l'encerta gairebé sempre, la regla explica l'eliminació.
    Amb més de `max_rule_rows` files conservades, s'entrena amb una mostra
    d'aquestes, i cada fila de la mostra pesa per les que representa. L'arbre
    treballa en `float32`: els infinits i els valors més grans es limiten al
    màxim de `float32`.

    :param ctx: context de la comparació: les dues taules, els aparellaments i els llindars.
    :param cols: columnes que pot fer servir la regla.
    :param removed: posicions de les files eliminades.
    :param kept: posicions de les files que es conserven.
    :return: `True` si hi ha una regla prou bona.
    """
    from sklearn.tree import DecisionTreeClassifier

    sample = kept
    if len(kept) > ctx.config.max_rule_rows:
        sample = np.sort(np.random.default_rng(0).choice(kept, ctx.config.max_rule_rows, replace=False))
    idx = np.concatenate([removed, sample])
    y = np.r_[np.ones(len(removed), dtype=int), np.zeros(len(sample), dtype=int)]
    weight = np.where(y == 1, 1.0, len(kept) / len(sample))

    df = ctx.old.values[cols]
    limit = float(np.finfo(np.float32).max)
    feats = []
    for c in cols:
        if ctx.old.columns[c].kind == NUMERIC:
            x = df[c].astype(float).clip(-limit, limit)
            feats.append(x.iloc[idx].fillna(x.median()).rename(c))
        elif ctx.old.columns[c].kind != TEXT:
            # Un predicat només pot fer servir valors de les files eliminades: els 20 més freqüents.
            values = df[c].iloc[idx].fillna(NULL_TOKEN)
            for v in values.iloc[:len(removed)].value_counts().index[:20]:
                feats.append((values == v).astype(int).rename(f"{c}={v}"))
    if not feats:
        return False
    X = pd.concat(feats, axis=1)
    tree = DecisionTreeClassifier(max_depth=2, random_state=0).fit(X, y, sample_weight=weight)
    pred = tree.predict(X)
    tp = np.sum((pred == 1) & (y == 1))
    precision = tp / max(np.sum(weight[pred == 1]), 1)
    recall = tp / max(len(removed), 1)
    return min(precision, recall) >= ctx.config.row_subtype_min_validity
