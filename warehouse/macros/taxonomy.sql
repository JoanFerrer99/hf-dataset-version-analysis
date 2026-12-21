{% macro taxonomy_groups() %}
  {#- Cada dimensió i cada categoria de nivell 1, 2 i 3 (p.e. `schema`, `c200`, `c220`, `c221`) amb els
      codis que hi ha a sota, en l'ordre de la seed. Serveix per als indicadors de dim_differences. -#}
  {%- set taxonomy = ref('taxonomy') -%}
  {%- if not execute -%}
    {{ return({}) }}
  {%- endif -%}
  {%- set rows = run_query("select code, dimension, level_1_code, level_2_code, level_3_code from " ~ taxonomy
                           ~ " order by code") -%}
  {%- set groups = {} -%}
  {%- for row in rows -%}
    {%- for name in [row[1] | lower | replace(' ', '_'), row[2] | lower, row[3] | lower, row[4] | lower] -%}
      {%- if name not in groups -%}{%- do groups.update({name: []}) -%}{%- endif -%}
      {%- if row[0] not in groups[name] -%}{%- do groups[name].append(row[0]) -%}{%- endif -%}
    {%- endfor -%}
  {%- endfor -%}
  {{ return(groups) }}
{% endmacro %}
