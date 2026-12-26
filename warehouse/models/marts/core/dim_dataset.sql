-- Dimensió dels datasets de l'estrella de les versions: tota la mostra, amb l'autor, la
-- creació, l'elegibilitat, la llicència, els comptadors de la Fase 0 i els intervals
-- (k-means, `int_dataset_bins`). A l'estrella dels datasets, el dataset és el fet:
-- `fact_dataset` comparteix la clau (`dataset_key`) perquè l'Explorer els pugui lligar.
-- L'execució d'on surt és a `dim_run` (T-62). Té el membre `Unknown`.

with members as (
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
        bins.downloads_bin,
        bins.initial_size_bin,
        bins.final_size_bin,
        bins.initial_rows_bin,
        bins.final_rows_bin,
        bins.initial_columns_bin,
        bins.final_columns_bin,
        bins.n_versions_bin,
        bins.n_tabular_commits_bin
    from {{ ref('int_dataset_measures') }} as measures
    inner join {{ ref('int_dataset_bins') }} as bins
        on bins.dataset_id = measures.dataset_id
    union all
    select
        {{ unknown_key() }},
        'Unknown',
        'Unknown',
        null,
        false,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null,
        null
)

select
    dataset_key,
    dataset_id,
    owner,
    eligibility,
    is_eligible,
    eligibility_criterion,
    exclusion_reason,
    created_at,
    license,
    downloads,
    num_tags,
    num_branches,
    num_commits,
    num_tabular_commits,
    num_versions_found,
    num_data_files,
    tabular_file_share,
    downloads_bin,
    initial_size_bin,
    final_size_bin,
    initial_rows_bin,
    final_rows_bin,
    initial_columns_bin,
    final_columns_bin,
    n_versions_bin,
    n_tabular_commits_bin
from members
