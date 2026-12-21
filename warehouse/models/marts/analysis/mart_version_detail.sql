-- Els identificadors de cada versió de `fact_version`, fora de l'estrella (T-62): el
-- dataset, el commit, l'etiqueta (p.e. `v1.0` o `session-3`), el número dins del
-- dataset (1, 2...), la data exacta del commit i l'execució. Els fa servir l'Explorer
-- (l'enllaç al commit) i els marts que lliguen una versió amb change_classification.csv.

with versions as (
    select
        dataset_id,
        commit_sha,
        version_label,
        version_order,
        commit_date,
        run_id
    from {{ ref('int_version_measures') }}
)

select
    {{ surrogate_key(['dataset_id', 'commit_sha']) }} as version_key,
    dataset_id,
    commit_sha,
    version_label,
    version_order,
    commit_date,
    run_id
from versions
