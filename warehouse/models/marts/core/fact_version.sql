-- Fet de les versions (Star_Versions). Gra: una versió d'un dataset elegible
-- (un tag, o el commit més recent d'una sessió). Només claus foranes, mai buides
-- (cada dimensió té el membre `Unknown`), i mesures. Les diferències respecte a la
-- versió anterior i l'estat de la comparació són a `dim_differences`; el dataset, el
-- commit, l'etiqueta i el número de la versió, fora de l'estrella, a
-- `mart_version_detail` (T-62).

select
    {{ surrogate_key(['versions.dataset_id', 'versions.commit_sha']) }} as version_key,
    {{ dimension_key(['versions.dataset_id']) }} as dataset_key,
    {{ dimension_key(['versions.run_id']) }} as run_key,
    {{ dimension_key(['versions.differences', 'versions.comparison_status', 'versions.code_origins']) }}
        as differences_key,
    {{ time_key('versions.commit_date') }} as commit_time_key,
    {{ dimension_key(['versions.version_kind']) }} as version_kind_key,
    {{ dimension_key(['versions.version_position']) }} as version_position_key,
    versions.conception_days,
    versions.lifespan_days,
    versions.metadata_size_bytes,
    versions.data_size_bytes,
    versions.n_metadata_files,
    versions.n_data_files,
    versions.session_commit_count,
    versions.n_rows,
    versions.n_columns
from {{ ref('int_version_measures') }} as versions
