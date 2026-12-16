-- Fase 0: una fila per dataset de la mostra, amb tipus. `eligibility_outcome`
-- és el motiu del report com a codi estable: el criteri (A, B) o el filtre on
-- s'atura el dataset.

with report as (
    select * from {{ source('bronze', 'eligibility_report') }}
),

typed as (
    select
        dataset_id,
        cast(num_tags as integer) as num_tags,
        cast(num_branches as integer) as num_branches,
        cast(cast(num_commits as double) as integer) as num_commits,
        cast(num_tabular_commits as integer) as num_tabular_commits,
        cast(cast(num_versions as double) as integer) as num_versions,
        cast(eligible as boolean) as is_eligible,
        eligibility_reason,
        case
            when eligibility_reason like 'Criteri A%' then 'A'
            when eligibility_reason like 'Criteri B%' then 'B'
            when eligibility_reason like 'no elegible: cap fitxer de dades tabular%' then 'no_tabular_files'
            when eligibility_reason like 'no elegible: més de % commits' then 'too_many_commits'
            when eligibility_reason like 'no elegible: menys de 2 commits%' then 'one_session'
            when eligibility_reason like 'no elegible: no hi ha prou commits%' then 'no_tabular_commits'
            when eligibility_reason like 'no elegible: les dades tabulars no canvien%' then 'no_tabular_change'
        end as eligibility_outcome,
        status,
        error_category,
        error as error_message,
        cast(cast(num_data_files as double) as integer) as num_data_files,
        cast(tabular_file_share as double) as tabular_file_share,
        {{ to_utc('created_at') }} as created_at,
        license,
        cast(cast(downloads as double) as bigint) as downloads
    from report
)

select * from typed
