-- Dimensió de l'autor (propietari) dels datasets de la mostra: la primera part de
-- l'id. Té el membre `Unknown`.

with owners as (
    select distinct owner
    from {{ ref('int_dataset_measures') }}
    where owner is not null
),

members as (
    select {{ surrogate_key(['owner']) }} as owner_key, owner
    from owners
    union all
    select {{ unknown_key() }}, 'Unknown'
)

select owner_key, owner
from members
