-- Un dataset que és a dues execucions hi ha de tenir el mateix resultat (T-77). Només
-- avisa: el dataset pot haver canviat entre les dues extraccions, i cal mirar-ho.
{{ config(severity='warn') }}

select dataset_id, run_id, other_run_id, differences
from {{ ref('int_repeated_datasets') }}
where differences is not null
