-- Els marts plans de la interfície (T-70) tenen les mateixes files que les
-- estrelles: ni una de més, ni una de menys, i amb les mateixes mesures. Dona
-- les files que només són a un dels dos costats.

with version_stars as (
    select version_key, n_rows, n_columns, data_size_bytes, metadata_size_bytes, n_data_files, n_metadata_files,
           session_commit_count, conception_days, lifespan_days
    from {{ ref('fact_version') }}
),

version_marts as (
    select version_key, n_rows, n_columns, data_size_bytes, metadata_size_bytes, n_data_files, n_metadata_files,
           session_commit_count, conception_days, lifespan_days
    from {{ ref('mart_star_versions') }}
),

dataset_stars as (
    select dataset_key, num_tags, num_branches, num_commits, num_tabular_commits, num_versions_found, n_versions,
           initial_size_bytes, final_size_bytes, initial_n_files, final_n_files, initial_n_rows, final_n_rows,
           initial_n_columns, final_n_columns
    from {{ ref('fact_dataset') }}
),

dataset_marts as (
    select dataset_key, num_tags, num_branches, num_commits, num_tabular_commits, num_versions_found, n_versions,
           initial_size_bytes, final_size_bytes, initial_n_files, final_n_files, initial_n_rows, final_n_rows,
           initial_n_columns, final_n_columns
    from {{ ref('mart_star_datasets') }}
),

different as (
    select version_key as row_key from (from version_stars except all from version_marts)
    union all
    select version_key from (from version_marts except all from version_stars)
    union all
    select dataset_key from (from dataset_stars except all from dataset_marts)
    union all
    select dataset_key from (from dataset_marts except all from dataset_stars)
)

select row_key from different
