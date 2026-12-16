{#
  Ajuts per llegir la capa bronze (una carpeta data/run_<id>/).
#}

{% macro bronze_file_exists(filename) %}
  {#- Si el fitxer és a la carpeta de l'execució. failures.csv només hi és si hi ha hagut fallades. -#}
  {%- if not execute -%}
    {{ return(true) }}
  {%- endif -%}
  {%- set found = run_query("select count(*) from glob('" ~ var('run_dir') ~ "/" ~ filename ~ "')") -%}
  {{ return(found.columns[0].values()[0] > 0) }}
{% endmacro %}


{% macro run_id() %}
  {#- El nom de la carpeta que es llegeix (p.e. `run_16`). -#}
  {{- var('run_dir').rstrip('/').split('/')[-1] -}}
{% endmacro %}


{% macro to_utc(column) %}
  {#- Data ISO 8601 amb zona (p.e. +00:00) a timestamp en UTC, sense dependre de la zona de la sessió. -#}
  timezone('UTC', cast({{ column }} as timestamptz))
{% endmacro %}
