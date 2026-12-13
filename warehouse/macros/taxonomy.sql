{% macro taxonomy_codes() %}
  {#- Els codis de la seed `taxonomy`, per ordre. El `ref` és fora del `if`: així el model en depèn. -#}
  {%- set taxonomy = ref('taxonomy') -%}
  {%- if not execute -%}
    {{ return([]) }}
  {%- endif -%}
  {%- set rows = run_query("select code from " ~ taxonomy ~ " order by code") -%}
  {{ return(rows.columns[0].values() | list) }}
{% endmacro %}
