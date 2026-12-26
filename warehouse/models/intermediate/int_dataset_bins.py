"""
Intervals de les mesures dels datasets, per discretització amb k-means (un
model Python de dbt).

Cada mesura es divideix en 3 clústers (`KMeans` de scikit-learn sobre
`log1p` del valor, perquè les distribucions són molt asimètriques) i cada
clúster rep una etiqueta per l'ordre del seu centre: `Few/Medium/Many` per a
les descàrregues i `Low/Medium/High` per a la resta. Si hi ha menys de 3
valors diferents, hi ha menys clústers (`Low/High`, o `Medium` si n'hi ha
un). Els valors buits no tenen interval.

- Descàrregues: sobre tota la mostra.
- La resta (mida, files i columnes de la primera versió, versions i commits
  tabulars): sobre els elegibles, els únics que tenen versions.
- Mida, files i columnes de l'última versió: els clústers de la primera, perquè
  passar de `Low` a `Medium` vulgui dir que el dataset ha crescut (T-78).
"""

import numpy as np
import pandas as pd

DOWNLOADS = ("Few", "Medium", "Many")
LEVELS = ("Low", "Medium", "High")

# columna d'origen -> (columna de l'interval, etiquetes, només els elegibles)
BINS = {
    "downloads": ("downloads_bin", DOWNLOADS, False),
    "initial_size_bytes": ("initial_size_bin", LEVELS, True),
    "initial_n_rows": ("initial_rows_bin", LEVELS, True),
    "initial_n_columns": ("initial_columns_bin", LEVELS, True),
    "n_versions": ("n_versions_bin", LEVELS, True),
    "num_tabular_commits": ("n_tabular_commits_bin", LEVELS, True),
}
# mesura de l'última versió -> (columna de l'interval, mesura de la primera, que en dona els clústers)
LAST_BINS = {
    "final_size_bytes": ("final_size_bin", "initial_size_bytes"),
    "final_n_rows": ("final_rows_bin", "initial_n_rows"),
    "final_n_columns": ("final_columns_bin", "initial_n_columns"),
}


def kmeans_bins(values: pd.Series, labels: tuple[str, str, str], assign: pd.Series | None = None) -> pd.Series:
    """
    Discretitza una mesura amb k-means.

    :param values: la mesura d'on surten els clústers (pot tenir buits).
    :param labels: les etiquetes dels 3 clústers, de menys a més.
    :param assign: els valors que s'etiqueten amb aquests clústers; per defecte, els mateixos.
    :return: l'etiqueta de cada valor, o `None` si és buit.
    """
    from sklearn.cluster import KMeans

    target = (values if assign is None else assign).dropna().astype(float)
    out = pd.Series([None] * len(values), index=values.index, dtype=object)
    # Ordenats: el resultat de k-means depèn de l'ordre de les files, i DuckDB no en garanteix cap (T-71).
    present = values.dropna().astype(float).sort_values()
    k = min(3, present.nunique())
    if k == 0:
        return out
    if k == 1:
        out[target.index] = labels[1]
        return out

    def scale(measure: pd.Series) -> np.ndarray:
        return np.log1p(measure.clip(lower=0)).to_numpy().reshape(-1, 1)

    model = KMeans(n_clusters=k, n_init=10, random_state=0).fit(scale(present))
    rank = np.argsort(np.argsort(model.cluster_centers_.ravel()))
    names = labels if k == 3 else (labels[0], labels[2])
    if len(target):
        out[target.index] = [names[rank[c]] for c in model.predict(scale(target))]
    return out


def model(dbt, session):
    dbt.config(materialized="table")
    measures = dbt.ref("int_dataset_measures").df()
    eligible = measures["eligibility"] == "Si"
    bins = measures[["dataset_id"]].copy()
    for column, (name, labels, only_eligible) in BINS.items():
        values = measures[column].where(eligible) if only_eligible else measures[column]
        bins[name] = kmeans_bins(values, labels).astype("string")  # text també si tot és buit
    for column, (name, first) in LAST_BINS.items():
        bins[name] = kmeans_bins(measures[first].where(eligible), LEVELS,
                                 assign=measures[column].where(eligible)).astype("string")
    return bins
