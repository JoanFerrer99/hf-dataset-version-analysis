-- Una fila per execució carregada (T-49). Cada `dbt build` hi afegeix la de
-- `run_dir`, o la substitueix si ja hi era. `has_phases` diu si se n'han llegit
-- les Fases 1 i 2 (variable `phases`): les del motor antic només aporten la
-- mostra. `snapshot_date` és el dia de l'execució, el de `downloads`. Els
-- límits de la Fase 0 (`session_gap_hours`, `max_commits`, `max_versions`) són
-- buits a les execucions que no els escrivien.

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
    {{ var('phases', true) | string | lower }} as has_phases,
    sampling_method,
    sample_size,
    population_scanned,
    duration_total_s,
    session_gap_hours,
    max_commits,
    max_versions
from summary
