-- Dimensió de l'execució d'on surt cada fila de les dues estrelles (T-49, T-62): la
-- carpeta `data/run_<id>/`, el dia en què es va fer, que és el de les descàrregues, i qui la va
-- fer (`origin`: `Joan` o `MLEvol`, T-64). Té el membre `Unknown`.

with runs as (
    select
        run_id,
        snapshot_date,
        sampling_method,
        sample_size
    from {{ ref('hist_runs') }}
),

members as (
    select
        {{ surrogate_key(['run_id']) }} as run_key,
        run_id,
        snapshot_date as run_date,
        sampling_method,
        sample_size,
        {{ origin('run_id') }} as origin
    from runs
    union all
    select {{ unknown_key() }}, 'Unknown', null, null, null, 'Unknown'
)

select
    run_key,
    run_id,
    run_date,
    sampling_method,
    sample_size,
    origin
from members
