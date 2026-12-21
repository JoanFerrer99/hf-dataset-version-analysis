-- Dimensió de la llicència: una fila per combinació de llicències que declara algun
-- dataset de la mostra (p.e. `mit`, o `cc-by-4.0,mit`). Les llicències no són
-- disjuntes: `licenses` és la llista, per trobar tots els que en tenen una. El membre
-- `Unknown` són els que no en declaren cap o no s'han pogut llegir (403, errors).

with declared as (
    select distinct license
    from {{ ref('int_dataset_measures') }}
    where license is not null
),

members as (
    select
        {{ surrogate_key(['license']) }} as license_key,
        license,
        string_split(license, ',') as licenses
    from declared
    union all
    select {{ unknown_key() }}, 'Unknown', ['Unknown']
)

select
    license_key,
    license,
    licenses,
    len(licenses) as n_licenses
from members
