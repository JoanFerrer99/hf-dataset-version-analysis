-- Dimensió dels datasets de l'estrella de les versions: tota la mostra, amb l'autor, la
-- creació, l'elegibilitat, la llicència, els comptadors de la Fase 0 i els intervals
-- (k-means, `int_dataset_bands`). A l'estrella dels datasets, el dataset és el fet:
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
        bands.downloads_band,
        bands.initial_size_band,
        bands.initial_rows_band,
        bands.initial_columns_band,
        bands.n_versions_band,
        bands.n_tabular_commits_band
    from {{ ref('int_dataset_measures') }} as measures
    inner join {{ ref('int_dataset_bands') }} as bands
        on bands.dataset_id = measures.dataset_id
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
    downloads_band,
    initial_size_band,
    initial_rows_band,
    initial_columns_band,
    n_versions_band,
    n_tabular_commits_band
from members
