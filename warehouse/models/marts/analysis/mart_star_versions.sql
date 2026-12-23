-- Star_Versions en una sola taula, per a les consultes de la interfície (T-70): una fila per versió, amb els
-- atributs de les seves dimensions i les mesures. El model és l'estrella (`fact_version` i les `dim_*`); això només
-- en desa la unió, perquè no calgui repetir-la a cada consulta. Les diferències són llistes: un valor per element.

with listed as (
    select
        differences_key,
        unnest(string_split(differences, '+')) as code
    from {{ ref('dim_differences') }}
),

differences as (
    select
        listed.differences_key,
        list_sort(list(distinct kinds.dimension)) as dimensions,
        list_sort(list(distinct kinds.level_1_code || ' ' || kinds.level_1)) as level_1,
        list_sort(list(distinct kinds.level_2_code || ' ' || kinds.level_2)) as level_2,
        list_sort(list(distinct kinds.level_3_code || ' ' || kinds.level_3)) as codes
    from listed
    inner join {{ ref('dim_kind_of_change') }} as kinds on kinds.code = listed.code
    group by listed.differences_key
)

select
    v.version_key,
    d.dataset_id,
    t.hour_start as commit_at,
    d.created_at,
    d.owner,
    coalesce(string_split(d.license, ','), ['Unknown']) as license,
    d.eligibility_criterion,
    d.downloads_band,
    d.initial_size_band,
    d.initial_rows_band,
    d.initial_columns_band,
    d.n_versions_band,
    d.n_tabular_commits_band,
    year(d.created_at) as created_year,
    t.year as commit_year,
    t.quarter as commit_quarter,
    t.month as commit_month,
    t.day as commit_day,
    t.hour as commit_hour,
    k.version_kind,
    o.version_position,
    x.differences,
    x.differences_status,
    case
        when x.comparison_status in ('ok', 'identical_content') then 'made'
        when x.differences_status <> 'first_version' then 'not_made'
    end as comparison_made,
    string_split(x.code_origins, ', ') as code_origins,
    r.origin,
    c.dimensions,
    c.level_1,
    c.level_2,
    c.codes,
    v.lifespan_days,
    v.conception_days,
    v.data_size_bytes,
    v.metadata_size_bytes,
    v.n_data_files,
    v.n_metadata_files,
    v.session_commit_count,
    v.n_rows,
    v.n_columns
from {{ ref('fact_version') }} as v
inner join {{ ref('dim_dataset') }} as d on d.dataset_key = v.dataset_key
inner join {{ ref('dim_version_kind') }} as k on k.version_kind_key = v.version_kind_key
inner join {{ ref('dim_version_position') }} as o on o.version_position_key = v.version_position_key
inner join {{ ref('dim_differences') }} as x on x.differences_key = v.differences_key
inner join {{ ref('dim_time') }} as t on t.time_key = v.commit_time_key
inner join {{ ref('dim_run') }} as r on r.run_key = v.run_key
left join differences as c on c.differences_key = v.differences_key
