-- Conciliació 2b: mart_funnel diu el mateix que la mostra actual de totes les
-- execucions carregades (int_eligibility_report, T-49). Retorna cada comprovació
-- que no quadra, amb el valor esperat i el trobat.

with report as (
    select
        count(*) as n_rows,
        count(*) filter (where status = 'classified') as classified,
        count(*) filter (where status = 'classified' and is_eligible) as eligible
    from {{ ref('int_eligibility_report') }}
),

funnel as (
    select
        max(n_datasets) filter (where stage = 'sample') as sampled,
        max(n_datasets) filter (where stage = 'classified') as classified,
        max(n_datasets) filter (where stage = 'eligible') as eligible
    from {{ ref('mart_funnel') }}
),

checks as (
    select 'mart_funnel: mostra' as check_name, r.n_rows as expected, f.sampled as actual
    from report as r cross join funnel as f
    union all
    select 'mart_funnel: classificats', r.classified, f.classified
    from report as r cross join funnel as f
    union all
    select 'mart_funnel: elegibles', r.eligible, f.eligible
    from report as r cross join funnel as f
)

select check_name, expected, actual
from checks
where expected is distinct from actual
