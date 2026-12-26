-- Fet dels datasets (Star_Dataset). Gra: un dataset de la mostra. `dataset_key`
-- identifica la fila (és la mateixa clau que `dim_dataset`, de l'altra estrella, per
-- a l'Explorer); la resta són claus foranes, mai buides (cada dimensió té el membre
-- `Unknown`), i mesures. Les mesures de les versions (versions, mida, fitxers, files i
-- columnes, inicials i finals) només es tenen per als elegibles.

select
    {{ surrogate_key(['measures.dataset_id']) }} as dataset_key,
    {{ dimension_key(['measures.owner']) }} as owner_key,
    {{ time_key('measures.created_at') }} as creation_time_key,
    {{ dimension_key(['measures.eligibility', 'measures.eligibility_criterion', 'measures.exclusion_reason']) }}
        as eligibility_key,
    {{ dimension_key(['measures.license']) }} as license_key,
    {{ dimension_key(['bins.downloads_bin', 'bins.initial_size_bin', 'bins.final_size_bin',
                      'bins.initial_rows_bin', 'bins.final_rows_bin', 'bins.initial_columns_bin',
                      'bins.final_columns_bin', 'bins.n_versions_bin', 'bins.n_tabular_commits_bin']) }}
        as dataset_profile_key,
    {{ dimension_key(['measures.run_id']) }} as run_key,
    measures.num_tags,
    measures.num_branches,
    measures.num_commits,
    measures.num_tabular_commits,
    measures.num_versions_found,
    measures.n_versions,
    measures.initial_size_bytes,
    measures.final_size_bytes,
    measures.initial_n_files,
    measures.final_n_files,
    measures.initial_n_columns,
    measures.final_n_columns,
    measures.initial_n_rows,
    measures.final_n_rows
from {{ ref('int_dataset_measures') }} as measures
inner join {{ ref('int_dataset_bins') }} as bins
    on bins.dataset_id = measures.dataset_id
