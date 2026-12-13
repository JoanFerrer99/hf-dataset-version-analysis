-- Conciliació 2: l'embut de l'execució que es carrega quadra amb la mida de la
-- seva mostra. A funnel_summary.json, elegibles + no elegibles + inaccessibles +
-- errors = mida de la mostra; i el report (eligibility_report.csv) té una fila per
-- dataset de la mostra i els mateixos recomptes per estat i per criteri. Retorna
-- cada comprovació que no quadra, amb el valor esperat i el trobat. mart_funnel,
-- que és de totes les execucions, es concilia a reconcile_funnel_with_current_sample.

with summary as (
    select
        sample_size,
        eligible,
        ineligible,
        access_restricted,
        errors,
        eligible_criterion_a,
        eligible_criterion_b
    from {{ ref('stg_funnel_summary') }}
),

report as (
    select
        count(*) as n_rows,
        count(*) filter (where status = 'classified' and is_eligible) as eligible,
        count(*) filter (where status = 'classified' and not is_eligible) as ineligible,
        count(*) filter (where status = 'access_restricted') as access_restricted,
        count(*) filter (where status = 'error') as errors,
        count(*) filter (where eligibility_outcome = 'A') as criterion_a,
        count(*) filter (where eligibility_outcome = 'B') as criterion_b
    from {{ ref('stg_eligibility_report') }}
),

checks as (
    select 'resum: elegibles + no elegibles + inaccessibles + errors = mostra' as check_name,
        s.sample_size as expected, s.eligible + s.ineligible + s.access_restricted + s.errors as actual
    from summary as s
    union all
    select 'report: una fila per dataset de la mostra', s.sample_size, r.n_rows
    from summary as s cross join report as r
    union all
    select 'report: elegibles', s.eligible, r.eligible
    from summary as s cross join report as r
    union all
    select 'report: no elegibles', s.ineligible, r.ineligible
    from summary as s cross join report as r
    union all
    select 'report: inaccessibles', s.access_restricted, r.access_restricted
    from summary as s cross join report as r
    union all
    select 'report: errors', s.errors, r.errors
    from summary as s cross join report as r
    union all
    select 'report: elegibles pel Criteri A', s.eligible_criterion_a, r.criterion_a
    from summary as s cross join report as r
    union all
    select 'report: elegibles pel Criteri B', s.eligible_criterion_b, r.criterion_b
    from summary as s cross join report as r
)

select check_name, expected, actual
from checks
where expected is distinct from actual
