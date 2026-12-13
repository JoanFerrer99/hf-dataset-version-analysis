# Figures de la memòria

Generades amb `src/figures/` (un mòdul per figura) a partir del magatzem
compartit, el mateix que la interfície (decisió T-51): PNG a 300 ppp, amb la
mateixa paleta i el mateix format de números que la interfície
(`ui/palette.py`, `ui/fmt.py`). Les dades de cada figura són al mart que
llegeix. Les d'aquesta carpeta són del 13/12/2026: 14 execucions, 95
elegibles i 95 comparacions fetes.

| Fitxer | Pregunta | Origen |
|---|---|---|
| `fig_funnel.png` | Quants datasets passen cada filtre de la Fase 0? | `mart_funnel` |
| `fig_versions_timeline.png` | Quantes versions té cada dataset elegible, i quan es van publicar? | `fact_version`, `dim_version_kind` |
| `fig_code_frequency.png` | Amb quina freqüència surt cada codi i cada perspectiva? | `mart_code_frequency` |
| `fig_changes_by_quarter.png` | Com evolucionen els canvis al llarg del temps, per perspectiva? | `mart_changes_by_quarter` |
| `fig_criterion_comparison.png` | Els datasets del Criteri A (tags) i del B (sessions) canvien de manera diferent? | `mart_criterion_comparison` |
| `fig_census_validation.png` | Com encerta el motor els codis de la Taula 1 del paper (Census Income)? | `mart_census_validation` |

## Com es regeneren

Des de l'arrel del repositori:

```bash
python src/figures/make_all.py                 # totes, de data/warehouse/hf_changes.duckdb
python src/figures/make_all.py fig_funnel      # només una
python src/figures/make_all.py --warehouse web/data/hf_star_schema.duckdb --out <carpeta>
```

`data/warehouse/hf_changes.duckdb` no és a git: es fa amb
`python src/build_warehouse.py --rebuild`. En un clon nou, les dades
publicades (`web/data/hf_star_schema.duckdb`) donen les mateixes figures.

## Per llegir-les

- `fig_funnel`: escala logarítmica, perquè la mostra és de milers i els
  elegibles, un centenar.
- `fig_code_frequency` i `fig_changes_by_quarter`: un canvi és un codi en una
  comparació (una versió contra la següent). Els codis de MLEvol (C000, C100,
  C6xx, C7xx) només hi surten quan el magatzem en té.
- `fig_criterion_comparison`: només compten les comparacions que s'han pogut
  fer (37 del Criteri A i 58 del B). *Related Information* i *Storage* són a
  0 perquè encara no hi ha cap carpeta de MLEvol carregada.
- `fig_census_validation`: C510 no té cap columna (precisió 0, recall sense
  definir: el motor el marca dues vegades i el paper cap).
