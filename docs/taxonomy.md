# Taxonomia de canvis de dataset

Els codis que fa servir el magatzem són a `warehouse/seeds/taxonomy.csv`
(22 codis), amb la jerarquia de la **taxonomia v0.1** (desembre de 2026,
*Dataset Version Differences Taxonomy*, del director i el seu grup de
recerca; decisió T-63). Aquest document mana per sobre de qualsevol nom o
codi anterior.

La v0.1 té quatre **dimensions**, i a sota, categories de nivell 1, 2 i 3.
L'antiga *perspectiva* (Columns Set, Column Kind, Rows Set, Data Value) és
la categoria de nivell 1. Quan una branca és més curta (C210 no té nivell 3,
C000 no té ni nivell 2), el magatzem hi repeteix el nivell anterior, perquè
cada codi tingui sempre els tres nivells.

Els codis surten de dues fonts:

- **El motor d'aquest repositori** (`src/diffengine/`) detecta els **15
  codis** de les dimensions *Schema* i *Instances*.
- **L'eina de MLEvol** mira la resta de fitxers (la fitxa, la llicència, on
  i en quin format es guarden les dades) i dona **7 codis** de *Related
  Information* i *Storage* (decisió T-48).

## Els 22 codis del magatzem

| Dimensió | Nivell 1 | Nivell 2 | Codi (nivell 3) | Qui el detecta |
|---|---|---|---|---|
| Related Information | External (C000) | – | C000 External | MLEvol |
| Related Information | Internal (C100) | – | C100 Internal | MLEvol |
| Schema | Column set (C200) | Columns order (C210) | C210 Columns order | Motor |
| Schema | Column set (C200) | Column (C220) | C221 Extra column | Motor |
| Schema | Column set (C200) | Column (C220) | C222 Absent column | Motor |
| Schema | Column set (C200) | Column (C220) | C223 Renamed column | Motor |
| Schema | Column characteristics (C300) | Categorical (C310) | C311 Categorical column type | Motor |
| Schema | Column characteristics (C300) | Categorical (C310) | C312 Allowed categorical column values | Motor |
| Schema | Column characteristics (C300) | Numerical (C320) | C321 Numerical column type | Motor |
| Schema | Column characteristics (C300) | Numerical (C320) | C322 Allowed numerical column values | Motor |
| Schema | Column characteristics (C300) | Numerical (C320) | C323 Numerical column format | Motor |
| Instances | Row set (C400) | Rows order (C410) | C410 Rows order | Motor |
| Instances | Row set (C400) | Row (C420) | C421 Extra row | Motor |
| Instances | Row set (C400) | Row (C420) | C422 Absent row | Motor |
| Instances | Data values (C500) | Extra missing value (C510) | C510 Extra missing value | Motor |
| Instances | Data values (C500) | Absent missing value (C520) | C520 Absent missing value | Motor |
| Instances | Data values (C500) | Value update not involving missing (C530) | C530 Value update not involving missing | Motor |
| Storage | Characteristics (C600) | Storage location (C610) | C610 Storage location | MLEvol |
| Storage | Characteristics (C600) | Storage format (C620) | C621 Format type | MLEvol |
| Storage | Characteristics (C600) | Storage format (C620) | C622 Format configuration | MLEvol |
| Storage | Fragmentation (C700) | Horizontal (C710) | C710 Horizontal | MLEvol |
| Storage | Fragmentation (C700) | Vertical (C720) | C720 Vertical | MLEvol |

Notes:

- **C620.** El text de la v0.1 descriu C620 (*Storage format*) com un sol
  canvi, però l'arbre de la primera pàgina hi posa a sota C621 (*Format
  type*) i C622 (*Format configuration*), que són els que fa servir l'eina de
  MLEvol. El magatzem segueix l'arbre: C620 és la categoria de nivell 2 i
  C621 i C622 en són els codis. No s'han fusionat: és un dubte per al
  director (`docs/dubtes_correccions.md`).
- **C323.** La v0.1 hi inclou la manera d'escriure els absents. El motor ja
  detecta la coma decimal i la notació científica (T-38), però no els
  absents: tots els símbols d'absent (`?`, `NA`, buit...) es llegeixen com el
  mateix buit. És un dubte obert (`docs/dubtes_correccions.md`).
- **Revisió posterior al paper.** El paper tenia 15 codis (C100 i 14
  tabulars). La revisió hi afegeix C323 (decisió T-38) i redefineix els C5xx
  (T-43): abans es deien *Data Characteristics* (C510 Missings, C520
  Correlacions i C530 Distribució de les dades). Ara la correlació i la
  distribució són dues maneres de detectar el C530, i es miren només a les
  files aparellades.
- **Codis no decidits.** Un codi com `C000/C100` (MLEvol encara no ha triat)
  no és a la seed: el magatzem no l'admet (un test `relationships` ho
  comprova).
- **Proporcions.** Un codi de MLEvol pot sortir en una comparació que el motor
  no ha fet (p.e. `too_large`). Es veu a la versió, però les proporcions
  només compten les comparacions fetes (`docs/architecture.md`, secció 10.2).

## Detectabilitat: 3 nivells (històric, juliol 2026)

Anàlisi de la US-303, abans de construir el motor. Es conserva perquè
explica per què el motor llegeix el contingut sencer i té una mida màxima.

Només C100 és realment "metadada pura" (crida a l'API REST,
`DatasetInfo`/dataset card, zero accés al fitxer). C210, C221, C222,
C223, C311, C321 necessiten com a mínim una **lectura parcial** del
fitxer (capçalera CSV, o el footer d'un Parquet via lectura per rangs
HTTP/`pyarrow`, sense baixar-lo sencer) — barat, però NO és "zero
descàrrega".

| Nivell | Codis | Cost | Mecanisme |
|---|---|---|---|
| 1 — Metadada pura | C100 | ~0 | API REST (`DatasetInfo`, dataset card) |
| 2 — Lectura parcial (schema) | C210, C221, C222, C223, C311, C321 | Baix, constant per fitxer | Capçalera CSV / footer Parquet (`pyarrow`, lectura per rangs) |
| 3 — Contingut complet | C312, C322, C323, C410, C421, C422, C510, C520, C530 | Proporcional a la mida real | Lectura del fitxer (idealment només les columnes rellevants, no tot el fitxer sencer) |

### Viabilitat real del Nivell 3 (US-303 AC2, calculat amb dades pròpies)

Amb `data/run_1/versions_1.csv` (Fase 1, 11 datasets elegibles, 40 versions,
29 parells de versions consecutius): baixar el contingut complet de cada
versió (un cop, reutilitzat entre parells) suma **151.4 GB**, amb
`edinburghcstr/ami` sol pesant 78GB. "Població elegible petita" en NOMBRE
(11 datasets) **no vol dir petita en BYTES** — corregeix l'afirmació
anterior d'aquesta secció ("ja no és inviable").

**Hipòtesi provada i descartada**: exclusió de datasets amb >500 commits
(Castaño et al. 2025, §3) com
a manera de descartar els datasets més "esbiaixats"/pesats. Comptat el
nombre REAL de commits (amb l'historial sencer)
dels 11 elegibles: màxim 25 commits (`QFIN/FCMBench-Data`) — cap s'acosta
a 500, i no hi ha correlació amb el pes (`edinburghcstr/ami`, el més
pesat amb 29GB/versió, només té 20 commits). El que
limita el cost és la mida màxima del dataset (`--max-dataset-mb`, decisió
T-35). El límit de 500 commits es va adoptar després per un altre motiu:
deixar fora els repositoris automàtics (decisió T-54).


## Ground truth de validació — Census Income (D1–D9, D1-D7 dins d'abast)

El paper del director documenta 9 versions del dataset Census
Income/Adult, etiquetades manualment contra els 15 codis del paper (combinant
dataset cards + inspecció manual), cadascuna comparada contra l'**original
de la UCI** (D0: `archive.ics.uci.edu/dataset/2/adult`, footnote 1 del
paper) — **no** D_i contra D_{i-1}. D1–D9 són repositoris/fonts
**independents entre si** (comptes/organitzacions diferents), no
commits/tags successius d'un mateix repositori.

| Versió | Font | A Hugging Face? |
|---|---|---|
| D0 (baseline) | `archive.ics.uci.edu/dataset/2/adult` | ❌ No (UCI) |
| D1 | `scikit-learn/adult-census-income` | ✅ |
| D2 | `AiresPucrs/adult-census-income` | ✅ |
| D3 | `mstz/adult` (subcarpeta `income`) | ✅ |
| D4 | `mstz/adult` (subcarpeta `income-no race`) | ✅ |
| D5 | `Databoost/optimized_adult_census` | ✅ |
| D6 | `ETdanR/adult_income` | ✅ |
| D7 | `kuldeepbishnoi29/adult-fairness` | ✅ |
| D8 | Zenodo record 12533514 | ❌ No (Zenodo) |
| D9 | AIF360 `AdultDataset` (llibreria Python, baixa de la UCI) | ❌ No (AIF360) |

**Troballa (no evident al text principal del paper, només a les notes a
peu de pàgina)**: D8 i D9 NO són a Hugging Face. El nostre pipeline està
construït sencer sobre `huggingface_hub` — descarregar-los requeriria 2
connectors únics (API de Zenodo; AIF360/UCI) només per a 2/9 files, sense
cap reutilitat per a la resta del projecte (la població real mostrejada
només prové de HF). **Decidit: US-304 cobreix només D1–D7**; D8/D9 queden
documentats aquí com a fora d'abast.

Resultat reportat pel paper (sobre els 9): cobertura del 100% (les 15
categories apareixen en algun dels 9 datasets); D9 és el més divers
(9/15 categories, però fora del nostre abast); C100 i C223 (metadata i
rename) són gairebé universals; canvis numèrics (C321/C322) són els
menys freqüents (el dataset base és majoritàriament categòric).

## Com es detecta cada codi

El motor és `src/diffengine/`; `docs/validacio_census_income.md` (secció 1) n'explica els 5 passos i per què n'hi ha una segona versió.
Detecta els 15 codis tabulars (C100 és fora d'abast), i cada canvi porta
el subtipus, l'evidència i una confiança. Les decisions d'etiquetatge són
a `docs/decisions_tfg.txt` (T-20, T-38 i T-43).

Els 7 codis de MLEvol arriben al magatzem pel mateix
`change_classification.csv`, i l'evidència de cada un, per
`change_evidence.csv` (decisió T-48). Com preparar aquests fitxers: `README.md`,
secció «Per a MLEvol».

Límits que encara té:

- **Renoms semàntics sense relació de contingut.** Un renom es detecta pel
  nom normalitzat o pel contingut (valors idèntics, bijecció,
  transformació). Si la columna canvia de nom i de valors de manera que
  no es poden relacionar, surt com a C222 + C221.
- **Files duplicades i ordre (C410).** Quan hi ha files idèntiques,
  quina còpia correspon a quina és ambigu; en combinació amb altres canvis
  pot aparèixer un C410 que no hi és.
- **Datasets massa grans.** Per sobre de la mida màxima (`--max-dataset-mb`,
  500 MB per defecte, sumant tots els fitxers de les dues versions) la
  comparació queda amb l'estat `too_large` i sense codis.
