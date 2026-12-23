# Arquitectura — HF Dataset Version Analysis
 
 ----

## 1. Què fa aquest projecte i per què

> **Com canvien els datasets publicats a Hugging Face d'una versió a la
> següent, i amb quina freqüència apareix cada tipus de canvi?**

El motiu: molts sistemes d'aprenentatge automàtic (ML) s'entrenen amb datasets de tercers. Si el mantenidor del dataset reanomena una columna, afegeix files o reescala una variable, el pipeline de qui el consumeix pot fallar o, pitjor, seguir funcionant amb dades que ja no són les que esperava. Hugging Face no obliga a versionar ni a documentar els canvis, per tant no hi ha manera barata de saber què ha canviat.

El projecte construeix un **pipeline automàtic** que:

1. Agafa una **mostra aleatòria** de tota la població de datasets de HF (~1 milió).
2. Detecta quins tenen **més d'una versió real** (la gran majoria no en tenen: es publiquen un cop i no es toquen més).
3. Per a aquests, n'extreu la **seqüència de versions**.
4. Compara versions consecutives i **classifica cada diferència** segons una taxonomia de canvis definida pel director i grup d'investigació.
5. Carrega els resultats en un **esquema en estrella** (DuckDB + dbt), que es
   consulta amb una **interfície web** publicada (secció 10).

---

## 2. Conceptes previs

### 2.1 Un "dataset" de Hugging Face és un repositori Git

[Hugging Face Hub](https://huggingface.co) és una plataforma on es
publiquen models i datasets d'ML. Cada dataset és un **repositori Git** complet, amb identificador `propietari/nom` i conté els fitxers de dades,
la documentació i metadades. Com qualsevol repositori Git, té:

- **Commits**: cada pujada de fitxers és un commit, amb data i autor.
- **Branques** (`branches`): com a mínim `main`, que és l'única que es mira.
- **Tags**: etiquetes que el mantenidor posa a un commit concret (p.e.
  `v1.0`). Són l'única manera explícita de marcar una "versió", i molt
  pocs datasets les fan servir.

Un mateix repositori pot contenir molts fitxers de dades (particions
`train`/`test`, un dataset gran partit en trossos, subconjunts per idioma...).
La secció següent explica com s'organitzen.

### 2.2 Subsets, splits i shards: com es reparteix un dataset en fitxers

Les dades d'un dataset del Hub s'organitzen en tres nivells:

- **Subset** (o *config*): una part del dataset amb les seves pròpies
  columnes, p.e. un subset per idioma (`ca`, `es`...). La majoria de
  datasets en tenen un de sol, que es diu `default`.
- **Split** (partició): la divisió per a l'aprenentatge automàtic, com
  `train`, `validation` o `test`. Totes les files d'un split tenen les
  mateixes columnes.
- **Shard** (tros): **un fitxer que només conté una part de les files d'un
  split**. Quan un split és massa gran per a un sol fitxer, es parteix en
  diversos fitxers amb les mateixes columnes, i cadascun guarda un bloc de
  files consecutives. Unint els shards en ordre es recupera el split sencer.

Exemple: un split `train` de 3 milions de files partit en 3 shards, i un
split `test` petit, en un sol fitxer.

```
data/train-00000-of-00003.parquet   files 1 a 1.000.000
data/train-00001-of-00003.parquet   files 1.000.001 a 2.000.000
data/train-00002-of-00003.parquet   files 2.000.001 a 3.000.000
data/test-00000-of-00001.parquet    tot el split test
```

`00001-of-00003` vol dir "shard número 1 (es compta des de 0) d'un total
de 3". És el format de la llibreria `datasets` i de la conversió automàtica
a parquet del Hub.

**Per al projecte, un repositori és un dataset**. Subsets,
splits i shards són maneres de repartir-lo en fitxers, com ho poden ser un
CSV per any o un fitxer per document. A la Fase 2, tots els fitxers de dades
del repositori, de qualsevol dels formats de la llista, s'uneixen en ordre i
es comparen com un sol dataset: si la versió nova reparteix les mateixes
files en més o menys fitxers, no surt cap canvi. Per a cada versió:

- **Documents JSON.** Un `.json` només és dades si és una llista de
  registres (`[{...}, {...}]`). Qualsevol altre (p.e. `croissant.json` o
  `dataset_metadata.json`) és un document: no compta per a l'elegibilitat ni
  es descarrega (secció 7.3), i si arriba al motor, no es llegeix i compta
  com a fitxer ignorat (secció 9.2).
- **Columnes diferents.** Si els fitxers no tenen tots el mateix conjunt de
  columnes (taules diferents, o camps opcionals), la versió no es compara:
  la comparació queda amb l'estat `mixed_columns`.
- **Files repetides entre fitxers.** Si un fitxer repeteix files d'un altre
  més gran (p.e. un `overall` amb les files de tots els fitxers per
  categoria), s'ignora el més petit. Els fitxers es recorren de més files a
  menys i es conserva cada fitxer que no comparteix cap fila amb els ja
  conservats. Les repeticions dins d'un mateix fitxer són dades.
- **Formats diferents.** Cada format es prepara pel seu compte (el CSV
  decideix el tipus pels valors; parquet i JSON ja el porten) i després
  s'uneixen. Una columna numèrica en un format és numèrica a la taula unida
  si tots els seus valors, de tots els formats, són números; si no, text.

### 2.3 Git LFS i el "clon bare" sense contingut

Els fitxers grans es guarden amb **Git LFS** (Large File Storage): el
repositori Git només conté un **punter** de text de ~130 bytes per
fitxer, i el contingut real viu en un magatzem a part.

Això ens permet una tècnica clau del projecte:

```
git clone --bare --filter=blob:none --depth=<commits + 1> https://huggingface.co/datasets/<id>
```

- `--bare`: no crea còpia de treball (no hi ha fitxers desplegats).
- `--filter=blob:none`: no baixa el contingut de cap fitxer, només els
  commits i els arbres (la llista de fitxers de cada commit).
- `--depth`: tot l'historial de la branca principal (com a màxim 500
  commits, decisió T-54), més un. Sense `--depth`, el clon d'alguns
  repositoris falla sempre; amb la profunditat exacta, no.

Com que el clon té els arbres, també dona els fitxers de cada versió (`git
ls-tree`) amb l'identificador del seu contingut: el del punter, en un fitxer
de LFS, que canvia quan canvia el fitxer.

Requereix `git` instal·lat al sistema.

### 2.4 L'API de Hugging Face (`huggingface_hub`)

Llibreria Python oficial. Les crides que fem servir:

| Crida | Per a què | On |
|---|---|---|
| `HfApi.list_datasets` | Recórrer tota la població de datasets | Fase 0 |
| `list_repo_refs` | Tags i branques d'un repositori | Fases 0, 1, 2 |
| `list_repo_commits` | Historial de commits (branca per defecte) | Fase 0, i Fase 1 per a les dates dels tags |
| `list_repo_tree` | Fitxers d'una revisió, amb la mida real (LFS resolt) | Fases 1 i 2 |
| `hf_hub_download` | Descarregar un fitxer concret a una revisió concreta | Fase 2, validació |

Totes necessiten un **token** de HF (rol "Read" és suficient), que es
llegeix de la variable d'entorn `HF_TOKEN` (fitxer `.env`).

Detall que sorprèn: `list_repo_tree` retorna un **generador**; la
petició HTTP es fa en iterar-lo, no en cridar-lo. Per això el codi el
consumeix sencer (`list(...)`) dins de la funció de reintent (vegeu 2.5).

### 2.5 Límits de l'API: errors 429 i 403

- **429 Too Many Requests**: HF limita les peticions per segon. Sense
  reintents, una execució de 1000 datasets va perdre el 59% de la mostra.
  Solució: reintentar amb espera exponencial (10s, 20s, 40s...) més un
  soroll aleatori ("jitter") perquè els threads no reintentin tots alhora.
- **403 Forbidden**: el dataset és *gated* (cal acceptar condicions a la
  web) o privat. És permanent: no es reintenta. Aquests datasets
  s'exclouen dels càlculs de proporcions però es compten a part.

Tota la lògica és a `src/errors.py`; la justificació completa, a
`docs/decisions_tfg.txt` (T-02).

### 2.6 La taxonomia de canvis

El director amb el seu grup de recerca va definir una
taxonomia dels tipus de canvi elementals que pot patir un dataset tabular.
El magatzem segueix la **versió v0.2** (desembre de 2026, decisions T-63 i T-69), que
té quatre **dimensions**: *Related Information* (les metadades: C000 i
C100), *Schema* (columnes i les seves característiques), *Instances* (files i
valors) i *Storage* (on i com es guarden les dades). A sota de cada dimensió
hi ha categories de nivell 1, 2 i 3; l'antiga *perspectiva* és la categoria
de nivell 1. Cada tipus té un codi:

| Codi | Canvi (v0.2) | Dimensió | Categoria de nivell 1 |
|---|---|---|---|
| C210 | Columns order | Schema | Columns Set (C200) |
| C221 | Extra column | Schema | Columns Set (C200) |
| C222 | Absent column | Schema | Columns Set (C200) |
| C223 | Renamed column | Schema | Columns Set (C200) |
| C311 | Categorical column type | Schema | Column Characteristics (C300) |
| C312 | Allowed categorical column values | Schema | Column Characteristics (C300) |
| C321 | Numerical column type | Schema | Column Characteristics (C300) |
| C322 | Allowed numerical column values | Schema | Column Characteristics (C300) |
| C323 | Numerical column format (coma decimal, notació científica) | Schema | Column Characteristics (C300) |
| C410 | Rows order | Instances | Rows Set (C400) |
| C421 | Extra row | Instances | Rows Set (C400) |
| C422 | Absent row | Instances | Rows Set (C400) |
| C510 | Extra missing value | Instances | Data Value (C500) |
| C520 | Absent missing value | Instances | Data Value (C500) |
| C530 | Value update not involving missing | Instances | Data Value (C500) |

Les categories de nivell 2 i el detall de cada codi són a
`docs/taxonomy.md`.

Abast del motor d'aquest projecte: **detecta els 15 codis tabulars**
(C210–C530). C100 no el classifica (decisió T-14), i la taxonomia només
té sentit sobre **fitxers tabulars** (files i columnes): àudio, vídeo,
imatges o tensors queden fora de la classificació. La taxonomia classifica
el *dataset*, no l'ús que se'n fa: no sap quina columna és el "target"
d'un model.

Els canvis de la resta de fitxers (la fitxa, la llicència, on i en quin
format es guarden les dades) els detecta l'eina de MLEvol, amb 7 codis:
C000 i C100 (*Related Information*) i C610, C621, C622, C710 i C720
(*Storage*). C621 i C622 són a sota de C620 (*Storage format*), com a l'arbre
de la v0.2. Arriben al magatzem pel mateix
`change_classification.csv`, i la seed `warehouse/seeds/taxonomy.csv` té
els **22 codis** (15 + 7, decisió T-48). La llista completa, a
`docs/taxonomy.md`.


### 2.7 Census Income: el cas de referència

Per saber si el nostre detector encerta, ens cal un cas on algú ja hagi
etiquetat els canvis a mà. El paper del director ho fa amb el dataset
**Census Income**: compara l'original (**D0**) amb 9 còpies publicades per 
altres persones(**D1-D9**) i marca a mà quins codis presenta cadascuna (Taula 1 del
paper). D1-D7 són a Hugging Face; D8 i D9 no, i queden fora d'abast.
Aquesta taula és el nostre **ground truth** (veritat de referència).
Atenció: D1-D7 són repositoris independents comparats contra D0, no
versions successives d'un mateix repositori.

---

## 3. Vocabulari propi del projecte

Termes que defineix aquest codi:

| Terme | Què vol dir | On es defineix |
|---|---|---|
| **Fitxer substantiu** | Fitxer amb dades reals, no metadades ni documentació. Es decideix per la ruta i l'extensió (secció 7.3). | funció `is_substantive_path` |
| **Fitxer de dades tabular** | Fitxer substantiu i tabular (d'un dels formats de `config/formats.toml`). És el que fa elegible un dataset i el que compara el motor. | funció `is_tabular_data_path` |
| **Commit tabular** | Commit que modifica almenys un fitxer de dades tabular. Cal el clon per saber-ho: sense clon, no compta. | funció `is_tabular_commit` |
| **Candidat** | Dataset de la mostra amb algun fitxer de dades tabular a la versió actual: l'únic al qual es llisten els commits. Es clona si té com a màxim 500 commits i aquests estan separats per més de 24 hores o té ≥2 tags (secció 7.2). | funció `classify_dataset` |
| **Sessió de treball** | Grup de commits tabulars propers en el temps: ordenats per data, en comença una de nova quan dos consecutius estan separats per **més de 24 hores** (`MIN_SUBSTANTIVE_GAP_HOURS`, decisió T-53). Evita comptar com a versions diferents els 5 commits que una eina de pujada fa en 10 minuts. És el mateix llindar que fa servir l'eina de MLEvol, i cada execució el desa a `funnel_summary.json` (`session_gap_hours`). Hi ha una sola implementació, compartida per totes les fases. | agrupat en la funció `cluster_commit_times` |
| **Dataset elegible** | Dataset amb ≥2 versions reals, i per tant estudiable: compleix el Criteri A o el B, i les dades tabulars canvien entre dues de les seves versions seguides (secció 7.2, decisió T-56). | definit a la funció `classify_dataset` |
| **Criteri A** | ≥2 tags i ≥2 commits tabulars. | funció `find_versions` |
| **Criteri B** | Commits tabulars de la branca principal repartits en ≥2 sessions. | funció `find_versions` (sessions: `session_end_commits`) |
| **Versió** | Criteri A: cada tag. Criteri B: cada sessió (representada pel seu commit més recent). Només es fan servir les 10 més recents (`MAX_VERSIONS`, decisió T-55). | extracció a `version_extractor.extract_versions_for_dataset` |
| **Unitat de canvi** | Què es compara a la Fase 2: cada versió contra la següent. Criteri A: cada tag contra el tag següent. Criteri B: el final de cada sessió contra el final de la sessió següent. | funció `version_pairs` |
| **Fitxer tabular** | D'un dels formats de l'execució (els de `config/formats.toml`, per defecte `.csv`, `.tsv`, `.parquet`, `.jsonl` i `.json`, o els de `--formats`) i que no sigui metadada (carpetes com `meta/` a qualsevol nivell, manifests, índexs...; decisió T-58). L'únic tipus que es descarrega i es compara. Si una versió en té de més d'un format, tots formen el dataset (decisions T-36, T-42 i T-44). | es defineix a la funció `diffengine.datafiles.is_tabular_path` |
| **Shard** | Fitxer amb només una part de les files d'un split. |  |
| **Dataset** | Un repositori del Hub. A la Fase 2, tots els seus fitxers tabulars s'uneixen en ordre i es comparen com un de sol, si tenen les mateixes columnes (secció 2.2, decisions T-37 i T-44). | funció `diffengine.datafiles.dataset_files` |


### Identificadors que es troben al codi i als documents

- **Fase 0 / 1 / 2 / 3**: les etapes del pipeline (secció 6).
  Els missatges de log "FASE 1/2/3" dins de `run_sampling` són passos
  interns de la Fase 0 (mostreig, classificació, escriptura).
- **US-xxx**: històries d'usuari de la planificació a Taiga. P.e. US-302 =
  detecció real de fitxers modificats.
- **M-xx, T-xx, A-xx**: decisions metodològiques, tècniques i d'abast,
  a `docs/decisions_tfg.txt`.

---

## 4. Posar-ho en marxa

Passos complets (token, `.env`, Docker) al `README.md`. Resum:

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
echo "HF_TOKEN=hf_..." > .env          # token de HF amb rol "Read"

python src/run_pipeline.py --sample-size 50 --threads 4 --seed 42 --max-scanned 5000  # prova ràpida
python src/run_pipeline.py --sample-size 2000 --threads 4 --seed 42                    # execució real
python src/build_warehouse.py --run-dir data/run_1                                     # afegeix una execució al magatzem (Fase 3)
```

- Cal `git` al sistema (la imatge Docker ja l'inclou).
- La Fase 3 fa servir el `dbt` del mateix entorn (`requirements.txt`) i
  s'executa des de l'arrel del repositori (secció 10).
- Sense arguments, els scripts mostren l'ajuda i surten, perquè una
  crida accidental no engegui una execució de diverses hores.
- Una execució real de 2000 datasets recorre tota la població de HF:
  compta amb hores, no minuts.

---

## 5. Estructura del repositori

```
src/                Codi del pipeline: un script per fase
  diffengine/       El motor de detecció de canvis, com a paquet de Python (docs/validacio_census_income.md, secció 1)
  figures/          Les figures de la memòria
config/             formats.toml: els formats tabulars (T-36, T-44)
warehouse/          Magatzem de la Fase 3: projecte dbt sobre DuckDB (secció 10)
ui/                 Interfície de consulta (Streamlit, en anglès): quatre pàgines de només lectura sobre la capa gold
web/                La pàgina publicada (Vercel): la mateixa interfície al navegador (stlite) i les dades per descarregar
tests/              Tests automàtics (pytest), sense xarxa; fixtures/run_sample/ és una execució sintètica
data/               Resultats de les execucions (secció 11)
docs/               Documentació (ordre de lectura: docs/README.md)
```

### 5.1 Fitxers del pipeline (`src/`)

| Fitxer | Què fa |
|---|---|
| `run_pipeline.py` | **Orquestrador.** Crea una carpeta nova per a l'execució i encadena les Fases 0, 1, 2 i 3. |
| `eligibility_scan.py` | Fase 0 (mostra aleatòria i elegibilitat) i Fase 2 (classificació de canvis dels elegibles). Conté també el clon de git i el criteri de quins fitxers compten. |
| `version_extractor.py` | Fase 1: la llista ordenada de versions de cada elegible, amb data, autors i mida. |
| `errors.py` | Reintents davant els límits de l'API, classificació dels errors i registre de fallades a `failures.csv`. És una llibreria que es fa servir totes les fases. |
| `timing.py` | La durada de cada fase (`PhaseClock`, `format_duration`). |
| `validate_census_income.py` | Valida el motor amb la Taula 1 del paper (Census Income). |
| `build_warehouse.py` | Fase 3: afegeix una carpeta d'execució al magatzem compartit, `data/warehouse/hf_changes.duckdb` (`--run-dir`), hi afegeix els codis de metadades de l'eina de MLEvol (`--metadata-dir`), o el torna a fer amb tot (`--rebuild`). |
| `reprocess_runs.py` | Torna a passar per les Fases 0-2 les mostres de les execucions fetes amb un altre criteri d'elegibilitat, cadascuna en una carpeta nova (T-60). Es pot aturar i reprendre. Fa crides a Hugging Face. |
| `export_star.py` | Copia la capa gold del magatzem a `web/data/` (un DuckDB i un zip de CSV), que és el que es publica (T-50). |
| `figures/` | Figures de la memòria: un mòdul per figura, que llegeix un mart; `make_all.py` les fa totes a `docs/figures/`. Una figura de més de 100 Mpx es desa per franges (T-66) |
| `diffengine/` | El motor: compara dues versions d'un dataset en 5 passos. `engine.py` n'és l'índex. |


### 5.2 Tests (`tests/`)

Un fitxer per mòdul. L'API de Hugging Face sempre se simula: cap test necessita
xarxa ni token. `conftest.py` afegeix `src/` al camí d'importació.

| Fitxer | Comprova |
|---|---|
| `test_eligibility_scan.py` | Mostreig, criteri de fitxers, elegibilitat, embut i Fase 2 |
| `test_version_extractor.py` | Versions per tags i per sessions |
| `test_run_pipeline.py` | L'orquestrador i la carpeta de cada execució |
| `test_errors.py` | Reintents i classificació d'errors |
| `test_validate_census_income.py`, `test_census_income_labels.py` | Puntuació contra el paper i transcripció de la Taula 1 (`fixtures/`) |
| `test_diffengine_regressions.py` | El motor amb casos reals i coneguts, un test per cas |
| `test_diffengine_datafiles.py`, `test_diffengine_pairs.py`, `test_diffengine_load.py` | Passos 1 i 2 del motor |
| `test_warehouse_history.py` | El magatzem incremental amb dbt: quina execució guanya, les d'un altre criteri queden fora, tornar a carregar, i els codis de MLEvol se sumen als del motor (T-49, T-60) |
| `test_reprocess_runs.py` | Quines mostres s'han de refer, amb quins datasets, i com es reprèn una que es va aturar (T-60) |
| `test_warehouse_metadata_codes.py`, `test_warehouse_seed.py`, `test_warehouse_bins.py` | Els codis de MLEvol i la seva evidència (T-48), la seed i els intervals k-means |
| `test_ui.py`, `test_export_star.py` | Les quatre pàgines de la interfície (`AppTest`) i el que es publica |

### 5.3 Infraestructura

| Fitxer | Per a què |
|---|---|
| `requirements.txt` | Dependències amb versió fixada |
| `ruff.toml` | Regles de lint |
| `config/formats.toml` | Els formats tabulars (decisions T-36 i T-44). `docker-compose.yml` el munta a sobre del de la imatge, de manera que es pot canviar sense reconstruir-la. Per a una execució, `--formats` el substitueix (decisió T-42) |
| `Dockerfile`, `docker-compose.yml` | Imatge per executar el pipeline sense instal·lar res; `docker-compose` hi defineix un servei per script (`run-pipeline`, `eligibility-scan`, `version-extractor`, `warehouse`) i un per a la interfície (`ui`, que no necessita `.env`) |
| `.github/workflows/ci.yml` | A cada push i pull request: lint, tests, `dbt build` amb la fixture i construcció de la imatge |
| `.github/workflows/docker-publish.yml` | Publica la imatge a GHCR quan es crea un tag `vX.Y.Z` |
| `vercel.json`, `.vercelignore`, `web/build.mjs` | La pàgina publicada: Vercel executa `node web/build.mjs`, que copia `web/` i `ui/` a `dist/` (secció 10.4) |

**Detalls a tenir en compte:**

- **La Fase 2 viu a `eligibility_scan.py`, no a `diffengine/`.** El motor
  sap comparar dues revisions; *quines* es comparen ho diuen les versions
  de la Fase 1.
- **Només les CLI demanen `HF_TOKEN`** (`require_token`, a `run_pipeline.py`,
  `eligibility_scan.py` i `reprocess_runs.py`): importar els mòduls no el
  demana, i els tests no fan cap crida real.

---

## 6. Visió general del pipeline

```
 Població HF (~1M datasets)
        │
        ▼
 FASE 0  Mostreig i elegibilitat          eligibility_scan.run_sampling
        │  mostra aleatòria de N (2000 p.e.) → quins tenen ≥2 versions amb canvis a dades tabulars
        │  sortida: eligibility_report.csv, funnel_summary.json
        ▼
 FASE 1  Extracció de versions            version_extractor.run_extraction
        │  per a cada elegible: llista ordenada de versions amb data,
        │  autors i mida.  sortida: versions.csv
        ▼
 FASE 2  Classificació de canvis          eligibility_scan.run_classification
        │  per a cada elegible: compara cada versió de versions.csv amb
        │  la següent, el dataset sencer → codis de la taxonomia
        │  sortida: change_classification.csv, comparison_status.csv
        ▼
 FASE 3  Magatzem de dades                build_warehouse.load_run
           dbt build: afegeix la carpeta a les execucions anteriors →
           mostra actual → esquema en estrella → marts
           sortida: data/warehouse/hf_changes.duckdb (fora de la carpeta)
```

Les Fases 1 i 2 només treballen amb els elegibles (aproximadament una desena de 2.000), no
amb tota la mostra. És el que fa viable descarregar contingut.

Opcions útils: `--input-csv <report>` salta la Fase 0 i fa servir un report
existent; `--skip-version-extraction` omet la Fase 1 i, per tant, la 2 (que
compara les versions de la Fase 1); `--skip-classification` omet la Fase 2;
`--skip-warehouse` omet la Fase 3; `--max-scanned` limita el recorregut (només
per a proves, perquè esbiaixa la mostra). La Fase 3 només es fa si la carpeta
té tots els fitxers de les Fases 0-2: amb `--input-csv` o amb alguna fase
saltada, no hi és. Si falla dbt, les Fases 0-2 ja són a la carpeta i
l'execució acaba igualment.

**Reprendre la Fase 2.** Si l'execució s'atura a mitges de la Fase 2 (p.e.
`run_1`, en tancar-se la sessió), `eligibility_scan.py --classify-versions
data/run_<id>/versions.csv --resume` la continua a la mateixa carpeta: els
datasets que ja tenen files a `comparison_status.csv` no es tornen a comparar,
i el que s'estava comparant es compara de nou. Cal donar-li els mateixos
`--max-dataset-mb`, `--max-memory-mb`, `--min-distribution-distance` i
`--formats` que a l'execució. Les durades de les Fases 1 i 2 no arriben a `funnel_summary.json`:
són al log. Si una descàrrega queda penjada (a `run_1`, un fitxer servit per
Xet va estar 6 h sense avançar), es pot reprendre amb `HF_HUB_DISABLE_XET=1`:
`huggingface_hub` baixa llavors per HTTP, amb el temps d'espera i els
reintents habituals. No és el valor per defecte del pipeline.

**Temps.** Cada fase es cronometra (`timing.PhaseClock`): en acabar-ne una,
el log diu quant ha durat i l'acumulat, i el resum final té una taula amb
totes les fases (les saltades hi surten com a «saltada»). Les durades, en
segons, queden també a `funnel_summary.json`: `duration_sampling_s` i
`duration_eligibility_s` (Fase 0, també quan `eligibility_scan.py`
s'executa sol), `duration_versions_s` (Fase 1), `duration_classification_s`
(Fase 2) i `duration_total_s` (Fases 0 a 2). La Fase 3 només surt al log,
perquè llegeix aquest fitxer.

---

## 7. Fase 0 — Mostreig i elegibilitat

Codi: `eligibility_scan.py` (`run_sampling`). Objectiu: estimar quina
proporció de datasets de HF té més d'una versió real **de dades tabulars**,
i obtenir-ne la llista dins de la mostra.

### 7.1 Mostreig per reservori

No es poden processar ~1M datasets (límits de l'API, secció 2.5), i
agafar els més populars esbiaixaria el resultat. Per això es pren una
**mostra aleatòria uniforme** amb l'algorisme de reservori (algorisme R
de Vitter, `reservoir_sample_dataset_ids`):

1. Els primers N elements entren directament al reservori.
2. Per a l'element n-èsim (n > N), es tria un enter aleatori `j` entre
   0 i n-1; si `j < N`, l'element substitueix la posició `j`.

Cada dataset acaba amb la mateixa probabilitat N/total de ser escollit, i
la memòria és O(N): mai es carrega la població. Cal recórrer-la sencera
(un sol pas, paginat per l'API). `--max-scanned` talla el recorregut i
**esbiaixa** la mostra (l'API no retorna els datasets en ordre aleatori):
només per a proves. `--seed` fa el mostreig reproduïble.

**Mida de la mostra** (decisió A-01): cada execució agafa 2.000 datasets.
Amb la proporció d'elegibles observada (p = 7,14% a `run_1`), la mida
necessària per a un marge d'error E al 95% és n = 1,96²·p·(1-p)/E²:

| Marge d'error | n necessària |
|---|---|
| ±1,1 punts | ~2.000 (una execució) |
| ±0,5 punts | ~10.200 |
| ±0,3 punts | ~28.300 |

Les execucions s'acumulen al magatzem (secció 10): la mostra és la unió de
totes, i el marge baixa amb cada una.

### 7.2 Decidir l'elegibilitat (`classify_dataset`)

Un dataset és elegible si té almenys dues versions (els tags, Criteri A,
o les sessions de commits, Criteri B) i les seves dades tabulars no són
idèntiques en totes. Es decideix en dos passos, del més barat al més car:

- **Descartar sense clonar** (punts 1 a 3): amb crides a l'API, queden fora
  els que no tenen dades tabulars, els repositoris automàtics i els que
  segur que no poden tenir dues versions. Només estalvia clons: aquí
  encara no se sap quins fitxers toca cada commit.
- **Decidir amb el clon** (punts 4 i 5): el clon diu quins commits toquen
  dades tabulars; d'aquí surten les versions (`find_versions`), i alguna
  ha de canviar les dades de l'anterior.

Si un dataset queda fora en un punt, el motiu queda al report
(`eligibility_reason`) i no es fa cap punt més. L'embut del magatzem
(`mart_funnel`) compta quants s'aturen a cada filtre (punts 2 a 5).

1. **Quantes marques de versió té?** `list_repo_refs` (una crida a l'API)
   dona el nombre de tags, que fan falta per al Criteri A, i queden al
   report. No filtra. La mateixa crida dona les branques, que només són una
   dada del report: no intervenen en cap criteri (decisió T-52).
2. **La versió actual té dades tabulars?** `read_current_version` (una
   crida a l'API, uns 0,2 s, sense clonar) dona la llista de fitxers. Dels
   `.json` i `.jsonl` se'n mira el principi, per saber si són taules o
   documents (`json_documents`, secció 7.3): els documents no són dades.
   `tabular_file_share` compta els fitxers de dades (sense metadades ni
   documentació, secció 7.3) i quina proporció són tabulars. Si no hi ha
   cap fitxer de dades tabular, el dataset no és elegible i no es llisten
   els commits ni es clona. Aquestes dues xifres queden al report
   (`num_data_files`, `tabular_file_share`); només es tenen per als
   candidats. Les metadades del dataset (`created_at`, `license` i
   `downloads` dels últims 30 dies) surten del mateix llistat del mostreig
   (`listing_metadata`, la llicència de les etiquetes `license:*`), sense cap
   crida més: es tenen per a tota la mostra, també per als restringits.
3. **Pot tenir dues versions?** `list_repo_commits` (una crida a l'API)
   dona tots els commits de la branca principal, que queden al report
   (`num_commits`). Encara sense clonar:
   - Amb **més de 500 commits** (`MAX_COMMITS`), el dataset queda fora
     (`too_many_commits`). Castaño et al. (2025, §4.2.1) fan el mateix amb
     els models de Hugging Face, per no esbiaixar les distribucions amb
     repositoris d'actualitzacions automàtiques o massives (decisió T-54).
   - Amb **menys de 2 commits, o tots dins de 24 hores i menys de 2 tags**
     (`may_have_versions`), cap criteri es pot complir (`one_session`):
     els dos demanen 2 commits tabulars, i el B, dos commits separats per
     més de 24 hores. Es fa servir l'interval entre el commit més antic i
     el més nou, no les dates del llistat (`createdAt` pot ser posterior al
     primer commit). En la prova de T-56, s'estalviaven el 79% dels clons
     sense perdre cap elegible (decisió T-56).
4. **Els commits toquen dades tabulars prou vegades?** `bare_clone` fa el
   clon sense contingut, amb tot l'historial (secció 2.3), i, per a cada
   commit, `get_changed_files` mira en local quins fitxers toca (`git
   show`). Un commit compta si toca algun fitxer de dades tabular
   (`is_tabular_commit`, secció 7.3); un commit que només toca documents
   JSON no compta. Es compleix:
   - **Criteri A**: ≥2 tags i ≥2 commits tabulars; o
   - **Criteri B**: els commits tabulars formen ≥2 sessions (separades
     per més de 24 hores). Els commits són els de la branca principal, i
     d'aquí surten també les versions de la Fase 1.

   `find_versions` decideix el criteri i en dona les versions. Si no se'n
   compleix cap, `no_tabular_commits`. El clon es prova 3
   vegades (esperant 15 i 45 s); si falla les 3, el dataset queda com a
   error (`CloneFailed`), no com a no elegible: sense clon no se sap quins
   commits són tabulars.
5. **Les dades tabulars canvien entre dues versions?** Amb el mateix clon,
   les versions que farà la Fase 1 (`find_versions`): el commit de cada
   tag (`tag_commits`, el commit al qual apunta un tag anotat, T-46) o
   l'últim commit de cada sessió (`session_end_commits`). Les troba totes,
   i queden al report (`num_versions`), però només en mira les 10 més
   recents, les que es compararan (secció 8). Els fitxers de cada versió
   surten del clon (`read_tree`, `git ls-tree`), sense descarregar res, i
   `has_tabular_change` aplica la regla de la Fase 2
   (`pairs.pair_datasets`): cal una parella de versions seguides, amb
   commits diferents, on totes dues tinguin fitxers del dataset i els
   fitxers o el seu contingut canviïn. Si no n'hi ha cap,
   `no_tabular_change` (decisió T-56). Abans, aquests datasets eren
   elegibles i la Fase 2 no en podia comparar cap parella
   (`identical_content`, `absent_old`, `absent_new`, `no_data` o dos tags
   al mateix commit). Abans de decidir, es miren també els JSON de
   les versions comparades que no són a la versió actual
   (`older_json_documents`, secció 7.3). Si git falla en aquest pas, o un
   tag no és a l'historial de la branca principal (el clon no el porta),
   el pas no exclou el dataset.

   Els commits tabulars dels elegibles no s'escriuen: `run_sampling` els
   retorna en memòria i `run_pipeline.py` els passa a la Fase 1.

   **El que no es pot saber sense descarregar.** Els punts 4 i 5 no
   preveuen els límits del motor: un dataset massa gran (`too_large`),
   fitxers amb columnes diferents (`mixed_columns`) o fitxers que no es
   poden llegir (`parse_failed`). Aquests datasets són elegibles, i la Fase
   2 en deixa l'estat a `comparison_status.csv`.

   **Cost.** Gairebé tota la mostra demana la llista de fitxers, i els que
   tenen dades tabulars llisten els commits (uns 0,4 s). Gràcies al punt 3,
   només es clonen els que poden tenir dues versions. El clon amb tot
   l'historial pesa entre 0,1 i 20 MB i triga entre 0,7 i 5 s; mirar els
   fitxers de 6.000 commits en local en triga uns 40 s, però aquests
   datasets ja queden fora al punt 3.


### 7.3 Quins fitxers compten (`is_tabular_data_path`)

Un commit compta si toca un **fitxer de dades tabular**. Això són dues
condicions:

- **És dades, no metadades** (`is_substantive_path`, a sota).
- **És tabular** (`diffengine.datafiles.is_tabular_path`): d'un dels formats de
  `config/formats.toml` (per defecte, `.csv`, `.tsv`, `.parquet`, `.jsonl` i
  `.json`), excepte els JSON de metadades del Hub i de LeRobot. És la mateixa
  definició que fa servir el motor de la Fase 2, de manera que tot dataset
  elegible té alguna cosa que el motor pot comparar. Per deixar un format
  fora de l'estudi, es treu de la llista (decisió T-36). Per a una sola
  execució, `--formats` (p.e. `--formats json,csv`) substitueix la llista, i
  llavors el fitxer no es llegeix: els mateixos formats valen per a totes les
  fases (`use_formats`, decisió T-42).

`is_substantive_path` decideix si un fitxer és dades, en aquest ordre:

1. Metadades (`datafiles.is_metadata_path`, la mateixa regla que el motor,
   decisió T-58) → **no**, sigui quina sigui l'extensió (un `.parquet` dins
   `meta/` és metadada). Ho són:
   - els fitxers dins d'una carpeta `meta/`, `meta_data/`, `_metadata/`,
     `provenance/` o `.github/`, a qualsevol nivell;
   - els JSON de metadades del Hub i de LeRobot (`dataset_info.json`,
     `info.json`, `stats.json`...);
   - els fitxers que descriuen els altres, pel nom sense l'extensió:
     `manifest` (també `manifest_*` o `MANIFEST-*`), `registry`, `index`,
     `checksums`, `sha256sums`, `md5sums` i `meta`. Un nom que només hi
     comença (`manifestos.csv`, `indexed_prices.csv`) són dades, i també
     `metadata.csv`: als datasets d'imatges (`imagefolder`) és la taula.
2. Nom a `NON_SUBSTANTIVE_FILES` (`README.md`, `LICENSE`,
   `.gitattributes`...) o extensió de configuració/documentació (`.md`,
   `.yml`, `.toml`...) → **no**.
3. Extensió de dades coneguda (`.parquet`, `.csv`, `.arrow`, `.npy`,
   `.safetensors`, `.mp4`, `.wav`, `.png`, `.zip`...) → **sí**.
4. Qualsevol altra cosa → **sí** per defecte, i queda registrat al log
   per poder ampliar les llistes.

Es va provar de distingir per mida del fitxer i es va descartar: en
repositoris reals hi ha metadades més grans que les dades. El prefix de
la ruta va ser l'únic senyal consistent (decisió M-04). A `run_1` (amb
la regla d'abans) 3 dels 130 elegibles només tenien metadades com a fitxers
tabulars (`manifest.jsonl`, `registry.json` i 10.778 `meta.json`), i 4 més
en barrejaven amb les dades; d'aquí ve T-58.

#### Els JSON: taula o document (`json_documents`)

Un `.json` pot ser una taula o un document (metadades, un índex, una
configuració), i el nom no ho diu. Per això la Fase 0 en mira el contingut, i
no només l'extensió (decisió T-47):

1. Es prenen els `.json` i `.jsonl` de la versió actual que són tabulars pel
   nom i s'agrupen pel patró de la ruta (`document_pattern`): es queda la
   primera carpeta i el nom del fitxer, les carpetes del mig passen a ser `*`
   i els números, `#`. Els shards (`data/train-00000-of-00003.json` →
   `data/train-#-of-#.json`), un fitxer per element (`web/audits/17.json` →
   `web/*/#.json`) o el mateix fitxer a cada carpeta
   (`objects/Chair/scene.json` → `objects/*/scene.json`) formen un sol grup.
   Les carpetes del mig es van afegir a T-58: abans cada carpeta era un grup,
   i un repositori amb un fitxer per objecte passava de llarg el límit de
   grups.
2. De cada grup es llegeixen els primers 4 KB del primer fitxer, amb una
   petició HTTP Range (`read_prefix`): no es descarrega el fitxer sencer,
   tampoc si és de LFS. Es miren com a màxim 250 grups per dataset
   (`nvidia/earth2studio-assets` en té 247).
3. `datafiles.json_prefix_kind` aplica la mateixa regla que el motor (secció
   9.2): només és una taula una llista d'objectes.

| Principi del fitxer | Exemple | Què és |
|---|---|---|
| `.json` que comença per `[` seguit de `{` | `[{"id": 1, "text": "a"}, …` | Taula |
| `.json` que comença per `{` | `{"model": "bge-m3", "dims": 1024, …` | Document |
| `.json` amb una llista de valors, buida o un valor solt | `["train", "test"]`, `[]` | Document |
| `.jsonl` amb la primera línia que comença per `{` | `{"id": 1}` ↵ `{"id": 2}` | Taula |
| `.jsonl` amb una altra cosa | `[1, 2]` | Document |

Què passa amb un grup que és document:

- **Fase 0:** no compta com a fitxer de dades (`tabular_file_share`), i un
  commit que només toca documents no és tabular. Un repositori amb només
  documents JSON no és elegible. Per exemple, `dekmATtud/consilia-embeddings`
  (run_13) té un `chunks.json` per model, que és l'índex dels embeddings
  binaris.
- **Report:** `num_json_documents` (quants fitxers de la versió actual són
  documents) i `json_documents` (els grups, units per `;`).
- **Fase 1:** a la mida de cada versió, els documents compten com a metadades
  (`split_tree`).
- **Fase 2:** no són fitxers del dataset i no es descarreguen
  (`report_documents` els llegeix del report de la mateixa carpeta).

Els grups que no es miren (més de 250), els que no es poden llegir i els que
no es poden decidir (un fitxer buit o tallat just després de `[`) compten com
a taules. El motor els tornarà a mirar sencers a la Fase 2.

**Versions antigues** (`older_json_documents`, decisió T-57). Al pas 5 de la
secció 7.2, els grups de JSON de les versions comparades que no són a la versió
actual (un fitxer que ja no hi és, o que ha canviat de nom) es miren igual, amb
la petició Range a la seva revisió, dins del mateix límit de 250 grups. Els que
són documents s'afegeixen a `json_documents`, i les fases 1 i 2 tampoc no els
descarreguen. Per exemple, a `huggingface/label-files` les versions antigues
tenen fitxers d'etiquetes amb uns altres noms.

**Limitacions:**

- Els commits tabulars (pas 4 de la secció 7.2) es busquen abans de mirar les
  versions antigues: un commit que només toca un document JSON que ja no és a
  la versió actual compta com a tabular. El pas 5 ja no el compta com a canvi.
- Un `.json` que comença per `[{` però té elements que no són objectes passa
  la Fase 0; el motor el descarta a la Fase 2.
- Una taula en un `.json` amb una altra forma (per columnes, o dins d'una
  clau `data`) es tracta com a document, igual que al motor.

**Sense clon no es pot saber quins fitxers toca un commit**, i llavors no
compta. Abans es mirava el títol del commit ("readme", "typo"...), però un
títol no diu si el fitxer tocat és tabular.


### 7.4 Sortida i mètriques

`write_results` escriu el report per dataset i un resum de l'embut:

- `eligible`: nombre d'elegibles. Amb `ineligible`, `access_restricted`
  (403) i `errors` suma la mida de la mostra.
- `eligible_Criteri_A`, `eligible_Criteri_B`: desglossament per criteri
  (sumen `eligible`).
- `eligible_proportion` = elegibles / (elegibles + no elegibles). Els
  inaccessibles (403) i els errors **no** compten al denominador: no
  sabem si ho serien.
- `eligible_proportion_of_attempts` = elegibles / tots els intents
  (elegibles, no elegibles, inaccessibles i errors).
- `estimated_eligible_in_scanned_population` = `eligible_proportion_of_attempts`
  × `population_scanned`: quants elegibles hi hauria a tota la població
  recorreguda
- `attempts_per_eligible` = tots els intents / elegibles: quants datasets
  cal provar per obtenir-ne un d'elegible. **Serveix per fixar la mostra**:
  per tenir N datasets elegibles, i per tant amb dades tabulars per
  comparar, cal una mostra d'unes N × `attempts_per_eligible`.

L'exemple de `run_1`:

```
eligible                                   136
eligible_proportion                     0.0714   (136/1904)     elegibles / classificats sense error
eligible_proportion_of_attempts         0.0680   (136/2000)     elegibles / tots els intents
estimated_eligible_in_scanned_population 80457   (0.0680 × 1.183.185)
attempts_per_eligible                     14.7   (2000/136)     per a 500 elegibles, ~7.400 intents
```

L'interval de confiança del 95% de la proporció (Wilson) va del 6,07% al
8,39%.

A les execucions de `reprocess_runs.py` no hi ha mostreig:
`sampling_method` diu de quina execució és la mostra
(`same_sample_as_run_<id>`) i `population_scanned` és la d'aquella.

---

## 8. Fase 1 — Extracció de versions

Codi: `version_extractor.py` (`run_extraction`). Per a cada dataset
elegible, la llista ordenada de versions amb data, autors i mida.

El concepte de versió depèn del criteri d'elegibilitat (decisió T-06):

- **Criteri A**: cada tag és una versió. La crida `list_repo_commits` del
  tag en dona el commit (el primer de la llista), la data i els autors. El
  SHA no es pren de `list_repo_refs`: en un **tag anotat** (un objecte de git
  propi, amb missatge) l'API hi dona el SHA de l'objecte tag, que no és cap
  commit de l'historial (`git ls-remote` el mostra com a `refs/tags/v0.4`, i
  el commit com a `refs/tags/v0.4^{}`). Si la crida falla, es guarda el del
  tag, que el Hub també sap resoldre en descarregar (decisió T-46).
- **Criteri B** (la majoria: 129 dels 136 elegibles de `run_1`):
  cada sessió és una versió, representada pel seu commit més recent
  (`build_sessions_from_commits`, mateixa funció de sessions que la
  Fase 0). Les sessions es fan amb els commits tabulars que va trobar la
  Fase 0, que `run_pipeline.py` passa en memòria: no es tornen a llistar ni
  es clona res. Si la Fase 1 s'executa sola (`version_extractor.py
  --input`), es tornen a buscar per a cada elegible (`tabular_commits_of`).

Aquestes versions són les que compara la Fase 2 (secció 9.1).

**Com a màxim 10 versions per dataset** (`MAX_VERSIONS`, decisió T-55).
Ordenades per data, es queden les 10 més recents i es numeren de l'1 al 10
(`order_versions_by_date`); el log diu quantes se n'han deixat. Les etiquetes
no canvien (p.e. `session-3` pot ser la versió 1). El límit surt de l'estudi
previ: el 95% dels elegibles en tenien 10 o menys, però 2 datasets amb més de
20 aportaven el 40% de les parelles. Les versions trobades abans del límit
queden al report (`num_versions`). Per canviar-ho, n'hi ha prou amb la
constant; la Fase 0 hi busca el canvi tabular amb el mateix límit.

Cada fila porta `version_source` (`tag` o `commit_session`) perquè la
confiança no és la mateixa: un tag és una marca deliberada del
mantenidor; una sessió és una inferència.

Altres detalls:
- `approx_size_bytes`: suma de la mida de tots els fitxers de la
  revisió (`list_repo_tree`, una crida per versió; `--skip-size` l'omet).
  La mateixa crida la reparteix (`split_tree`): `data_size_bytes` i
  `n_data_files` són els fitxers del dataset (els que compara la Fase 2), i
  `metadata_size_bytes` i `n_metadata_files`, la resta (README, metadades,
  imatges...).
- `authors`: l'API no distingeix autor de *committer*; és l'únic camp
  disponible.
- Errors parcials (la data d'un tag, la mida d'una versió) no fan perdre
  el dataset: queden al camp `status` (`commit_error`, `size_error`).

---

## 9. Fase 2 — Classificació de canvis

Codi: `eligibility_scan.run_classification` (llegeix `versions.csv`, en
forma les parelles i les compara) i el motor
`src/diffengine/` (**`docs/validacio_census_income.md`**, secció 1). És l'única fase que **descarrega contingut real**,
i per això només s'aplica als elegibles (la classificació de tota la
mostra baixaria centenars de GB).

### 9.1 Què es compara

1. `run_classification` llegeix `versions.csv` (Fase 1) i, per a cada
   dataset, `version_pairs` forma les **unitats de canvi**: cada versió
   contra la següent, per `version_order` (decisió T-23):
   - Criteri A: cada tag contra el tag següent.
   - Criteri B: el commit més recent de cada sessió contra el de la
     sessió següent. Els commits dins d'una mateixa sessió no es
     comparen entre ells.

   Les versions sense commit no es comparen, ni dues versions seguides
   amb el mateix commit (dos tags al mateix commit).
2. `compare_change_units` crida el motor amb les dues revisions de cada
   unitat (`pairs.compare_revisions`). El motor:
   - de cada revisió en treu els **fitxers del dataset**
     (`datafiles.dataset_files`): els fitxers tabulars, amb la mateixa
     regla que l'elegibilitat de la Fase 0 (secció 7.3), de tots els
     formats de la llista (`config/formats.toml` o `--formats`). Els
     documents JSON que va trobar la Fase 0 no en formen part, i no es
     descarreguen;
   - si els fitxers són els mateixos i tenen el mateix contingut, no es
     descarrega res;
   - si no, es descarreguen tots i es llegeixen com un sol dataset per
     revisió (secció 9.2, "Com es llegeix el dataset"), i es comparen.
3. Cada comparació acaba amb un **estat** (`ok`, `identical_content`,
   `absent_old`/`absent_new` si una de les versions no té cap fitxer de
   dades, `no_data` si no en té cap de les dues, `download_failed`,
   `parse_failed`, `too_large`, `memory_error` o `mixed_columns` si els
   fitxers d'alguna versió no tenen totes les mateixes columnes). Una fallada
   de descàrrega no es converteix mai en codis.
   **Límit de memòria** (decisió T-59). La mida dels fitxers no diu quanta
   memòria farà falta: depèn del format (a `run_1`, 511 MB de JSON van
   arribar a 5,6 GB i el sistema va aturar el pipeline). Per això cada
   parella que s'ha de descarregar es compara en un procés fill
   (`diffengine.memory.run_with_memory_limit`, amb `forkserver`). El pare en
   mira la memòria real (RSS, de `/proc`) cada 0,2 s, i si passa de
   `--max-memory-mb` (6.144 MB per defecte) atura el fill: la parella queda
   com a `memory_error` i es continua amb la següent. Si el sistema es queda
   sense memòria abans, el fill és el primer que s'atura (`oom_score_adj` =
   1000), i la parella també queda com a `memory_error`. El límit és sobre la
   memòria real, no sobre la virtual (`RLIMIT_AS`): el procés aturat en tenia
   13,6 GB de virtual per 5,6 GB de real.
   Perquè el pipeline continuï quan el sistema atura el fill, no ha de córrer
   dins del grup de processos d'un altre programa: systemd pot tancar el grup
   sencer (`OOMPolicy=stop`, el cas del terminal de VS Code). Per a una
   execució llarga, val més un servei propi:
   `systemd-run --user --unit=<nom> --working-directory="$PWD" -p OOMPolicy=continue -p MemoryMax=4600M -p MemorySwapMax=0 "$PWD/venv/bin/python" src/eligibility_scan.py ...`
   (`MemoryMax`, una mica per sobre de `--max-memory-mb`). L'estat, amb quants codis té, queda a
   `comparison_status.csv`, també el de les comparacions sense cap codi:
   així es distingeix "sense canvis" de "no s'ha pogut comparar".
4. Les files de cada dataset s'afegeixen a `change_classification.csv` i a
   `comparison_status.csv` en acabar-lo, i el log diu per quina parella va
   (`parella i/n`): si l'execució s'atura a mitges, es conserva el que ja
   s'havia classificat (decisió T-24).

### 9.2 El motor (`diffengine/`)

Compara dues versions d'un dataset en 5 passos. `engine.py` n'és l'índex.

| Pas | Què fa | Mòduls |
|---|---|---|
| 1 | Trobar els fitxers del dataset a cada revisió i decidir si cal comparar-los | `datafiles.py`, `pairs.py` |
| 2 | Llegir el dataset (tots els seus fitxers) i saber el tipus de cada columna | `load.py` |
| 3 | Aparellar columnes i files (3a columnes pel nom, 3b files, 3c columnes pel contingut) | `columns.py`, `rows.py`, `transforms.py` |
| 4 | Detectar els canvis, amb un fitxer per categoria de nivell 1 de la taxonomia: `columns_set.py` (C2xx), `column_kind.py` (C3xx), `rows_set.py` (C4xx), `data.py` (C5xx); `common.py` és el que comparteixen | `detectors/` |
| 5 | Escriure el resultat | `output.py` |

`config.py` té tots els llindars, agrupats pels mateixos passos.

#### Com es llegeix el dataset (pas 2, `load.load_files`)

Un repositori pot tenir diversos fitxers de dades, de formats diferents, i
també fitxers que tenen un format de dades però no ho són. `load_files` en fa
una sola taula per revisió seguint aquest arbre (decisions T-44 i T-45),
cada revisió pel seu compte:

```
fitxers del dataset (pas 1)
  │
  ├─ 1. llegir cada fitxer en un DataFrame
  │      ├─ .csv/.tsv/.parquet/.jsonl que no es pot llegir → parse_failed (tota la versió)
  │      └─ .json que no és una llista de registres       → document: s'ignora
  │                                                         (si és l'únic fitxer → parse_failed)
  ├─ 2. un sol fitxer llegit → és el dataset
  ├─ 3. columnes diferents entre fitxers (el conjunt de noms) → mixed_columns, no es compara
  ├─ 4. mateixes columnes: s'ignora cada fitxer que repeteix files d'un altre més gran
  └─ 5. s'uneixen en ordre; si hi ha formats diferents, cada format es prepara
        pel seu compte i després s'uneixen (el format ja no importa)
```

**Quan un `.json` és dades (pas 1).** El JSON serveix tant per a dades com
per a metadades, i l'extensió no ho diu. Es decideix per l'estructura del
fitxer, sense mirar-ne el nom (`_read_json_records`). La Fase 0 ja aplica la
mateixa regla amb el principi de cada fitxer (secció 7.3), i els documents
que hi troba ja no arriben aquí. El motor la torna a aplicar amb el fitxer
sencer, per als que la Fase 0 no ha pogut mirar:

| Contingut del `.json` | Exemple | Què és |
|---|---|---|
| Una llista d'objectes | `[{"id": 1, "text": "a"}, {"id": 2, "text": "b"}]` | **Dades**: cada objecte és una fila |
| Un objecte, tingui el que tingui a dins | `{"version": "v1", "splits": {"train": 6740, "test": 843}}` | Document |
| Una llista de valors, o buida | `["train", "test"]`, `[]` | Document |
| No és JSON vàlid | | Document |

- Un document no es llegeix: es compta a `n_files_dropped_*` de
  `comparison_status.csv`, i la resta de fitxers es comparen sense ell. Si
  és l'únic fitxer de la versió, la comparació queda `parse_failed`.
- Els `.jsonl` (una línia per registre) són sempre dades.
- No n'hi ha prou que pandas el pugui llegir: `pd.read_json` converteix en
  taula un objecte amb objectes o llistes a dins. Per exemple,
  `dataset_metadata.json` de `sambodhan/misclassified_urgency_dataset`
  (run_12) té valors i un objecte `splits`, i pandas en feia 3 files (una per
  split) i 9 columnes. Com que no tenien les columnes dels parquet, les 5
  comparacions del dataset quedaven `mixed_columns`. Passava el mateix amb
  `publicdata.json` de `qld-coastal-waves-townsville` (run_11).
- Una llista de registres que no té les columnes de la resta de fitxers (p.e.
  una llista d'etiquetes al costat dels parquet) sí que és dades, i la versió
  queda `mixed_columns` (pas 3): no es pot saber pel contingut si és una taula
  auxiliar o una part del dataset.
- **Limitació:** una taula en un `.json` amb una altra forma (per columnes,
  `{"id": [1, 2], "text": ["a", "b"]}`, o dins d'una clau,
  `{"data": [...]}`) es tracta com a document. Es veu a `n_files_dropped_*`.
- **La Fase 1:** el repartiment de la mida entre dades i metadades de
  `versions.csv` (`split_tree`) fa servir els documents de la Fase 0. Un
  document que la Fase 0 no ha pogut mirar hi compta com a dades.

**Columnes diferents (pas 3).** Si els fitxers llegits no tenen tots el
mateix conjunt de columnes (taules diferents al mateix repositori, o la
mateixa taula amb camps opcionals), la versió no es compara: l'estat és
`mixed_columns`.

**Files repetides entre fitxers (pas 4).** Es fa un hash de cada fila amb
els valors normalitzats, que és el mateix en qualsevol format. Els fitxers es
recorren de més files a menys i es conserva cada fitxer que no comparteix
cap fila amb els ja conservats (`files_to_keep`): així un fitxer que agrega
els altres (p.e. `overall`) no duplica les files. Les repeticions dins d'un
mateix fitxer són dades.

**Formats diferents (pas 5).** El CSV decideix el tipus de cada columna pels
valors; parquet i JSON ja el porten. Una columna numèrica en un format és
numèrica a la taula unida si tots els seus valors, de tots els formats, són
números (p.e. `"3"` en un JSON); si no, passa a text.

---

## 10. Fase 3 — Magatzem de dades

Un sol fitxer DuckDB, `data/warehouse/hf_changes.duckdb`, construït amb dbt.
Cada execució s'hi afegeix: les seves files es guarden al costat de les de
les anteriors, que no es tornen a llegir (decisió T-49). La interfície i les
figures només llegeixen la capa gold.

```
bronze  data/run_<id>/*.csv, funnel_summary.json        el que escriu el pipeline (no es toca mai)
  │     warehouse/models/staging/_sources.yml           es llegeix com a text
  ▼
silver  warehouse/models/staging/stg_*.sql              vistes sobre l'execució que es carrega: tipus, snake_case
  ▼     warehouse/models/history/hist_*.sql             les files de totes les execucions carregades (incremental)
        warehouse/models/intermediate/                  la mostra actual (una execució per dataset), mesures,
  ▼                                                     intervals k-means
gold    warehouse/models/marts/core/                    les dues estrelles: versions i datasets (taules)
        warehouse/models/marts/analysis/                marts de consulta (taules)
```

### 10.1 Com es regenera

Des de l'arrel del repositori (les vistes de staging llegeixen els CSV amb
rutes relatives a l'arrel; les taules gold porten les dades a dins):

```bash
python src/build_warehouse.py --run-dir data/<run_id>           # l'afegeix a data/warehouse/hf_changes.duckdb
python src/build_warehouse.py --metadata-dir data/metadata_<id> # hi afegeix els codis de l'eina de MLEvol
python src/build_warehouse.py --rebuild                         # el torna a fer amb tot el de data/
python src/export_star.py                                       # la capa gold, a web/data/ (secció 10.4)
dbt build --project-dir warehouse --profiles-dir warehouse      # fixture sintètica (la de la CI)
```

- `build_warehouse.py --run-dir` fa `dbt build` (models i tests) amb la
  carpeta com a variable `run_dir`. Els models `history` hi afegeixen les
  files de l'execució, o les substitueixen si ja hi eren (delete+insert per
  `run_id`); la resta es torna a calcular. El crida `run_pipeline.py`
  després de la Fase 2. Les proves amb `--max-scanned` van a un magatzem a
  part, `data/warehouse/run_<id>.duckdb`.
- **La càrrega és incremental.** Una execució nova s'afegeix a les que ja
  hi ha i no en substitueix cap: la interfície i la pàgina publicada
  ensenyen sempre la unió de totes.
- **Un sol criteri d'elegibilitat** (decisió T-60). Només es carreguen
  execucions amb el criteri actual (`has_current_criterion`: el mateix
  `session_gap_hours`, `max_commits` i `max_versions` que el codi, que cada
  execució desa a `funnel_summary.json`). `--run-dir` rebutja les altres, i
  `--rebuild` les salta. Per aprofitar-ne la mostra, `reprocess_runs.py` hi
  torna a passar les Fases 0-2 en una carpeta nova.
- `--metadata-dir` afegeix els codis de metadades i emmagatzematge (C000,
  C100, C610, C621, C622, C710, C720) d'una carpeta de l'eina de MLEvol
  (secció 11). Cada codi va a la comparació amb el mateix dataset i els
  mateixos commits; els codis del motor, les versions i els estats no
  canvien. El log diu quants codis no troben cap comparació. Si la carpeta
  porta codis del motor (C2xx-C5xx), es rebutja.
- `--rebuild` carrega les execucions i les carpetes de MLEvol per ordre: de
  cada una, només els models `history`, i les estrelles un cop, amb l'última
  execució. S'escriu al costat i substitueix l'anterior en acabar.
- **Origen** (decisió T-64). Cada execució i cada codi diu qui el va fer:
  `Joan` o `MLEvol`. La seed `run_origins` llista les execucions de MLEvol
  (`run_931`–`run_934`, fetes amb el mateix codi i criteri); una carpeta
  que no hi és és del Joan, i les de codis de metadades (`metadata_<id>`)
  són de MLEvol (macro `origin`). Un codi del motor d'una execució de
  MLEvol és de MLEvol.
- Ni un `dbt build --full-refresh` no buida els models `history`
  (`full_refresh: false`): s'hi perdrien les altres execucions. La seed sí
  que es torna a crear a cada build.
- Variables dbt: `run_dir` (per defecte, `tests/fixtures/run_sample/`) i
  `census_dir` (la validació de Census Income,
  `data/census_income/run_2/`). Variable d'entorn `WAREHOUSE_PATH`: on es
  desa el `.duckdb` (fora de git).
- **DuckDB és suficient per a aquest volum** (decisió T-60). Simulat amb
  `run_1` repetida: amb 26.000 datasets i 5.300 versions, el fitxer
  publicat fa 10 MB, carregar una execució triga 10 s i una consulta, menys
  de 10 ms; amb 10 vegades més, 43 MB, 16 s i menys de 40 ms.

### 10.2 Capes

- **Silver (staging):** una vista per fitxer de bronze (`stg_eligibility_report`,
  `stg_funnel_summary`, `stg_versions`, `stg_change_classification`,
  `stg_comparison_status`, `stg_failures`, `stg_change_evidence`,
  `stg_census_validation`). Hi posa el tipus de cada columna; les dates amb
  zona passen a UTC. `stg_change_evidence` és opcional: el fitxer l'escriu
  l'eina de MLEvol (T-48).
- **History:** una taula incremental per vista de staging (`hist_runs`,
  `hist_eligibility_report`, `hist_versions`...), amb el `run_id` de cada
  fila. `hist_runs` té una fila per execució carregada, amb el dia
  (`snapshot_date`) i el criteri d'elegibilitat. Les carpetes de MLEvol
  només tenen files a `hist_change_classification` i `hist_change_evidence`.
- **Intermediate, la mostra actual:** `int_eligibility_report` té una fila
  per dataset, de l'execució que en sap més: primer les que el van poder
  classificar i, entre aquestes, la més recent.
  `int_repeated_datasets` compara les altres execucions del mateix dataset
  amb la triada (decisió T-77): si no coincideixen, la càrrega avisa.
  `int_versions`, `int_comparison_status` i `int_failures` són les files de
  l'execució triada per a cada dataset. `int_change_classification` i
  `int_change_evidence` hi sumen les de les carpetes de MLEvol (la columna
  `source` dels codis diu si surt d'una execució o d'una carpeta de
  metadades, i `origin`, qui la va fer). Tota la resta del magatzem llegeix aquests
  models, no els de staging.
- **Intermediate, mesures:** `int_version_measures` (una fila per versió, amb les
  mesures i les diferències amb l'anterior), `int_dataset_measures` (una per
  dataset de la mostra) i `int_dataset_bins`, un model Python que
  discretitza les mesures dels datasets amb k-means (scikit-learn, 3
  clústers sobre `log1p` del valor, etiquetats per l'ordre del centre):
  `Few/Medium/Many` per a les descàrregues, sobre tota la mostra, i
  `Low/Medium/High` per a la resta, sobre els elegibles.
- **Gold, dues estrelles** (Star_Versions i Star_Dataset, validades pel
  director i revisades amb els seus comentaris, T-62). Les claus subrogades
  són l'md5 de la clau natural (macro `surrogate_key`). Les taules de fets només
  tenen claus foranes i mesures, i cap clau forana és buida: cada dimensió té
  el membre `Unknown`, amb la clau `'-1'` (`-1` a `dim_time`; macros
  `dimension_key` i `time_key`).

| Model | Gra | Mesures i claus |
|---|---|---|
| `fact_version` | una versió d'un dataset elegible | `conception_days` (des de l'anterior), `lifespan_days` (fins a la següent), `metadata_size_bytes`, `data_size_bytes`, `n_metadata_files`, `n_data_files`, `session_commit_count`, `n_rows`, `n_columns`; claus `dataset_key`, `run_key`, `differences_key`, `commit_time_key`, `version_kind_key`, `version_position_key` |
| `fact_dataset` | un dataset de la mostra | `num_tags`, `num_branches`, `num_commits`, `num_tabular_commits`, `num_versions_found` (les de la Fase 0, abans del límit), `n_versions` (les comparades), mida, fitxers, files i columnes inicials i finals (les de les versions, només dels elegibles); claus `owner_key`, `creation_time_key`, `eligibility_key`, `license_key`, `dataset_profile_key`, `run_key`. `dataset_key` identifica la fila i és la mateixa clau que `dim_dataset` |

| Dimensió | Què és |
|---|---|
| `dim_dataset` | Estrella de les versions. Tota la mostra: autor, creació, elegibilitat (`Si`, `Restringit`, `NoElegible`), criteri, on s'atura a la Fase 0 (`exclusion_reason`: `eligible`, el filtre, `restricted` o `error`), llicència, descàrregues, comptadors de la Fase 0 i els intervals k-means (descàrregues, mida, files i columnes inicials, versions, commits tabulars). |
| `dim_differences` | *Junk dimension*: les diferències d'una versió amb l'anterior. Una fila per combinació de codis (`C221+C421`), estat de la comparació (`comparison_status`) i origen dels codis (`code_origins`: `Joan`, `MLEvol` o `Joan, MLEvol`), més `first_version`, `no_changes` i `not_compared`. Té les dimensions i les categories de nivell 1 que hi surten, en text, i un indicador per dimensió de la taxonomia v0.2 (`has_schema`) i per categoria de nivell 1, 2 i 3 (`has_c200`, `has_c220`, `has_c221`). |
| `dim_time` | Hores amb alguna versió o creació: hora, dia, mes, trimestre i any. Rols: el commit i la creació. |
| `dim_run` | L'execució d'on surt la fila (`run_<id>`), el seu dia, el de `downloads`, i qui la va fer (`origin`: `Joan` o `MLEvol`). És de les dues estrelles. |
| `dim_version_kind`, `dim_version_position` | `tag`/`commit`; `First`/`Intermediate`/`Last`. |
| `dim_dataset_profile` | Estrella dels datasets. *Junk dimension* amb els sis intervals k-means, una fila per combinació. Les descàrregues en tenen a tota la mostra; la resta, només els elegibles. |
| `dim_eligibility` | Estrella dels datasets. Tres nivells: elegibilitat, criteri (`A`, `B`) i on s'atura a la Fase 0. |
| `dim_owner`, `dim_license` | Estrella dels datasets. `dim_license` té una fila per combinació de llicències declarada i la llista (`licenses`): un dataset en pot tenir més d'una. |
| `dim_kind_of_change` | Els 22 codis (els 15 del motor i els 7 de MLEvol), amb el nom i la jerarquia de la taxonomia v0.2: dimensió i categories de nivell 1, 2 i 3, amb el codi i el nom (seed `warehouse/seeds/taxonomy.csv`, `docs/taxonomy.md`). No és dimensió de cap fet: és la llista de codis de `dim_differences`. |

- **Fora de les estrelles:** `mart_version_detail` té, per a cada versió, el
  dataset, el commit, l'etiqueta, el número (1, 2...) i la data exacta.
  Els fa servir l'Explorer i els marts que lliguen una versió amb
  `change_classification.csv`.
- **Gold, marts:** una taula per pregunta (`mart_funnel`, amb una fila per pas de l'embut: mostra,
  classificats, els cinc filtres de la secció 7.2 i elegibles; `mart_change_units`,
  `mart_code_frequency`, `mart_change_share`, `mart_changes_by_quarter`,
  `mart_criterion_comparison`, `mart_dataset_profile`,
  `mart_census_validation`, `mart_change_evidence`), `mart_star_versions` i
  `mart_star_datasets` (cada estrella en una sola taula, la que llegeix la interfície, T-70), i `mart_version_codes` (una fila per versió i
  codi, la base de les consultes amb filtres de la interfície). Cada model té la pregunta i les columnes
  descrites al seu `_analysis.yml`. `mart_change_units` (una fila per
  comparació, amb l'estat) és la base de les proporcions: només compten les
  comparacions fetes (`is_compared`). Un codi de metadades pot sortir en una
  comparació que no s'ha fet (p.e. `too_large`): es veu a la versió, però no
  entra a la proporció.

### 10.3 Tests i limitacions

- `dbt build` passa els tests genèrics (claus, relacions i valors admesos) i
  els de `warehouse/tests/`: conciliació amb el que va escriure el pipeline
  (`reconcile_*.sql`) i coherència dels marts (`assert_*.sql`).
- `reconcile_funnel_totals_with_sample` concilia el resum i el report de
  l'execució que es carrega; `reconcile_funnel_with_current_sample`,
  `mart_funnel` amb la mostra actual.
- `tests/test_warehouse_seed.py` comprova que el seed diu el mateix que el
  motor; `tests/test_warehouse_bins.py`, els intervals k-means;
  `tests/test_warehouse_history.py`, la càrrega incremental; i
  `tests/test_run_sample_fixture.py`, que la fixture és el que escriu el
  pipeline.
- `assert_repeated_datasets_coincide` avisa, sense aturar la càrrega, si un
  dataset té resultats diferents en dues execucions. `build_warehouse.py`
  escriu al log quants n'hi ha de repetits i quins no coincideixen.
- `assert_one_eligibility_criterion` comprova que totes les execucions
  carregades tenen el mateix criteri.
- La data de creació, la llicència i les descàrregues surten del llistat del
  mostreig. A les mostres refetes amb `reprocess_runs.py` no n'hi ha, i es
  demanen a cada dataset: els restringits (403) i els esborrats no en tenen.

### 10.4 Interfície i publicació

`ui/` és una aplicació de Streamlit en anglès, de només lectura sobre la capa
gold (decisió T-50). Cap pàgina no té SQL: tot passa per `ui/data.py`, amb
els valors dels filtres com a paràmetres.

| Pàgina | Què hi ha |
|---|---|
| Home | Les xifres clau: mostra, elegibles, versions, comparacions amb diferències, els 22 codis de la taxonomia (també els que no surten mai) i les dades per descarregar, amb la mida de cada fitxer un cop extret (`web/data/sizes.json`, T-78). Cada xifra porta a una pàgina; *See versions with differences* obre Versions amb *Result: With differences* i *Pair-wise comparison: Made*, que dona el mateix nombre que la xifra. |
| Datasets | L'estrella dels datasets (`fact_dataset`): un filtre per dimensió, un resum (*Summary*), gràfics en el temps (data de creació) i un *roll-up* per qualsevol atribut. L'elegibilitat és una jerarquia: elegibilitat, i a sota el tipus de versió (*Kind of version*: *Tag* o *Commit session*, els criteris A i B) o el filtre on s'ha aturat (*Why not eligible*). *Profile* té els sis intervals k-means. |
| Versions | L'estrella de les versions (`fact_version`), igual, amb la data del commit i un desplegable que diu com es troben les versions. *Differences* té el resultat, si s'ha fet la comparació, i la dimensió i les categories de nivell 1, 2 i 3 de la taxonomia v0.2. |
| Explorer | Cerca paginada d'un dataset (`?dataset=` a l'adreça), ordenada per diferències, versions, descàrregues o nom, en els dos sentits, de 10 a 100 per pàgina: versions, comparacions entre parells de versions, codis i, si n'hi ha, d'on surten els codis de metadades. D'un dataset no elegible, el filtre on s'ha aturat. |

Versions i Datasets es construeixen a partir d'un model de cada estrella
(`ui/star.py`: dimensions, atributs i mesures, amb mitjanes per a les mesures
grans i sumes per a les additives). Els atributs d'un filtre es combinen amb
AND. Altres regles (decisió T-65):
- **Jerarquies.** Un atribut pot tenir pare (`Attribute.parent`). Si s'hi ha
  triat algun valor, el fill només ofereix els que hi van a sota, i se'n
  treuen els que ja no hi van:
  - any → trimestre → mes (el trimestre i el mes són genèrics: 4 i 12
    valors);
  - elegibilitat → tipus de versió i motiu;
  - dimensió → categoria de nivell 1 → 2 → 3, segons la taxonomia
    (`dim_kind_of_change`).
- **Files sense valor.** Un atribut té un valor més per a les files que no
  en tenen (el membre `Unknown`, o "None" si una versió no té codis). Així,
  triar tots els valors dona sempre el total.
- **Llicències.** Són una llista: un dataset compta a cada una de les
  seves, i no són disjuntes.
- **Intervals k-means.** Cada valor diu el mínim i el màxim de la mesura de
  què surt, calculats del magatzem, i el "?" explica com es fan.
- **Mesures.** Les mitjanes diuen a la targeta la mediana i de quantes files
  surten: poques files enormes les arrosseguen (T-73). El "?" de cada xifra
  en dona la definició, i el mínim, la mediana i el màxim per fila.
- **Gràfics.** Tots tenen l'opció d'escala logarítmica.
  - **Els temporals** dibuixen un punt per trimestre i color, i no un per
    fila (T-67, `docs/rendiment.md`). El punt és la mediana, amb una banda
    per al 50 % central. Per a les mesures que se sumen (tags, branques,
    commits...) és la mitjana, sense banda. Els trimestres amb menys de 5
    files no surten, i la línia s'hi talla.
  - **El *roll-up*** dibuixa els 15 grups amb més valor de la mesura triada,
    i cap que valgui 0; el peu diu quants no surten. La taula en té 1.000
    com a màxim. Els atributs amb un valor per fila (anys, mesos,
    intervals) van en el seu ordre.

```bash
streamlit run ui/app.py                          # el magatzem compartit
WAREHOUSE_PATH=web/data/hf_star_schema.duckdb streamlit run ui/app.py
```

**Publicació.** `src/export_star.py` copia les taules gold (`dim_*`,
`fact_*`, `mart_*`) a `web/data/hf_star_schema.duckdb` (24 MB, a git) i a
`hf_star_schema_csv.zip`, amb dos CSV desnormalitzats, un per estrella:
`versions.csv` i `datasets.csv`, amb el fet i tots els atributs de les seves
dimensions, sense claus subrogades. També escriu `app.duckdb` (12 MB; 4,6 amb
gzip), que només té les taules que llegeix la interfície (`APP_TABLES`, T-74), i
`sizes.json`, la mida del DuckDB i de cada CSV un cop extret. Vercel executa
`node web/build.mjs`, que copia `web/` i els fitxers de `ui/` a `dist/`, i posa
un hash al nom d'`app.duckdb`: el navegador el pot guardar per sempre
(`vercel.json`), i si les dades canvien, canvia l'adreça.
`web/index.html` hi carrega stlite (Streamlit sobre Pyodide), que executa
`ui/app.py` al navegador amb `app.duckdb`: no hi ha cap servidor. Les
adreces de les pàgines (`/datasets`, `/versions`, `/explorer`) tornen
`index.html` (`vercel.json`). La primera càrrega triga entre 15 i 30 s.
Vercel publica la branca `main`, i cada branca amb push té la seva pàgina de
prova (*preview*).

Per publicar dades noves: `build_warehouse.py --run-dir` (una execució) o
`--metadata-dir` (els codis de MLEvol), `export_star.py`, i fer commit de
`web/data/`. La pàgina ensenya tot el que hi ha carregat, no només l'últim.
Una execució que no és del Joan s'ha d'afegir abans a la seed `run_origins`.
La interfície no diu qui va fer cada execució ni cada codi (T-72). L'origen
continua al magatzem (`dim_run.origin`, `dim_differences.code_origins` i
`mart_version_codes.origin`) i als CSV.

---

## 11. Fitxers que es generen

Cada execució de `run_pipeline.py` crea **`data/run_<id>/`** (número
incremental, mai sobreescriu) i hi desa tot:

| Fitxer | Fase | Contingut |
|---|---|---|
| `eligibility_report.csv` | 0 | Una fila per dataset de la mostra: `dataset_id, num_tags, num_branches, num_commits, num_tabular_commits, num_versions, eligible, eligibility_reason, status, error_category, error, num_data_files, tabular_file_share, created_at, license, downloads, num_json_documents, json_documents`. `eligibility_reason` diu el criteri que es compleix o el filtre on s'ha aturat. `status` = `classified`, `access_restricted` (403) o `error`. `num_data_files` i `tabular_file_share` només es tenen per als candidats; `num_commits`, per als que tenen dades tabulars; `num_versions` (les versions trobades, abans del límit de 10), per als que compleixen A o B; `created_at`, `license` i `downloads` (els dels últims 30 dies, el dia de l'execució), per a tota la mostra (secció 7.2). `num_json_documents` i `json_documents`: quants fitxers de la versió actual són documents JSON i els grups de rutes de tots els documents, també els de les versions antigues, units per `;` (secció 7.3); les fases 1 i 2 els llegeixen d'aquí. |
| `funnel_summary.json` | 0 | Resum de l'embut (secció 7.4): població recorreguda, quants passen cada filtre, elegibles per criteri, inaccessibles, errors, proporcions; el buit entre sessions de l'execució (`session_gap_hours`), el límit de commits (`max_commits`) i el de versions (`max_versions`); i la durada de cada fase (`duration_*_s`, secció 6). |
| `versions.csv` | 1 | Una fila per versió: `dataset_id, version_label, version_order, version_source, commit_sha, commit_date, authors, approx_size_bytes, session_commit_count, status, data_size_bytes, metadata_size_bytes, n_data_files, n_metadata_files`. |
| `change_classification.csv` | 2 | Una fila per parell de versions i codi: `dataset_id, version_from, version_to, code, description`. `version_from`/`version_to` són SHA de commit (els `commit_sha` de `versions.csv`). |
| `comparison_status.csv` | 2 | Una fila per parell de versions, també sense cap codi: `dataset_id, version_from, version_to, status, n_codes, format_from, format_to, n_files_from, n_files_to, n_files_dropped_from, n_files_dropped_to, n_rows_from, n_rows_to, n_columns_from, n_columns_to, size_bytes`. `status` és l'estat de la comparació (secció 9.1); `n_codes`, quants codis diferents té, que són les seves files a `change_classification.csv`. `format_*` i `n_files_*`: els formats (p.e. `csv+parquet`) i quants fitxers té el dataset a cada versió; `n_files_dropped_*`, quants no s'han llegit perquè no són taules o repetien files d'un altre; `n_rows_*` i `n_columns_*`, la mida del dataset llegit a cada versió (buides si la comparació no l'ha llegit). `size_bytes`: la mida de les dues versions, sumades, que és la que es compara amb `--max-dataset-mb`. |
| `failures.csv` | totes | Només si hi ha fallades: `timestamp, source, dataset_id, error_category, error_message, retries_attempted`. `source` indica la fase. |

**Magatzem (Fase 3).** No va dins de la carpeta, que és immutable, sinó a
`data/warehouse/hf_changes.duckdb` (un fitxer DuckDB, fora de git), amb
totes les execucions carregades. El construeix `build_warehouse.py` amb dbt
(secció 10). El que es publica, la capa gold, és a `web/data/`.

**Codis de MLEvol.** L'eina de MLEvol detecta els canvis de metadades i
d'emmagatzematge de les mateixes parelles de versions. Els seus resultats van
a una carpeta `data/metadata_<id>/` (decisió T-60), que es carrega amb
`build_warehouse.py --metadata-dir`:

| Fitxer | Contingut |
|---|---|
| `change_classification.csv` | Obligatori. Les mateixes columnes que el de la Fase 2, només amb els codis C000, C100, C610, C621, C622, C710 i C720. `version_from` i `version_to` han de ser els SHA de `comparison_status.csv`: són la llista de parelles que es comparen. |
| `change_evidence.csv` | Opcional. Una fila per canvi de metadades que ha trobat, compti o no: `dataset_id, version_from, version_to, code, elemento, description, evidence, file, origin, interes` (decisió T-48). |

L'únic número és el de la carpeta: a dins, els noms són fixos. Els scripts
executats sols (`eligibility_scan.py`, `version_extractor.py`) també creen
la seva carpeta. Amb `--input-csv` no hi ha Fase 0 i el CSV d'entrada no es
copia a la carpeta.

La validació de Census Income escriu a `data/census_income/run_<id>/`.

---

## 12. Gestió d'errors de l'API Hugging Face (`errors.py`)

- `with_retry(fn, ...)` embolcalla **totes** les crides a HF. Reintenta
  només els 429 i els errors de xarxa, fins a 5 intents, amb espera. Qualsevol altre error es propaga a la primera. Configurable amb `--retry-*`.
- Les crides tenen temps límit: 30 s per connectar i 60 s sense rebre res
  (`HTTP_TIMEOUT`). huggingface_hub no en posa cap a les crides a l'API, i una
  connexió que mor (p. ex. en una suspensió de l'ordinador) deixava el fil
  esperant per sempre. Passat el temps, és un error de xarxa i es reintenta
  (T-61).
- `classify_error` tradueix l'excepció final a una categoria:
  `rate_limited`, `access_restricted`, `not_found`, `transient`,
  `unknown`.
- `append_failure_row` l'anota a `failures.csv` amb el missatge complet.
- Dos nivells de fallada:
  - **De dataset sencer** (no es poden llistar refs/commits): el dataset
    queda marcat i se'n continua amb el següent.
  - **Parcial** (una descàrrega, la mida d'una versió): es conserva la
    resta i es marca la fila afectada.
- Si el clon falla, no s'atura res, però sense clon no es pot saber quins
  fitxers toca cada commit i el dataset no pot ser elegible. Si `git` no
  està instal·lat, s'avisa un sol cop per execució.

---

## 13. Cost (Ordre - O(cost)) i complexitat

El cost no el posa el càlcul local, sinó **les crides a l'API i els
bytes descarregats**. Per això les decisions limiten *quantes* crides i
descàrregues es fan.

**Fase 0** (tota la població i la mostra):
- Recórrer la població: una passada paginada (~1M ids), temps O(total),
  memòria O(N).
- `classify_dataset` per dataset: 1 crida `list_repo_refs` i 1
  `dataset_info` (llista de fitxers); si tenen JSON, fins a 250 lectures dels
  primers 4 KB d'un fitxer (HTTP Range, secció 7.3). Si tenen dades
  tabulars: 1 `list_repo_commits` (tots els commits). Si poden tenir dues
  versions: 1 clon (tot l'historial, com a màxim 500 commits, sense
  contingut, ~1-5 s) + 1 `git show` local per commit + 1 `git ls-tree` per
  versió (com a màxim 10), sense xarxa.

**Fase 1** (només elegibles):
- Criteri A: 1 `list_repo_refs` + per tag, 1 `list_repo_commits` i 1
  `list_repo_tree`.
- Criteri B: cap crida per trobar les sessions (fa servir els commits
  de la Fase 0, en memòria; executada sola, 1 `list_repo_commits` + 1 clon
  per elegible) + per sessió, 1 `list_repo_tree`.

**Fase 2** (només elegibles, l'única que baixa dades):
- Per unitat de canvi: 2 `list_repo_tree` i, si algun fitxer del dataset
  ha canviat, la descàrrega de tots els fitxers de les dues versions
  (queden a la caché local de HF, i els que no han canviat no es tornen a
  baixar). Baixar el contingut complet de totes les versions de 11
  elegibles es va estimar en 151 GB (un sol dataset en pesava 78): per
  això el salt per hash, la mida màxima del dataset (`max_dataset_bytes`,
  un paràmetre de l'execució: `--max-dataset-mb`, 500 MB per defecte) i
  el filtre d'elegibles.
- Comparar un dataset de `r` files i `c` columnes: majoritàriament O(r·c)
  per passada, vectoritzat. Aparellar files sense identificador no és
  quadràtic: cada fila es resumeix en un hash i les dues versions s'uneixen
  per aquest hash. Buscar si una fila afegida o eliminada és còpia d'una
  altra també fa servir un hash sense identificador, 1.000.000 de
  files es comparen en uns 70 s amb 1,9 GB.

Límits fixos: 500 commits per dataset (`MAX_COMMITS` a la Fase 0, decisió T-54), 10
versions per dataset (`MAX_VERSIONS`, decisió T-55), 250 grups de JSON per dataset
(`MAX_JSON_PROBES`, decisió T-57), 60 s per clonar (3 intents), 10 s per `git show`. La mida màxima del dataset és un paràmetre de l'execució
(`--max-dataset-mb` a `run_pipeline.py` i a `eligibility_scan.py --classify-versions`;
500 MB per defecte, decisió T-35), i també la memòria màxima de cada comparació
(`--max-memory-mb`, als mateixos dos scripts; 6.144 MB per defecte, decisió T-59). El llindar de distribució (C530) també:
`--min-distribution-distance`, als mateixos dos scripts (0,1 per defecte, decisió T-40).
I els formats tabulars: `--formats`, a `run_pipeline.py`, `eligibility_scan.py` i
`version_extractor.py`, en lloc dels de `config/formats.toml` (decisió T-42).

---

## 14. Validació i resultats

### 14.1 Tests

Més de 400 tests de `pytest` (secció 5.2) i els tests de dbt (secció 10.3).
Cap necessita xarxa ni token: l'API de Hugging Face se simula amb
`monkeypatch`.

### 14.2 Validació del motor amb Census Income

`validate_census_income.py` compara D1-D7 amb D0 (secció 2.7) amb el
mateix motor de la Fase 2 i contrasta el resultat amb la Taula 1 del
paper, codi per codi, sense C100 (decisió T-14). Per a cada versió i
codi: vertader positiu (TP) si el paper i el motor el marquen, fals
negatiu (FN) si només el paper, fals positiu (FP) si només el motor.

Cada versió es compara amb `adult.data` de la UCI (D0), a una revisió
fixada; com es va determinar, a `docs/validacio_census_income.md`.

Resultat actual (`data/census_income/run_2/paper_comparison_by_code.csv`):
**precisió 70,3%, recall 100%, F1 82,5%**. El motor anterior, amb les
mateixes dades: 64,5% / 76,9% / 70,2% (20 dels 26 codis; `docs/validacio_census_income.md`, secció 1.2).

| Codi | TP | FN | FP | Lectura |
|---|---|---|---|---|
| C210, C221, C223, C312, C530 | 2, 1, 7, 3, 1 | 0 | 0 | Encert total |
| C421 | 1 | 0 | 3 | D3, D4 i D6 tenen files d'`adult.test`; el paper compta files i no les veu |
| C410 | 4 | 0 | 2 | D4 i D6, ordre aleatori real (a D3, mateixes files que D4, el paper sí el marca) |
| C222, C311, C422, C510 | 2, 2, 3, 0 | 0 | 2, 1, 1, 2 | Columnes eliminades que la targeta no esmenta, el C311 de D7 (a D3/D4 el paper el marca), files amb `?` eliminades a D7, i els `?` que desapareixen a D6 i D7 |

El motor troba tots els codis del paper, i cap dels 11 falsos positius és un
error del motor. Cadascun, explicat amb les dades, a
`docs/validacio_census_income.md`.

Aquest resultat és d'abans de T-43. Amb els C5xx a les files aparellades,
s'espera que el C530 de D6 (l'equilibri de classes, que elimina files) passi a
ser un fals negatiu i que els C510 de D6 i D7 (els `?` desapareixen perquè
s'eliminen files) deixin de sortir: la Taula 1 fa servir la taxonomia del
paper. Cal tornar a executar `validate_census_income.py` per confirmar-ho.

---

## 15. Convencions i on trobar més informació

### Convencions
- **Git Flow** (`docs/GIT_FLOW.md`): branques `main` i `develop`
  protegides; el treball es fa en `feature/*` o `fix/*` i entra a `develop`
  per pull request.
- **Missatges de commit** amb prefix: `feat:`, `fix:`, `docs:`,
  `refactor:`, `test:`, `chore:`.
- **CI** (`.github/workflows/ci.yml`): a cada push i PR, `ruff`, `pytest`,
  `dbt build` amb la fixture i build de la imatge Docker.
- **Docstrings** en català, format Sphinx (`:param:`, `:return:`), curts:
  què fa la funció; el perquè de les decisions va a `decisions_tfg.txt`.
- **Una carpeta numerada per execució**: cap resultat es sobreescriu mai.
- **Resultats i errors separats**: cada fase té el seu CSV, i les
  fallades van sempre a `failures.csv`.

### Documents

Índex amb l'ordre de lectura recomanat: `docs/README.md`.
