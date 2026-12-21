{% macro origin(folder) %}
  {#- Qui va fer una carpeta de `data/` (T-64): `MLEvol` si és a la seed `run_origins` o és de codis de
      metadades (`metadata_<id>`, de l'eina de MLEvol); si no, `Joan`. -#}
  coalesce(
      (select origins.origin from {{ ref('run_origins') }} as origins where origins.folder = {{ folder }}),
      case when starts_with({{ folder }}, 'metadata_') then 'MLEvol' else 'Joan' end)
{%- endmacro %}
