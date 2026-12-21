-- Dimensió de la posició de la versió en la història del dataset: la primera,
-- una d'intermèdia o l'última. Un dataset amb una sola versió la té com a primera.
-- El número de la versió (1, 2...) és a `mart_version_detail`. Té el membre `Unknown`.

with members as (
    select {{ surrogate_key(['position']) }} as version_position_key, position as version_position, rank as position_rank
    from (values ('First', 1), ('Intermediate', 2), ('Last', 3)) as positions(position, rank)
    union all
    select {{ unknown_key() }}, 'Unknown', 4
)

select version_position_key, version_position, position_rank
from members
