-- Dimensió de l'elegibilitat d'un dataset de la mostra, amb tres nivells: si és
-- elegible (`Si`, `NoElegible` o `Restringit`, si l'API va respondre 403), el criteri
-- que el fa elegible (`A` o `B`) i, si no ho és, on s'atura a la Fase 0
-- (`exclusion_reason`; els que van fallar hi tenen `error`). Una fila per combinació
-- possible, i el membre `Unknown`.

with combinations as (
    select eligibility, eligibility_criterion, exclusion_reason
    from (values
        ('Si', 'A', 'eligible'),
        ('Si', 'B', 'eligible'),
        ('NoElegible', null, 'no_tabular_files'),
        ('NoElegible', null, 'too_many_commits'),
        ('NoElegible', null, 'one_session'),
        ('NoElegible', null, 'no_tabular_commits'),
        ('NoElegible', null, 'no_tabular_change'),
        ('NoElegible', null, 'error'),
        ('Restringit', null, 'restricted')
    ) as values_(eligibility, eligibility_criterion, exclusion_reason)
),

members as (
    select
        {{ dimension_key(['eligibility', 'eligibility_criterion', 'exclusion_reason']) }} as eligibility_key,
        eligibility,
        eligibility_criterion,
        exclusion_reason
    from combinations
    union all
    select {{ unknown_key() }}, 'Unknown', null, 'unknown'
)

select
    eligibility_key,
    eligibility,
    eligibility_criterion,
    exclusion_reason
from members
