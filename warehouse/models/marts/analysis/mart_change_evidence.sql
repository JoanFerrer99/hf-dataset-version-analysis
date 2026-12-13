-- D'on surt cada codi de metadades (T-48): una fila per canvi que ha trobat
-- l'eina de MLEvol en una comparació, compti o no. Buit si cap execució
-- carregada no té change_evidence.csv. `counts` diu si el canvi compta (el seu
-- interès comença per «sí»); `code` pot dir dos codis si no s'ha decidit
-- (p.e. «C000/C100»).

with evidence as (
    select
        dataset_id,
        version_from,
        version_to,
        code,
        element,
        description,
        evidence,
        file,
        origin,
        interest,
        counts
    from {{ ref('int_change_evidence') }}
),

units as (
    select
        dataset_id,
        version_from,
        version_to,
        label_from,
        label_to
    from {{ ref('mart_change_units') }}
)

select
    evidence.dataset_id,
    evidence.version_from,
    evidence.version_to,
    units.label_from,
    units.label_to,
    evidence.code,
    evidence.element,
    evidence.description,
    evidence.evidence,
    evidence.file,
    evidence.origin,
    evidence.interest,
    evidence.counts
from evidence
left join units
    on units.dataset_id = evidence.dataset_id
    and units.version_from = evidence.version_from
    and units.version_to = evidence.version_to
