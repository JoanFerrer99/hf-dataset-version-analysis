-- Una fila per dataset de la mostra (eligibility_report.csv), amb les mesures
-- de fact_dataset. `license` són les llicències que declara, ordenades i
-- separades per comes (`dim_license`). `eligibility`: `Si` (elegible), `Restringit` (403) o
-- `NoElegible` (la resta, també els que van fallar). `exclusion_reason`: el
-- filtre de la Fase 0 on s'atura (`eligibility_outcome`), `eligible`,
-- `restricted` o `error`. `num_versions_found` són les versions que troba la
-- Fase 0, abans del límit; `n_versions`, les que es comparen (Fase 1). Les mesures que surten de
-- les versions (versions, mida, fitxers, files i columnes, inicials i finals)
-- només es tenen per als elegibles; la mida i els fitxers són els de les dades
-- (els fitxers del dataset). El report posa un 0 als recomptes que no s'han llegit; aquí queden buits
-- (T-79): un repositori llegit té com a mínim una branca, i els commits tabulars surten del clon, que
-- només es fa als datasets que passen els tres primers filtres.

with report as (
    select
        dataset_id,
        split_part(dataset_id, '/', 1) as owner,
        case
            when is_eligible then 'Si'
            when status = 'access_restricted' then 'Restringit'
            else 'NoElegible'
        end as eligibility,
        case when is_eligible then eligibility_outcome end as eligibility_criterion,
        case
            when is_eligible then 'eligible'
            when status = 'access_restricted' then 'restricted'
            when status = 'error' then 'error'
            else eligibility_outcome
        end as exclusion_reason,
        created_at,
        -- un dataset pot declarar més d'una llicència (`cc-by-4.0,mit`): sempre en el mateix ordre
        nullif(array_to_string(list_sort(list_distinct(
            list_filter(list_transform(string_split(license, ','), l -> trim(l)), l -> l <> ''))), ','), '')
            as license,
        downloads,
        case when num_branches > 0 then num_tags end as num_tags,
        nullif(num_branches, 0) as num_branches,
        num_commits,
        case
            when is_eligible or eligibility_outcome in ('no_tabular_commits', 'no_tabular_change')
                then num_tabular_commits
        end as num_tabular_commits,
        num_versions as num_versions_found,
        num_data_files,
        tabular_file_share,
        run_id,
        snapshot_date
    from {{ ref('int_eligibility_report') }}
),

versions as (
    select
        dataset_id,
        count(*) as n_versions,
        arg_min_null(data_size_bytes, version_order) as initial_size_bytes,
        arg_max_null(data_size_bytes, version_order) as final_size_bytes,
        arg_min_null(n_data_files, version_order) as initial_n_files,
        arg_max_null(n_data_files, version_order) as final_n_files,
        arg_min_null(n_rows, version_order) as initial_n_rows,
        arg_max_null(n_rows, version_order) as final_n_rows,
        arg_min_null(n_columns, version_order) as initial_n_columns,
        arg_max_null(n_columns, version_order) as final_n_columns
    from {{ ref('int_version_measures') }}
    group by dataset_id
)

select
    report.*,
    versions.n_versions,
    versions.initial_size_bytes,
    versions.final_size_bytes,
    versions.initial_n_files,
    versions.final_n_files,
    versions.initial_n_rows,
    versions.final_n_rows,
    versions.initial_n_columns,
    versions.final_n_columns
from report
left join versions
    on versions.dataset_id = report.dataset_id
