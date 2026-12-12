-- Opcional (T-48): d'on surt cada codi de metadades, una fila per canvi que ha
-- trobat l'eina de MLEvol (`change_evidence.csv`), compti o no. `counts` diu si
-- el canvi compta, que és quan el seu interès comença per «sí»; si no, l'interès
-- diu per què. Buit si la carpeta no té el fitxer, com totes les del pipeline.

{% if bronze_file_exists('change_evidence.csv') and var('phases', true) %}
with evidence as (
    select * from {{ source('bronze', 'change_evidence') }}
),

typed as (
    select
        dataset_id,
        version_from,
        version_to,
        code,
        nullif(elemento, '') as element,
        nullif(description, '') as description,
        nullif(evidence, '') as evidence,
        nullif(file, '') as file,
        nullif(origin, '') as origin,
        nullif(interes, '') as interest,
        coalesce(interes like 'sí%', false) as counts
    from evidence
)

select * from typed
{% else %}
select
    cast(null as varchar) as dataset_id,
    cast(null as varchar) as version_from,
    cast(null as varchar) as version_to,
    cast(null as varchar) as code,
    cast(null as varchar) as element,
    cast(null as varchar) as description,
    cast(null as varchar) as evidence,
    cast(null as varchar) as file,
    cast(null as varchar) as origin,
    cast(null as varchar) as interest,
    cast(null as boolean) as counts
where false
{% endif %}
