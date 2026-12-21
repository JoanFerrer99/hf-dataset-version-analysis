-- Si els datasets del Criteri A (tags) i del B (sessions de commits) canvien de
-- manera diferent: una fila per criteri i categoria de nivell 1 de la taxonomia, amb la
-- proporció de comparacions fetes que tenen algun canvi d'aquella categoria i la part
-- dels canvis del criteri que hi corresponen.

with units as (
    select
        datasets.eligibility_criterion as criterion,
        count(distinct units.dataset_id) as n_datasets,
        count(*) filter (where units.is_compared) as n_compared_units
    from {{ ref('mart_change_units') }} as units
    inner join {{ ref('dim_dataset') }} as datasets
        on datasets.dataset_id = units.dataset_id
    group by datasets.eligibility_criterion
),

categories as (
    select distinct dimension, level_1_code, level_1
    from {{ ref('dim_kind_of_change') }}
),

version_codes as (
    select versions.version_key, versions.dataset_key, unnest(string_split(differences.differences, '+')) as code,
        -- els codis de metadades també surten en unitats no comparades: la proporció sobre les
        -- comparacions fetes només compta les unitats comparades (ok, identical_content)
        coalesce(differences.comparison_status in ('ok', 'identical_content'), false) as is_compared
    from {{ ref('fact_version') }} as versions
    inner join {{ ref('dim_differences') }} as differences
        on differences.differences_key = versions.differences_key
    where differences.differences_status = 'changed'
),

changes as (
    select
        datasets.eligibility_criterion as criterion,
        kinds.level_1_code,
        count(*) as n_changes,
        count(distinct version_codes.version_key) as n_units,
        count(distinct version_codes.version_key) filter (where version_codes.is_compared) as n_compared_units_with_category
    from version_codes
    inner join {{ ref('dim_dataset') }} as datasets
        on datasets.dataset_key = version_codes.dataset_key
    inner join {{ ref('dim_kind_of_change') }} as kinds
        on kinds.code = version_codes.code
    group by datasets.eligibility_criterion, kinds.level_1_code
),

grid as (
    select
        units.criterion,
        categories.dimension,
        categories.level_1_code,
        categories.level_1,
        units.n_datasets,
        units.n_compared_units,
        coalesce(changes.n_changes, 0) as n_changes,
        coalesce(changes.n_units, 0) as n_units_with_category,
        coalesce(changes.n_compared_units_with_category, 0) as n_compared_units_with_category
    from units
    cross join categories
    left join changes
        on changes.criterion = units.criterion
        and changes.level_1_code = categories.level_1_code
)

select
    criterion,
    dimension,
    level_1_code,
    level_1,
    n_datasets,
    n_compared_units,
    n_changes,
    n_units_with_category,
    case when n_compared_units > 0 then n_compared_units_with_category / n_compared_units end as share_of_compared_units,
    case when sum(n_changes) over (partition by criterion) > 0
        then n_changes / sum(n_changes) over (partition by criterion) end as share_of_criterion_changes
from grid
order by criterion, level_1_code
