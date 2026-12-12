-- La mostra actual: una fila per dataset de totes les execucions carregades
-- (T-49), de l'execució que en sap més. Primer les que el van poder classificar
-- i, entre aquestes, la més recent. Un elegible que surt d'una execució sense
-- Fases 1 i 2 (motor antic) no té versions comparables: queda pendent de
-- `reprocess_runs.py` i no hi surt.

with reports as (
    select
        report.*,
        runs.run_timestamp,
        runs.snapshot_date,
        runs.has_phases
    from {{ ref('hist_eligibility_report') }} as report
    inner join {{ ref('hist_runs') }} as runs
        on runs.run_id = report.run_id
),

ranked as (
    select
        *,
        row_number() over (
            partition by dataset_id
            order by status = 'classified' desc, run_timestamp desc, run_id desc
        ) as run_rank
    from reports
),

current_rows as (
    select * exclude (run_rank, run_timestamp, has_phases)
    from ranked
    where run_rank = 1
        and not (is_eligible and not has_phases)
)

select * from current_rows
