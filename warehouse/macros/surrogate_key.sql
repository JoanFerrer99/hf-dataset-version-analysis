{% macro surrogate_key(columns) %}
  {#- Clau subrogada: md5 de les columnes de la clau natural, unides per `|`. Sense paquets externs. -#}
  md5(concat_ws('|', {% for column in columns %}coalesce(cast({{ column }} as varchar), ''){{ ", " if not loop.last }}{% endfor %}))
{%- endmacro %}


{% macro unknown_key() %}
  {#- La clau del membre `Unknown` de les dimensions amb clau de text (dim_time fa servir -1). -#}
  '-1'
{%- endmacro %}


{% macro dimension_key(columns) %}
  {#- Clau forana d'una taula de fets: la subrogada, o la del membre `Unknown` si totes les columnes són buides. -#}
  case
    when coalesce({% for column in columns %}cast({{ column }} as varchar){{ ", " if not loop.last }}{% endfor %}) is null
      then {{ unknown_key() }}
    else {{ surrogate_key(columns) }}
  end
{%- endmacro %}


{% macro time_key(column) %}
  {#- Clau de dim_time (AAAAMMDDHH) d'una data, o -1 (el membre `Unknown`) si no se sap. -#}
  coalesce(cast(strftime({{ column }}, '%Y%m%d%H') as integer), -1)
{%- endmacro %}
