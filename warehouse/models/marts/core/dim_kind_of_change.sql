-- Dimensió dels tipus de canvi: els codis de la taxonomia v0.1 (seed), un per fila,
-- amb la dimensió (Related Information, Schema, Instances, Storage) i les categories
-- de nivell 1, 2 i 3, amb el codi i el nom en anglès. Quan una branca és més curta
-- (p.e. C210 no té nivell 3), el nivell que falta repeteix l'anterior. `name` és el
-- nom en català, el de les figures de la memòria.

with taxonomy as (
    select
        code,
        name,
        name_en,
        dimension,
        level_1_code,
        level_1,
        level_2_code,
        level_2,
        level_3_code,
        level_3
    from {{ ref('taxonomy') }}
)

select
    {{ surrogate_key(['code']) }} as kind_key,
    code,
    name,
    name_en,
    dimension,
    level_1_code,
    level_1,
    level_2_code,
    level_2,
    level_3_code,
    level_3
from taxonomy
