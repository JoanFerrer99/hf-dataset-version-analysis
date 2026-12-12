-- La procedència dels codis de metadades (T-48) actuals de cada elegible: les de l'execució triada a
-- `int_eligibility_report` (T-49), perquè versions, codis i estats d'un dataset
-- surtin sempre de la mateixa execució.

with chosen as (
    select dataset_id, run_id
    from {{ ref('int_eligibility_report') }}
    where is_eligible
)

select history.*
from {{ ref('hist_change_evidence') }} as history
inner join chosen
    on chosen.dataset_id = history.dataset_id
    and chosen.run_id = history.run_id
