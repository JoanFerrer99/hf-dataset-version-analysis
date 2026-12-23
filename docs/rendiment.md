# Rendiment de la interfície

Mesures de la pàgina *Datasets* amb el magatzem publicat
(`web/data/hf_star_schema.duckdb`, 45.245 datasets).

## Com es mesura

- La interfície corre en local, amb Python natiu:
  `WAREHOUSE_PATH=web/data/hf_star_schema.duckdb streamlit run ui/app.py`.
- Un script de Playwright, amb Google Chrome, obre `/datasets` i fa el següent:
  1. tria les mesures *Tags*, *Branches*, *Commits* i *Tabular commits* als gràfics temporals;
  2. aplica el filtre *Eligibility* → *Not eligible*.
- Es mesuren quatre coses:
  - els nodes del DOM;
  - el temps fins que la pàgina deixa de canviar després del filtre;
  - la tasca més llarga del navegador;
  - el temps total que el navegador està bloquejat (la suma de les tasques llargues).
- Es mesura dues vegades: amb la CPU normal i amb la CPU 4 vegades més lenta (*CPU throttling* de Chrome), que
  s'assembla més a un portàtil modest o a un mòbil.

## Resultats

| | Nodes del DOM | Filtre | Tasca més llarga | Bloquejat |
|---|---:|---:|---:|---:|
| **Abans** (un punt per dataset), CPU ×1 | 163.070 | 9,4 s | 1,48 s | 8,9 s |
| **Abans**, CPU ×4 | 163.070 | 29,9 s | 4,48 s | 28,8 s |
| **Després** (un punt per trimestre, T-67), CPU ×1 | 2.652 | 0,8 s | 0,00 s | 0,0 s |
| **Després**, CPU ×4 | 2.652 | 0,8 s | 0,31 s | 0,5 s |

Abans, cada gràfic temporal rebia una fila per dataset (fins a 45.245 per gràfic). Ara cap gràfic temporal no rep
més de 200 files (`tests/test_ui.py::test_no_chart_of_the_published_warehouse_gets_more_than_200_rows`).

A la web (stlite), Python corre dins del navegador i va més lent que en local. Les xifres de la web s'han de mesurar
a la *preview* de Vercel.

## Límit per a una vista per dataset

La vista amb un punt per dataset ja no s'ofereix. Si mai torna, ha de ser una opció apagada per defecte, amb una
mostra de 2.000 punts com a màxim i un peu que ho digui. La documentació de Streamlit situa cap als 10.000 punts
per gràfic el moment en què el navegador passa a ser la part més lenta
(<https://docs.streamlit.io/develop/concepts/design/performance>).
