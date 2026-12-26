-- Star_Dataset en una sola taula, per a les consultes de la interfície (T-70): una fila per dataset, amb els
-- atributs de les seves dimensions i les mesures, com `mart_star_versions`. Les diferències són les de totes les
-- seves versions (`mart_version_codes`): un dataset en té una si la té alguna versió. Buides si no en té cap.

with differences as (
    select
        codes.dataset_key,
        list_sort(list(distinct kinds.dimension)) as dimensions,
        list_sort(list(distinct kinds.level_1_code || ' ' || kinds.level_1)) as level_1,
        list_sort(list(distinct kinds.level_2_code || ' ' || kinds.level_2)) as level_2,
        list_sort(list(distinct kinds.level_3_code || ' ' || kinds.level_3)) as codes
    from {{ ref('mart_version_codes') }} as codes
    inner join {{ ref('dim_kind_of_change') }} as kinds on kinds.code = codes.code
    group by codes.dataset_key
)

select
    f.dataset_key,
    d.dataset_id,
    t.hour_start as created_at,
    w.owner,
    t.year as created_year,
    t.quarter as created_quarter,
    t.month as created_month,
    e.eligibility,
    e.eligibility_criterion,
    nullif(e.exclusion_reason, 'eligible') as exclusion_reason,
    l.licenses as license,
    p.downloads_bin,
    p.initial_size_bin,
    p.final_size_bin,
    p.initial_rows_bin,
    p.final_rows_bin,
    p.initial_columns_bin,
    p.final_columns_bin,
    p.n_versions_bin,
    p.n_tabular_commits_bin,
    d.downloads,
    r.run_id,
    r.run_date,
    f.num_tags,
    f.num_branches,
    f.num_commits,
    f.num_tabular_commits,
    f.num_versions_found,
    f.n_versions,
    f.initial_size_bytes,
    f.final_size_bytes,
    f.initial_n_files,
    f.final_n_files,
    f.initial_n_columns,
    f.final_n_columns,
    f.initial_n_rows,
    f.final_n_rows,
    c.dimensions,
    c.level_1,
    c.level_2,
    c.codes
from {{ ref('fact_dataset') }} as f
inner join {{ ref('dim_dataset') }} as d on d.dataset_key = f.dataset_key
inner join {{ ref('dim_owner') }} as w on w.owner_key = f.owner_key
inner join {{ ref('dim_eligibility') }} as e on e.eligibility_key = f.eligibility_key
inner join {{ ref('dim_time') }} as t on t.time_key = f.creation_time_key
inner join {{ ref('dim_license') }} as l on l.license_key = f.license_key
inner join {{ ref('dim_dataset_profile') }} as p on p.dataset_profile_key = f.dataset_profile_key
inner join {{ ref('dim_run') }} as r on r.run_key = f.run_key
left join differences as c on c.dataset_key = f.dataset_key
