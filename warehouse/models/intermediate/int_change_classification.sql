-- Els codis actuals de cada elegible. Els del motor (`source` = `run`) són els de l'execució
-- triada a `int_eligibility_report` (T-49), perquè versions, codis i estats d'un dataset
-- surtin sempre de la mateixa execució. Els de metadades i emmagatzematge que venen a part, de
-- l'eina de MLEvol (`source` = `metadata`), s'hi afegeixen a la comparació amb els mateixos
-- commits, encara que en vinguin de diverses carpetes (T-60). `origin` diu qui va fer la carpeta d'on
-- surt el codi (`Joan` o `MLEvol`, T-64): els del motor d'una execució de MLEvol també són de MLEvol.

with chosen as (
    select dataset_id, run_id
    from {{ ref('int_eligibility_report') }}
    where is_eligible
),

from_run as (
    select history.*, 'run' as source, {{ origin('history.run_id') }} as origin
    from {{ ref('hist_change_classification') }} as history
    inner join chosen
        on chosen.dataset_id = history.dataset_id
        and chosen.run_id = history.run_id
),

from_metadata as (
    select history.*, 'metadata' as source, {{ origin('history.run_id') }} as origin
    from {{ ref('hist_change_classification') }} as history
    inner join {{ ref('int_comparison_status') }} as pairs
        on pairs.dataset_id = history.dataset_id
        and pairs.version_from = history.version_from
        and pairs.version_to = history.version_to
    anti join {{ ref('hist_runs') }} as runs
        on runs.run_id = history.run_id
    anti join from_run
        on from_run.dataset_id = history.dataset_id
        and from_run.version_from = history.version_from
        and from_run.version_to = history.version_to
        and from_run.code = history.code
    qualify row_number() over (
        partition by history.dataset_id, history.version_from, history.version_to, history.code
        order by history.run_id desc
    ) = 1
)

select * from from_run
union all by name
select * from from_metadata
