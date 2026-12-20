-- Totes les execucions carregades tenen el mateix criteri d'elegibilitat (T-60): si no, la
-- proporció d'elegibles no seria la de cap criteri. Retorna els criteris, si n'hi ha més d'un.

with criteria as (
    select
        session_gap_hours,
        max_commits,
        max_versions,
        string_agg(run_id, ', ' order by run_id) as runs
    from {{ ref('hist_runs') }}
    group by session_gap_hours, max_commits, max_versions
)

select session_gap_hours, max_commits, max_versions, runs
from criteria
where (select count(*) from criteria) > 1
