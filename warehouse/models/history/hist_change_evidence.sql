-- La procedència dels codis de metadades de totes les execucions carregades (T-49): les files de
-- `stg_change_evidence` amb l'execució d'on surten. Tornar a carregar una execució en
-- substitueix les files.

select
    '{{ run_id() }}' as run_id,
    staged.*
from {{ ref('stg_change_evidence') }} as staged
