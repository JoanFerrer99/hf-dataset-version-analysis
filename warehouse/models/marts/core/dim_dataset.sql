-- Dimensió dels datasets: tota la mostra. A fact_version (que només té els
-- elegibles) porta l'autor, la creació, l'elegibilitat, la llicència i els
-- intervals (k-means, `int_dataset_bands`). `run_id` és l'execució d'on surt el
-- dataset (T-49) i `snapshot_date`, el dia d'aquesta execució: el de `downloads`.

select
    {{ surrogate_key(['measures.dataset_id']) }} as dataset_key,
    measures.dataset_id,
    measures.owner,
    measures.eligibility,
    measures.eligibility = 'Si' as is_eligible,
    measures.eligibility_criterion,
    measures.exclusion_reason,
    measures.created_at,
    measures.license,
    measures.downloads,
    measures.num_tags,
    measures.num_branches,
    measures.num_commits,
    measures.num_tabular_commits,
    measures.num_versions_found,
    measures.num_data_files,
    measures.tabular_file_share,
    bands.downloads_band,
    bands.initial_size_band,
    bands.initial_rows_band,
    bands.initial_columns_band,
    bands.n_versions_band,
    bands.n_tabular_commits_band,
    measures.run_id,
    measures.snapshot_date
from {{ ref('int_dataset_measures') }} as measures
inner join {{ ref('int_dataset_bands') }} as bands
    on bands.dataset_id = measures.dataset_id
