# Taxonomia de canvis de dataset

Els codis que fa servir el magatzem són a `warehouse/seeds/taxonomy.csv`
(22 codis), i surten de dues fonts:

- **La taxonomia del paper del director** (Abelló et al.), revisada després
  del paper: 16 codis. El motor d'aquest repositori (`src/diffengine/`)
  detecta els **15 tabulars** (C210–C530). C100 no el classifica.
- **L'eina de MLEvol**, que mira la resta de fitxers (la fitxa, la
  llicència, on i en quin format es guarden les dades): **7 codis** de la
  seva versió 0.1 (decisió T-48).

## Els 22 codis del magatzem

| Codi | Perspectiva | Canvi | Qui el detecta |
|---|---|---|---|
| C000 | Related Information | *Context (External)* | MLEvol |
| C100 | Related Information | *Semantics (Internal)* | MLEvol |
| C210 | Columns Set | Ordre de columnes | Motor |
| C221 | Columns Set | Afegir columna | Motor |
| C222 | Columns Set | Eliminar columna | Motor |
| C223 | Columns Set | Renombrar columna | Motor |
| C311 | Column Kind | Tipus d'una columna categòrica | Motor |
| C312 | Column Kind | Valors d'una columna categòrica | Motor |
| C321 | Column Kind | Tipus d'una columna numèrica | Motor |
| C322 | Column Kind | Valors d'una columna numèrica | Motor |
| C323 | Column Kind | Format d'una columna numèrica (coma decimal, notació científica) | Motor |
| C410 | Rows Set | Ordre de files | Motor |
| C421 | Rows Set | Afegir fila | Motor |
| C422 | Rows Set | Eliminar fila | Motor |
| C510 | Data Value | Afegir valors absents (*Add missing*) | Motor |
| C520 | Data Value | Eliminar valors absents (*Remove missing*) | Motor |
| C530 | Data Value | Actualitzar valors sense absents (*Update value not involving missing*) | Motor |
| C610 | Storage | *Storage location* | MLEvol |
| C621 | Storage | *Format type* | MLEvol |
| C622 | Storage | *Format configuration* | MLEvol |
| C710 | Storage | *Horizontal* | MLEvol |
| C720 | Storage | *Vertical* | MLEvol |

Notes:

- **C100.** Al paper era *Metadata*: informació sobre el dataset com a tot
  (font, llicència, format de fitxer, delimitador, partició train/test,
  característiques temporals). MLEvol el fa servir per als canvis de
  significat interns (*Semantics (Internal)*), i C000 per als externs. El
  nom definitiu és pendent del director.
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
