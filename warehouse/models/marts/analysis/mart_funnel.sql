-- Quants datasets passen cada filtre de la Fase 0, i quina proporció dels
-- classificats arriba a cada pas (amb l'interval de Wilson al 95%). Una fila
-- per pas. El denominador són els classificats: els inaccessibles i els que
-- van donar error no se sap si serien elegibles (com `eligible_proportion`).
-- Les etiquetes són les de la figura de l'embut (`src/figures/funnel.py`).
-- Els motius de les execucions antigues van al pas més proper: el filtre de
-- les marques de versió (fins a T-52) al 3 i el `--tags-only` al 4.

with report as (
    select status, eligibility_outcome
    from {{ ref('int_eligibility_report') }}
),

counts as (
    select
        count(*) as sampled,
        count(*) filter (where status = 'classified') as classified,
        count(*) filter (where status = 'access_restricted') as access_restricted,
        count(*) filter (where status = 'error') as errors,
        count(*) filter (where eligibility_outcome = 'no_tabular_files') as no_tabular_files,
        count(*) filter (where eligibility_outcome = 'too_many_commits') as too_many_commits,
        count(*) filter (where eligibility_outcome in ('one_session', 'no_version_marks')) as one_session,
        count(*) filter (where eligibility_outcome in ('no_tabular_commits', 'no_tags')) as no_tabular_commits,
        count(*) filter (where eligibility_outcome = 'no_tabular_change') as no_tabular_change,
        count(*) filter (where eligibility_outcome = 'A') as criterion_a,
        count(*) filter (where eligibility_outcome = 'B') as criterion_b
    from report
),

reached as (
    select
        *,
        classified - no_tabular_files as after_tabular_files,
        classified - no_tabular_files - too_many_commits as after_max_commits,
        classified - no_tabular_files - too_many_commits - one_session as after_two_sessions,
        classified - no_tabular_files - too_many_commits - one_session - no_tabular_commits as after_criterion
    from counts
),

stages as (
    select 1 as stage_order, 'sample' as stage, 'Mostra' as stage_label,
        sampled as n_datasets, cast(null as bigint) as n_dropped,
        cast(null as bigint) as n_criterion_a, cast(null as bigint) as n_criterion_b
    from reached
    union all
    select 2, 'classified', 'Classificats (sense accés restringit ni errors)',
        classified, access_restricted + errors, null, null
    from reached
    union all
    select 3, 'tabular_files', 'Filtre 1: fitxers tabulars a la versió actual',
        after_tabular_files, no_tabular_files, null, null
    from reached
    union all
    select 4, 'max_commits', 'Filtre 2: 500 commits com a màxim',
        after_max_commits, too_many_commits, null, null
    from reached
    union all
    select 5, 'two_sessions', 'Filtre 3: commits separats més de 24 h, o 2 tags',
        after_two_sessions, one_session, null, null
    from reached
    union all
    select 6, 'criterion', 'Filtre 4: commits tabulars (Criteri A o B)',
        after_criterion, no_tabular_commits, null, null
    from reached
    union all
    select 7, 'eligible', 'Filtre 5: les dades tabulars canvien (elegibles)',
        criterion_a + criterion_b, no_tabular_change, criterion_a, criterion_b
    from reached
)

select
    stages.stage_order,
    stages.stage,
    stages.stage_label,
    stages.n_datasets,
    stages.n_dropped,
    stages.n_criterion_a,
    stages.n_criterion_b,
    case when stages.stage_order >= 2 then stages.n_datasets / reached.classified end as share_of_classified,
    case when stages.stage_order >= 2 then {{ wilson_low('stages.n_datasets', 'reached.classified') }} end as share_low,
    case when stages.stage_order >= 2 then {{ wilson_high('stages.n_datasets', 'reached.classified') }} end as share_high
from stages
cross join reached
order by stages.stage_order
