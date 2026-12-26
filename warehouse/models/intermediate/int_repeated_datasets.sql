-- Els datasets que són a més d'una execució (T-77): una fila per cada execució que no es
-- fa servir, comparada amb la triada a `int_eligibility_report`. Si totes dues van poder
-- classificar el dataset, haurien de coincidir: `differences` diu en què no ho fan.

with reports as (
    select
        chosen.dataset_id,
        chosen.run_id,
        other.run_id as other_run_id,
        chosen.status,
        other.status as other_status,
        chosen.status = 'classified' and other.status = 'classified' as is_comparable,
        (chosen.eligibility_outcome, chosen.eligibility_reason)
            is distinct from (other.eligibility_outcome, other.eligibility_reason) as other_eligibility,
        (chosen.num_commits, chosen.num_tabular_commits, chosen.num_tags)
            is distinct from (other.num_commits, other.num_tabular_commits, other.num_tags) as other_commits
    from {{ ref('int_eligibility_report') }} as chosen
    inner join {{ ref('hist_eligibility_report') }} as other
        on other.dataset_id = chosen.dataset_id
        and other.run_id <> chosen.run_id
),

versions as (
    select run_id, dataset_id, string_agg(commit_sha, ',' order by version_order) as commits
    from {{ ref('hist_versions') }}
    group by run_id, dataset_id
),

codes as (
    select run_id, dataset_id, version_from, version_to, string_agg(distinct code, '+' order by code) as codes
    from {{ ref('hist_change_classification') }}
    group by run_id, dataset_id, version_from, version_to
),

comparisons as (
    select status.run_id, status.dataset_id, status.version_from, status.version_to, status.status, codes.codes
    from {{ ref('hist_comparison_status') }} as status
    left join codes
        on codes.run_id = status.run_id
        and codes.dataset_id = status.dataset_id
        and codes.version_from = status.version_from
        and codes.version_to = status.version_to
),

-- Les comparacions dels mateixos dos commits a les dues execucions.
shared_comparisons as (
    select
        reports.dataset_id,
        reports.other_run_id,
        count(*) as n_shared_comparisons,
        count(*) filter (
            where (chosen.status, chosen.codes) is distinct from (other.status, other.codes)
        ) as n_different_comparisons
    from reports
    inner join comparisons as chosen
        on chosen.dataset_id = reports.dataset_id
        and chosen.run_id = reports.run_id
    inner join comparisons as other
        on other.dataset_id = reports.dataset_id
        and other.run_id = reports.other_run_id
        and other.version_from = chosen.version_from
        and other.version_to = chosen.version_to
    group by reports.dataset_id, reports.other_run_id
),

compared as (
    select
        reports.*,
        chosen.commits is distinct from other.commits as other_versions,
        coalesce(shared_comparisons.n_shared_comparisons, 0) as n_shared_comparisons,
        coalesce(shared_comparisons.n_different_comparisons, 0) as n_different_comparisons
    from reports
    left join versions as chosen
        on chosen.dataset_id = reports.dataset_id
        and chosen.run_id = reports.run_id
    left join versions as other
        on other.dataset_id = reports.dataset_id
        and other.run_id = reports.other_run_id
    left join shared_comparisons
        on shared_comparisons.dataset_id = reports.dataset_id
        and shared_comparisons.other_run_id = reports.other_run_id
)

select
    dataset_id,
    run_id,
    other_run_id,
    status,
    other_status,
    is_comparable,
    n_shared_comparisons,
    n_different_comparisons,
    case when is_comparable then nullif(concat_ws(
        ', ',
        case when other_eligibility then 'eligibility' end,
        case when other_commits then 'commits' end,
        case when other_versions then 'versions' end,
        case when n_different_comparisons > 0 then 'comparisons' end
    ), '') end as differences
from compared
