-- Dimensió brossa (junk) de les diferències d'una versió respecte a l'anterior:
-- una fila per combinació de codis, estat de la comparació (`comparison_status`,
-- T-62) i origen dels codis (`code_origins`, T-64) que surt a les execucions, més tres estats que hi són sempre
-- (`first_version`, `no_changes`, `not_compared`) i el membre `Unknown`. Té un
-- indicador per a cada dimensió de la taxonomia v0.1 (p.e. `has_schema`) i per a
-- cada categoria de nivell 1, 2 i 3 (`has_c200`, `has_c220`, `has_c221`), i les
-- dimensions i categories de nivell 1 que hi surten, en text (T-63).
-- Els codis surten de la seed `taxonomy`: un de nou hi té columnes sense tocar el model.
{%- set groups = taxonomy_groups() %}

with observed as (
    select distinct differences, comparison_status, code_origins
    from {{ ref('int_version_measures') }}
    union
    select differences, comparison_status, null
    from (values ('first_version', null), ('no_changes', 'ok'), ('not_compared', null))
        as always(differences, comparison_status)
),

split as (
    select
        differences,
        comparison_status,
        code_origins,
        case
            when differences in ('first_version', 'no_changes', 'not_compared') then differences
            else 'changed'
        end as differences_status,
        case
            when differences in ('first_version', 'no_changes', 'not_compared') then []::varchar[]
            else string_split(differences, '+')
        end as code_list
    from observed
),

named as (
    select
        split.differences,
        string_agg(distinct kinds.dimension, ', ' order by kinds.dimension) as dimensions,
        string_agg(distinct kinds.level_1, ', ' order by kinds.level_1) as level_1_categories
    from split
    cross join unnest(split.code_list) as listed(code)
    inner join {{ ref('dim_kind_of_change') }} as kinds
        on kinds.code = listed.code
    group by split.differences
),

members as (
    select
        {{ surrogate_key(['split.differences', 'split.comparison_status', 'split.code_origins']) }}
            as differences_key,
        split.differences,
        split.comparison_status,
        split.differences_status,
        split.code_origins,
        len(split.code_list) as n_codes,
        named.dimensions,
        named.level_1_categories,
        {%- for name, codes in groups.items() %}
        list_has_any(split.code_list, ['{{ codes | join("', '") }}']) as has_{{ name }}{{ "," if not loop.last }}
        {%- endfor %}
    from split
    left join named
        on named.differences = split.differences
    union all
    select
        {{ unknown_key() }}, 'Unknown', null, 'unknown', null, 0, null, null,
        {%- for name in groups %}
        false{{ "," if not loop.last }}
        {%- endfor %}
)

select
    differences_key,
    differences,
    comparison_status,
    differences_status,
    code_origins,
    n_codes,
    dimensions,
    level_1_categories,
    {%- for name in groups %}
    has_{{ name }}{{ "," if not loop.last }}
    {%- endfor %}
from members
