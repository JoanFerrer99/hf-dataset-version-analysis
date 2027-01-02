-- Un recompte que no s'ha llegit és buit, no 0 (T-79). Els commits tabulars es coneixen exactament als
-- datasets que passen el filtre 3 de l'embut, i les branques d'un dataset llegit són com a mínim una.

with datasets as (
    select * from {{ ref('fact_dataset') }}
),

known as (
    select count(num_tabular_commits) as n_datasets from datasets
),

cloned as (
    select n_datasets from {{ ref('mart_funnel') }} where stage = 'two_sessions'
)

select 'commits tabulars' as measure, known.n_datasets
from known cross join cloned
where known.n_datasets <> cloned.n_datasets
union all
select 'branques i tags', count(*)
from datasets
where num_branches = 0 or (num_branches is null) <> (num_tags is null)
having count(*) > 0
