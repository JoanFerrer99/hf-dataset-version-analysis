-- Conciliació 5: fact_version té una fila per versió de versions.csv (dos tags
-- al mateix commit són una sola versió) i fact_dataset, una per dataset de
-- eligibility_report.csv. Retorna el que no quadra.

with versions as (
    select distinct dataset_id, commit_sha
    from {{ ref('int_versions') }}
    where commit_sha is not null and commit_sha <> ''
),

facts as (
    select details.dataset_id, details.commit_sha
    from {{ ref('fact_version') }} as versions
    inner join {{ ref('mart_version_detail') }} as details
        on details.version_key = versions.version_key
)

select 'versió' as grain, * from (select * from versions except select * from facts)
union all
select 'versió', * from (select * from facts except select * from versions)
union all
select 'dataset', dataset_id, null
from (
    select dataset_id from {{ ref('int_eligibility_report') }}
    except
    select datasets.dataset_id
    from {{ ref('fact_dataset') }} as facts
    inner join {{ ref('dim_dataset') }} as datasets
        on datasets.dataset_key = facts.dataset_key
)
