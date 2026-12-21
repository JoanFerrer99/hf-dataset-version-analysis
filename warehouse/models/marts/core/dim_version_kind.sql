-- Dimensió del tipus de versió: un tag (Criteri A) o un commit, el més recent
-- d'una sessió de commits (Criteri B). Té el membre `Unknown`.

with members as (
    select {{ surrogate_key(['kind']) }} as version_kind_key, kind as version_kind
    from (values ('tag'), ('commit')) as kinds(kind)
    union all
    select {{ unknown_key() }}, 'Unknown'
)

select version_kind_key, version_kind
from members
