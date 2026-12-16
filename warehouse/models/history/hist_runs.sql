-- Una fila per execució carregada (T-49). Cada `dbt build` hi afegeix la de
-- `run_dir`, o la substitueix si ja hi era. `snapshot_date` és el dia de
-- l'execució, el de `downloads`. El criteri d'elegibilitat
-- (`session_gap_hours`, `max_commits`, `max_versions`) ha de ser el mateix a
-- totes (T-60).

with summary as (
    select
        run_timestamp,
        sampling_method,
        sample_size,
        population_scanned,
        duration_total_s,
        session_gap_hours,
        max_commits,
        max_versions
    from {{ ref('stg_funnel_summary') }}
)

select
    '{{ run_id() }}' as run_id,
    run_timestamp,
    cast(run_timestamp as date) as snapshot_date,
    sampling_method,
    sample_size,
    population_scanned,
    duration_total_s,
    session_gap_hours,
    max_commits,
    max_versions
from summary
