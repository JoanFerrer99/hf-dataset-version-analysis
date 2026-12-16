-- La procedència dels codis de metadades (T-48) de les comparacions actuals: la de l'execució triada
-- a `int_eligibility_report` i la de les carpetes de l'eina de MLEvol (T-60).

with chosen as (
    select dataset_id, run_id
    from {{ ref('int_eligibility_report') }}
    where is_eligible
),

from_run as (
    select history.*
    from {{ ref('hist_change_evidence') }} as history
    inner join chosen
        on chosen.dataset_id = history.dataset_id
        and chosen.run_id = history.run_id
),

from_metadata as (
    select history.*
    from {{ ref('hist_change_evidence') }} as history
    inner join {{ ref('int_comparison_status') }} as pairs
        on pairs.dataset_id = history.dataset_id
        and pairs.version_from = history.version_from
        and pairs.version_to = history.version_to
    anti join {{ ref('hist_runs') }} as runs
        on runs.run_id = history.run_id
)

select * from from_run
union all by name
select * from from_metadata
