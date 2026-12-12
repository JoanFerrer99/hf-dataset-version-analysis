-- Dimensió dels tipus de canvi: els codis de la taxonomia (seed), un per fila.
-- `perspective`, `name_en` i `level_2_en` són els noms en anglès, els de la interfície.

with taxonomy as (
    select
        code,
        name,
        perspective,
        level_1,
        level_2,
        level_3,
        name_en,
        level_2_en
    from {{ ref('taxonomy') }}
)

select
    {{ surrogate_key(['code']) }} as kind_key,
    code,
    name,
    perspective,
    level_1,
    level_2,
    level_3,
    name_en,
    level_2_en
from taxonomy
