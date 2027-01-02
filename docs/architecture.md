# Arquitectura — HF Dataset Version Analysis

Aquest document explica com funciona tot el projecte, de la mostra de datasets
a la pàgina publicada. És per a algú que hi entra de nou: no cal saber-ne res
abans.

**Com llegir-lo.** Les seccions 1, 2 i 6 en donen la idea general, i la 6.1
segueix un dataset real de cap a peus. Després, ves a la que et calgui:

| Què vull saber | Secció |
|---|---|
| Què vol dir un terme (sessió, elegible, versió...) | 3 |
| Com s'executa | 4 |
| On és cada cosa al codi | 5 |
| Com es tria la mostra i quins datasets són elegibles | 7 |
| D'on surten les versions | 8 |
| Com es detecten els canvis | 9 |
| Com són el magatzem i la interfície, i com es publica | 10 |
| Què hi ha a cada fitxer de resultats | 11 |
| Què passa si falla l'API, i què costa una execució | 12 i 13 |
| Si el motor encerta | 14 |
| Les convencions del repositori | 15 |

Els identificadors com T-49 o M-04 són decisions. El perquè de cada una és a
`docs/decisions_tfg.txt`; aquí només s'explica com són les coses ara.

---

## 1. Què fa aquest projecte i per què

> **Com canvien els datasets publicats a Hugging Face d'una versió a la
> següent, i amb quina freqüència apareix cada tipus de canvi?**

El motiu: molts sistemes d'aprenentatge automàtic (ML) s'entrenen amb datasets
de tercers. Si el mantenidor del dataset reanomena una columna, afegeix files o
reescala una variable, el pipeline de qui el consumeix pot fallar o, pitjor,
seguir funcionant amb dades que ja no són les que esperava. Hugging Face no
obliga a versionar ni a documentar els canvis, per tant no hi ha manera barata
de saber què ha canviat.

El projecte construeix un **pipeline automàtic** que:

1. Agafa una **mostra aleatòria** de tota la població de datasets de HF (~1 milió).
2. Detecta quins tenen **més d'una versió real** (la gran majoria no en tenen:
   es publiquen un cop i no es toquen més).
3. Per a aquests, n'extreu la **seqüència de versions**.
4. Compara versions consecutives i **classifica cada diferència** segons una
   taxonomia de canvis definida pel director i el seu grup de recerca.
5. Carrega els resultats en un **esquema en estrella** (DuckDB + dbt), que es
   consulta amb una **interfície web** publicada (secció 10).

---

## 2. Conceptes previs

### 2.1 Un "dataset" de Hugging Face és un repositori Git

[Hugging Face Hub](https://huggingface.co) és una plataforma on es
publiquen models i datasets d'ML. Cada dataset és un **repositori Git** complet,
amb identificador `propietari/nom` i conté els fitxers de dades,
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

**Per al projecte, un repositori és un dataset.** Subsets, splits i shards són
maneres de repartir-lo en fitxers, com ho poden ser un CSV per any o un fitxer
per document. Per comparar dues versions s'uneixen tots els fitxers de dades de
cada una: si la versió nova reparteix les mateixes files en més o menys fitxers,
no surt cap canvi (secció 9.2, decisió T-37).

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

El director i el seu grup de recerca van definir una taxonomia dels canvis que
pot patir un dataset tabular. El projecte segueix la **versió v0.2** (desembre
de 2026, decisió T-69). Té quatre **dimensions** i, a sota de cada
una, categories de nivell 1, 2 i 3. Els **22 codis** són el nivell més concret,
i surten de dues eines:

| Dimensió | De què parla | Codis | Qui els detecta |
|---|---|---|---|
| *Schema* | Les columnes i les seves característiques | 9: C210, C221–C223, C311, C312, C321–C323 | El motor d'aquest projecte |
| *Instances* | Les files i els valors | 6: C410, C421, C422, C510, C520, C530 | El motor d'aquest projecte |
| *Related Information* | La fitxa, la llicència i altres metadades | 2: C000, C100 | L'eina de MLEvol |
| *Storage* | On i en quin format es guarden les dades | 5: C610, C621, C622, C710, C720 | L'eina de MLEvol |

**MLEvol** és el projecte d'un col·laborador, amb una eina pròpia. Els seus codis
arriben al magatzem en una carpeta a part (seccions 10.1 i 11).

Els 15 codis que detecta el motor:

| Codi | Canvi (v0.2) | Categoria de nivell 1 |
|---|---|---|
| C210 | Columns order | Columns Set (C200) |
| C221 | Extra column | Columns Set (C200) |
| C222 | Absent column | Columns Set (C200) |
| C223 | Renamed column | Columns Set (C200) |
| C311 | Categorical column type | Column Characteristics (C300) |
| C312 | Allowed categorical column values | Column Characteristics (C300) |
| C321 | Numerical column type | Column Characteristics (C300) |
| C322 | Allowed numerical column values | Column Characteristics (C300) |
| C323 | Numerical column format (coma decimal, notació científica) | Column Characteristics (C300) |
| C410 | Rows order | Rows Set (C400) |
| C421 | Extra row | Rows Set (C400) |
| C422 | Absent row | Rows Set (C400) |
| C510 | Extra missing value | Data Value (C500) |
| C520 | Absent missing value | Data Value (C500) |
| C530 | Value update not involving missing | Data Value (C500) |

La taxonomia només té sentit sobre **fitxers tabulars** (files i columnes):
àudio, vídeo, imatges i tensors queden fora. I classifica el *dataset*, no
l'ús que se'n fa: no sap quina columna és el "target" d'un model.

La jerarquia sencera dels 22 codis és a `docs/taxonomy.md` i, per al codi, a
`warehouse/seeds/taxonomy.csv`.

### 2.7 Census Income: el cas de referència

Per saber si el nostre detector encerta, ens cal un cas on algú ja hagi
etiquetat els canvis a mà. El paper del director ho fa amb el dataset
**Census Income**: compara l'original (**D0**) amb 9 còpies publicades per
altres persones (**D1-D9**) i marca a mà quins codis presenta cadascuna (Taula 1 del
paper). D1-D7 són a Hugging Face; D8 i D9 no, i queden fora d'abast.
Aquesta taula és el nostre **ground truth** (veritat de referència).
Atenció: D1-D7 són repositoris independents comparats contra D0, no
versions successives d'un mateix repositori.

---

## 3. Vocabulari propi del projecte

Els termes que defineix aquest codi, en l'ordre en què es necessiten:

| Terme | Què vol dir | On és al codi |
|---|---|---|
| **Fitxer de dades tabular** | Un fitxer que té dades (no metadades ni documentació) i que és d'un dels formats de `config/formats.toml`: `.csv`, `.tsv`, `.parquet`, `.jsonl` o `.json`. És el que fa elegible un dataset i el que compara el motor (secció 7.3). | `is_tabular_data_path` |
| **Commit tabular** | Un commit que toca almenys un fitxer de dades tabular. Cal el clon per saber-ho. | `is_tabular_commit` |
| **Sessió de treball** | Un grup de commits tabulars propers en el temps. En comença una de nova quan dos commits consecutius estan separats per **més de 24 hores** (`MIN_SUBSTANTIVE_GAP_HOURS`, decisió T-53). Així, els 5 commits que una eina de pujada fa en 10 minuts no compten com a 5 versions. És el mateix llindar que fa servir MLEvol. | `cluster_commit_times` |
| **Criteri A** | El dataset té ≥2 tags i ≥2 commits tabulars. | `find_versions` |
| **Criteri B** | Els commits tabulars de la branca principal formen ≥2 sessions. | `find_versions` |
| **Versió** | Amb el Criteri A, cada tag. Amb el B, cada sessió, representada pel seu commit més recent. Es fan servir les 10 més recents (`MAX_VERSIONS`, decisió T-55). | `extract_versions_for_dataset` |
| **Dataset elegible** | El que es pot estudiar: compleix el Criteri A o el B, i les dades tabulars canvien entre dues versions seguides (secció 7.2, decisió T-56). | `classify_dataset` |
| **Comparació** (o unitat de canvi) | Una versió contra la següent del mateix dataset. És la unitat de tots els resultats: "el 91 % té canvis" vol dir el 91 % de les comparacions fetes. | `version_pairs` |
| **Estat** d'una comparació | Si s'ha pogut fer (`ok`, `identical_content`) o per què no (`too_large`, `mixed_columns`...). La llista, a la secció 9.1. | `comparison_status.csv` |
| **Motor** | El paquet que compara dues versions i en diu els codis. | `src/diffengine/` |
| **Magatzem** | El fitxer DuckDB amb els resultats de totes les execucions. La **capa gold** són les seves taules finals, les úniques que es publiquen. | `warehouse/` |

Altres noms que surten al codi i als documents:

- **Fase 0 / 1 / 2 / 3**: les etapes del pipeline (secció 6). Els missatges de
  log "FASE 1/2/3" dins de `run_sampling` són passos interns de la Fase 0.
- **US-xxx**: històries d'usuari de la planificació a Taiga.
- **T-xx, M-xx, A-xx**: decisions tècniques, metodològiques i d'abast, a
  `docs/decisions_tfg.txt`.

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
src/                El pipeline: un script per fase
  diffengine/       El motor de detecció de canvis (secció 9.2)
  figures/          Les figures de la memòria
config/             formats.toml: els formats tabulars
warehouse/          El magatzem de la Fase 3: projecte dbt sobre DuckDB (secció 10)
ui/                 La interfície (Streamlit, en anglès): quatre pàgines de només lectura
web/                La pàgina publicada (Vercel): la mateixa interfície al navegador i les dades per descarregar
tests/              Tests automàtics, sense xarxa; fixtures/run_sample/ és una execució sintètica
data/               Resultats de les execucions (secció 11)
docs/               Documentació (ordre de lectura: docs/README.md)
```

### 5.1 Fitxers del pipeline (`src/`)

| Fitxer | Què fa |
|---|---|
| `run_pipeline.py` | **Orquestrador.** Crea una carpeta nova per a l'execució i encadena les Fases 0, 1, 2 i 3. |
| `eligibility_scan.py` | La Fase 0 (mostra i elegibilitat) i la Fase 2 (quines versions es comparen). Té també el clon de git i la regla de quins fitxers compten. |
| `version_extractor.py` | La Fase 1: la llista ordenada de versions de cada elegible, amb data, autors i mida. |
| `diffengine/` | El motor: compara dues versions d'un dataset en 5 passos. `engine.py` n'és l'índex. |
| `build_warehouse.py` | La Fase 3: afegeix una execució al magatzem (`--run-dir`), els codis de MLEvol (`--metadata-dir`), o el torna a fer sencer (`--rebuild`). |
| `export_star.py` | Copia la capa gold a `web/data/`, que és el que es publica. |
| `errors.py` | Reintents davant els límits de l'API, categories d'error i `failures.csv`. El fan servir totes les fases. |
| `timing.py` | La durada de cada fase. |
| `validate_census_income.py` | Valida el motor amb la Taula 1 del paper (secció 14.2). |
| `reprocess_runs.py` | Torna a passar per les Fases 0-2 les mostres d'execucions fetes amb un criteri d'elegibilitat antic (T-60). Es pot aturar i reprendre. |
| `figures/` | Les figures de la memòria: un mòdul per figura; `make_all.py` les fa totes a `docs/figures/`. |

Dues coses que sorprenen:

- **La Fase 2 comença a `eligibility_scan.py`, no a `diffengine/`.** El motor
  sap comparar dues revisions; *quines* es comparen ho diuen les versions de la
  Fase 1.
- **Només els scripts que criden l'API demanen `HF_TOKEN`**, i només en
  executar-los (`require_token`). Importar els mòduls no el demana.

### 5.2 Tests (`tests/`)

L'API de Hugging Face sempre se simula: cap test necessita xarxa ni token.

| Fitxers | Què comproven |
|---|---|
| `test_eligibility_scan.py` | Mostreig, regla de fitxers, elegibilitat, embut i Fase 2 |
| `test_version_extractor.py` | Versions per tags i per sessions |
| `test_run_pipeline.py`, `test_timing.py`, `test_errors.py`, `test_reprocess_runs.py` | L'orquestrador, les durades, els reintents i les mostres refetes |
| `test_diffengine_regressions.py` | El motor amb casos reals que alguna vegada havien fallat, un test per cas |
| `test_diffengine_datafiles.py`, `test_diffengine_pairs.py`, `test_diffengine_load.py`, `test_diffengine_memory.py` | Els passos 1 i 2 del motor i el límit de memòria |
| `test_validate_census_income.py`, `test_census_income_labels.py` | La puntuació contra el paper i la transcripció de la Taula 1 |
| `test_warehouse_history.py` | El magatzem incremental: quina execució guanya, quines queden fora, tornar a carregar |
| `test_warehouse_metadata_codes.py`, `test_warehouse_seed.py`, `test_warehouse_bins.py` | Els codis de MLEvol, la llista de codis i els intervals k-means |
| `test_run_sample_fixture.py` | Que la fixture és el que escriu el pipeline |
| `test_ui.py`, `test_export_star.py`, `test_figures.py` | Les quatre pàgines, el que es publica i les figures |

### 5.3 Infraestructura

| Fitxer | Per a què |
|---|---|
| `requirements.txt`, `ruff.toml` | Dependències amb versió fixada i regles de lint |
| `config/formats.toml` | Els formats tabulars (decisions T-36 i T-44). Per a una sola execució, `--formats` el substitueix (T-42) |
| `Dockerfile`, `docker-compose.yml` | La imatge per executar-ho sense instal·lar res: un servei per script (`run-pipeline`, `eligibility-scan`, `version-extractor`, `warehouse`) i un per a la interfície (`ui`) |
| `.github/workflows/ci.yml` | A cada push i pull request: lint, tests, `dbt build` amb la fixture i construcció de la imatge |
| `.github/workflows/docker-publish.yml` | Publica la imatge a GHCR quan es crea un tag `vX.Y.Z` |
| `vercel.json`, `.vercelignore`, `web/build.mjs` | La pàgina publicada (secció 10.4) |

---

## 6. Visió general del pipeline

```
 Població HF (~1M datasets)
        │
        ▼
 FASE 0  Mostreig i elegibilitat          eligibility_scan.run_sampling
        │  una mostra aleatòria (p.e. 2.000) → quins tenen ≥2 versions amb canvis a les dades tabulars
        │  sortida: eligibility_report.csv, funnel_summary.json
        ▼
 FASE 1  Extracció de versions            version_extractor.run_extraction
        │  per a cada elegible: la llista ordenada de versions, amb data, autors i mida
        │  sortida: versions.csv
        ▼
 FASE 2  Classificació de canvis          eligibility_scan.run_classification
        │  per a cada elegible: baixa cada versió i la compara amb la següent → codis de la taxonomia
        │  sortida: change_classification.csv, comparison_status.csv
        ▼
 FASE 3  Magatzem de dades                build_warehouse.load_run
           afegeix l'execució a les anteriors → esquema en estrella → interfície
           sortida: data/warehouse/hf_changes.duckdb
```

Les Fases 1 i 2 només treballen amb els elegibles, uns 140 de cada 2.000. És el
que fa viable descarregar contingut.

### 6.1 Un exemple de cap a peus

`axyr/ai-code-security-golden` és un dataset petit de la mostra de `run_11`:

| Fase | Què hi passa |
|---|---|
| 0 | Surt a la mostra. Té un fitxer de dades, un `.jsonl`, i 6 commits. El clon diu que 3 toquen el `.jsonl`, i formen **dues sessions**: una de l'1 de juny de 2026 (1 commit) i una del 4 de juny (2 commits). Com que el fitxer canvia entre l'una i l'altra, és **elegible** pel Criteri B. |
| 1 | Cada sessió és una **versió**: `session-1` (20 KB de dades) i `session-2` (56 KB). |
| 2 | Es baixen les dues versions i es comparen: d'una taula de 47 files i 7 columnes a una de 118 i 8. L'estat és `ok`, i surten **tres codis**: C221 (hi ha una columna nova), C312 (canvien els valors d'una columna categòrica) i C421 (hi ha files noves). |
| 3 | Al magatzem hi ha una fila a `fact_dataset` i dues a `fact_version`. La segona diu que va arribar 3 dies després de la primera (`conception_days`) i apunta a la combinació `C221+C312+C421`. |

A la interfície, és a la pàgina Explorer amb `?dataset=axyr/ai-code-security-golden`.

### 6.2 Saltar fases i reprendre una execució

- `--input-csv <report>` salta la Fase 0 i fa servir un report que ja existeix.
- `--skip-version-extraction` omet la Fase 1 i, per tant, la 2;
  `--skip-classification`, la Fase 2, i `--skip-warehouse`, la 3.
- `--max-scanned` només recorre una part de la població. És només per a proves,
  perquè esbiaixa la mostra.
- La Fase 3 només es fa si la carpeta té tots els fitxers de les Fases 0-2. Si
  dbt falla, les Fases 0-2 ja són a la carpeta i l'execució acaba igualment.

**Si l'execució s'atura a la Fase 2**, es continua a la mateixa carpeta:

```bash
python src/eligibility_scan.py --classify-versions data/run_<id>/versions.csv --resume
```

Els datasets que ja són a `comparison_status.csv` no es tornen a comparar. Cal
donar-li les mateixes opcions que a l'execució (`--max-dataset-mb`,
`--max-memory-mb`, `--min-distribution-distance` i `--formats`). Si una
descàrrega queda penjada, `HF_HUB_DISABLE_XET=1` fa que es baixi per HTTP, amb
el temps d'espera i els reintents habituals.

**Durades.** Cada fase es cronometra. En acabar, el log en mostra la taula, i
les de les Fases 0 a 2 queden a `funnel_summary.json` (`duration_*_s`).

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

**Mida de la mostra** (decisió A-01): cada execució agafa 2.000 datasets (les de
MLEvol, 5.000). Amb la proporció d'elegibles observada (p = 7,14% a `run_1`), la mida
necessària per a un marge d'error E al 95% és n = 1,96²·p·(1-p)/E²:

| Marge d'error | n necessària |
|---|---|
| ±1,1 punts | ~2.000 (una execució) |
| ±0,5 punts | ~10.200 |
| ±0,3 punts | ~28.300 |

Les execucions s'acumulen al magatzem (secció 10): la mostra és la unió de
totes, i el marge baixa amb cada una. Amb les 17 que hi ha, el 7,67 % dels
datasets classificats són elegibles, amb un interval de confiança del 95 % de
7,42 a 7,93 %.

### 7.2 Decidir l'elegibilitat (`classify_dataset`)

Un dataset és elegible si té almenys dues versions (els tags, Criteri A, o les
sessions de commits, Criteri B) i les dades tabulars canvien entre dues de
seguides. Es decideix amb cinc filtres, del més barat al més car. El dataset
s'atura al primer que no passa, i el motiu queda al report
(`eligibility_reason`):

| Filtre | Com es comprova | Si no el passa | Queden |
|---|---|---|---:|
| Mostra classificada (sense els 403 ni els errors) | | | 42.454 |
| 1. La versió actual té dades tabulars | La llista de fitxers (1 crida a l'API) i el principi dels JSON | `no_tabular_files` | 29.319 |
| 2. Té 500 commits com a màxim | La llista de commits (1 crida) | `too_many_commits` | 29.196 |
| 3. Pot tenir dues versions: ≥2 commits, separats per més de 24 h o amb ≥2 tags | La mateixa llista | `one_session` | 6.298 |
| 4. Compleix el Criteri A o el B | El clon: quins fitxers toca cada commit | `no_tabular_commits` | 3.334 |
| 5. Les dades tabulars canvien entre dues versions seguides | El clon: els fitxers de cada versió | `no_tabular_change` | **3.258** |

Les xifres són les de les 17 execucions (`mart_funnel`).

**Filtres 1 a 3, sense clonar.** Només estalvien feina: encara no se sap quins
fitxers toca cada commit.

- Abans dels filtres, `list_repo_refs` diu quants tags té el dataset, que fan
  falta per al Criteri A. Les branques només són una dada del report (T-52).
- El **límit de 500 commits** (`MAX_COMMITS`) deixa fora els repositoris amb
  actualitzacions automàtiques, que esbiaixarien els resultats. És el de
  Castaño et al. (2025, §4.2.1) amb els models de Hugging Face (T-54).
- El **filtre 3** (`may_have_versions`) treu els que segur que no compleixen cap
  criteri: tots dos demanen 2 commits tabulars, i el B, que estiguin separats
  per més de 24 hores. A la prova de T-56 estalviava el 79 % dels clons sense
  perdre cap elegible.

**Filtres 4 i 5, amb el clon** (`bare_clone`, secció 2.3).

- Per al **filtre 4**, `get_changed_files` mira en local quins fitxers toca cada
  commit. Un commit que només toca documents JSON no compta (secció 7.3).
  `find_versions` decideix el criteri i dona les versions.
- Per al **filtre 5**, `read_tree` treu del clon els fitxers de les 10 versions
  més recents, sense descarregar-los, i `has_tabular_change` aplica la mateixa
  regla que farà servir la Fase 2: cal una parella de versions seguides on totes
  dues tinguin dades i els fitxers no siguin idèntics (T-56).
- Si el clon falla 3 vegades, el dataset queda com a **error**, no com a no
  elegible: sense clon no se sap quins commits són tabulars.

**El que no es pot saber sense descarregar.** Un dataset elegible pot no
arribar-se a comparar, perquè és massa gran o perquè els seus fitxers tenen
columnes diferents. Ho diu l'estat de la comparació (secció 9.1).

Els commits tabulars dels elegibles no s'escriuen enlloc: `run_pipeline.py` els
passa en memòria a la Fase 1.

### 7.3 Quins fitxers compten (`is_tabular_data_path`)

Un fitxer compta si és **tabular** i si és **dades**. La Fase 0 i el motor fan
servir la mateixa regla, de manera que tot dataset elegible té alguna cosa que
es pot comparar.

**És tabular** si té un dels formats de `config/formats.toml`: `.csv`, `.tsv`,
`.parquet`, `.jsonl` i `.json`. Per deixar un format fora de l'estudi, es treu
de la llista.

**És dades** (`is_substantive_path`) si no és cap d'aquestes coses (T-58):

- un fitxer dins d'una carpeta de metadades, a qualsevol nivell: `meta/`,
  `meta_data/`, `_metadata/`, `provenance/` o `.github/`;
- un JSON de metadades del Hub o de LeRobot (`dataset_info.json`, `info.json`,
  `stats.json`...);
- un fitxer que descriu els altres, pel nom: `manifest`, `registry`, `index`,
  `checksums`, `sha256sums`, `md5sums` o `meta`. `metadata.csv` sí que són dades:
  als datasets d'imatges és la taula;
- documentació o configuració (`README.md`, `LICENSE`, `.yml`, `.toml`...).

Decidir-ho per la mida del fitxer es va descartar: hi ha metadades més grans
que les dades (M-04).

#### Els JSON: taula o document (`json_documents`)

Un `.json` pot ser una taula o un **document** (metadades, un índex, una
configuració), i el nom no ho diu. Per això se'n mira el principi (T-47):

| Principi del fitxer | Exemple | Què és |
|---|---|---|
| `.json` que comença per `[` seguit de `{` | `[{"id": 1, "text": "a"}, …` | Taula |
| `.json` que comença per `{` | `{"model": "bge-m3", "dims": 1024, …` | Document |
| `.json` amb una llista de valors, buida o un valor solt | `["train", "test"]`, `[]` | Document |
| `.jsonl` amb la primera línia que comença per `{` | `{"id": 1}` ↵ `{"id": 2}` | Taula |
| `.jsonl` amb una altra cosa | `[1, 2]` | Document |

Com es fa sense baixar-los tots:

1. Els fitxers s'agrupen pel patró de la ruta (`document_pattern`): els números
   passen a ser `#` i les carpetes del mig, `*`. Els shards
   (`data/train-#-of-#.json`) o un fitxer per element (`web/*/#.json`) formen un
   sol grup.
2. De cada grup es llegeixen els primers 4 KB del primer fitxer, amb una petició
   HTTP Range (`read_prefix`). Es miren com a màxim 250 grups per dataset.
3. Els JSON de les versions antigues que ja no són a la versió actual es miren
   igual, a la seva revisió (`older_json_documents`, T-57).

Un document no compta com a dada en cap fase: ni per a l'elegibilitat, ni per a
la mida de les dades de cada versió, ni per a la comparació. Els grups de
documents queden a la columna `json_documents` del report, i les Fases 1 i 2 els
llegeixen d'allà. Els grups que no s'han pogut mirar compten com a taules, i el
motor els torna a mirar sencers.

**Limitació.** Una taula en un `.json` amb una altra forma (per columnes, o dins
d'una clau `data`) es tracta com a document.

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

- **Criteri A**: cada tag és una versió. El commit, la data i els autors surten
  de `list_repo_commits` del tag. El SHA de `list_repo_refs` no serveix: en un
  **tag anotat** és el de l'objecte tag, que no és cap commit (decisió T-46).
- **Criteri B** (la majoria: 3.141 dels 3.258 elegibles):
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

Codi: `eligibility_scan.run_classification` decideix què es compara, i el motor
(`src/diffengine/`) ho compara. És l'única fase que **descarrega contingut**, i
per això només es fa amb els elegibles.

### 9.1 Què es compara

De `versions.csv`, `version_pairs` treu les **comparacions**: cada versió contra
la següent, per ordre de data (T-23). Els commits de dins d'una sessió no es
comparen entre ells. Per a cada comparació (`pairs.compare_revisions`):

1. Es llisten els fitxers de dades tabulars de les dues revisions.
2. Si són els mateixos i tenen el mateix contingut, no es descarrega res.
3. Si no, es baixen tots, es llegeixen com una sola taula per versió i es
   comparen (secció 9.2).

Cada comparació acaba amb un **estat**, que queda a `comparison_status.csv`
encara que no hi hagi cap codi. Així es distingeix "sense canvis" de "no s'ha
pogut comparar". Els de les 6.047 comparacions de les 17 execucions:

| Estat | Què vol dir | Quantes |
|---|---|---:|
| `ok` | S'ha comparat | 2.924 |
| `identical_content` | Els fitxers són idèntics: feta, i sense canvis | 71 |
| `too_large` | Les dues versions sumen més de `--max-dataset-mb` (500 MB per defecte) | 1.413 |
| `mixed_columns` | Els fitxers d'una versió no tenen tots les mateixes columnes | 1.251 |
| `memory_error` | Caldria més memòria que `--max-memory-mb` (6.144 MB per defecte) | 145 |
| `parse_failed` | Algun fitxer no es pot llegir | 72 |
| `absent_old`, `absent_new`, `no_data` | Una de les dues versions, o cap, no té dades | 29 |
| `download_failed` | No s'ha pogut baixar | 0 |
| (sense estat) | La Fase 2 va fallar en tot el dataset (`failures.csv`) | 142 |

Les proporcions de tot el projecte es calculen sobre les **comparacions fetes**:
`ok` i `identical_content`, 2.995.

Els resultats s'escriuen dataset a dataset: si l'execució s'atura, es conserva
el que ja s'havia comparat (T-24, secció 6.2).

#### Límit de memòria

La mida dels fitxers no diu quanta memòria caldrà: a `run_1`, 511 MB de JSON van
arribar a 5,6 GB, i el sistema va aturar el pipeline. Per això cada parella es
compara en un **procés fill** (`diffengine.memory.run_with_memory_limit`). El
pare en vigila la memòria real i, si passa del límit, atura el fill: la parella
queda com a `memory_error` i se segueix amb la següent (T-59).

Per a una execució llarga, val més llançar el pipeline com a servei propi. Des
del terminal de VS Code, systemd pot aturar-ho tot quan només s'atura el fill:

```bash
systemd-run --user --unit=<nom> --working-directory="$PWD" \
  -p OOMPolicy=continue -p MemoryMax=4600M -p MemorySwapMax=0 \
  "$PWD/venv/bin/python" src/run_pipeline.py --max-memory-mb 4096 ...
```

`MemoryMax` ha de ser una mica més gran que `--max-memory-mb`.

### 9.2 El motor (`diffengine/`)

**La idea.** Abans de buscar canvis, el motor decideix **què correspon a què**:
quina columna i quina fila de la versió nova són quines de l'antiga. Un cop
aparellat tot, el que no té parella s'ha afegit o eliminat, i el que en té es
compara cel·la a cel·la.

El primer motor no ho feia: comparava les columnes pel nom i comptava les
files. Una columna reanomenada sortia com una d'eliminada i una d'afegida, i si
s'afegien 4.000 files i se n'eliminaven 24.000, només veia que n'hi havia menys.

| Pas | Què fa | Mòduls |
|---|---|---|
| 1 | Trobar els fitxers del dataset a cada revisió i decidir si cal comparar-los | `datafiles.py`, `pairs.py` |
| 2 | Llegir-los com una sola taula i deduir el tipus de cada columna | `load.py` |
| 3 | Aparellar columnes i files | `columns.py`, `rows.py`, `transforms.py` |
| 4 | Detectar els canvis | `detectors/`, un fitxer per categoria de nivell 1 |
| 5 | Escriure el resultat | `output.py` |

`engine.py` és l'índex dels passos, `config.py` té tots els llindars explicats i
`memory.py`, el límit de memòria.

#### Pas 2: llegir el dataset (`load.load_files`)

Un repositori pot tenir molts fitxers, i de formats diferents. Cada revisió es
llegeix pel seu compte (T-44 i T-45):

```
fitxers del dataset
  │
  ├─ 1. es llegeix cada fitxer
  │      ├─ .csv/.tsv/.parquet/.jsonl que no es pot llegir → parse_failed (tota la versió)
  │      └─ .json que no és una llista de registres       → document: s'ignora
  │                                                         (si és l'únic fitxer → parse_failed)
  ├─ 2. si només n'hi ha un, és el dataset
  ├─ 3. si no tenen tots les mateixes columnes → mixed_columns, no es compara
  ├─ 4. s'ignora cada fitxer que repeteix files d'un altre més gran
  └─ 5. s'uneixen en ordre
```

- **Documents JSON.** És la mateixa regla que a la Fase 0 (secció 7.3), ara amb
  el fitxer sencer. Que pandas el pugui llegir no vol dir que sigui una taula.
- **Files repetides (punt 4 de l'arbre).** Un fitxer que agrega els altres (p.e. `overall`)
  duplicaria les files. Es recorren de més files a menys, i es conserva cada un
  que no en comparteix cap amb els ja conservats. Les repeticions de dins d'un
  mateix fitxer són dades.
- **Formats diferents (punt 5).** El tipus d'una columna es dedueix dels valors,
  no del que diu pandas: una columna d'enters amb un buit continua sent
  d'enters. Si ve de més d'un format, és numèrica si ho són tots els seus valors.
- **Valors absents.** `?`, `NA`, `null`, `-` i la cel·la buida es llegeixen tots
  com el mateix buit. Per això el motor no veu si només canvia com s'escriuen.

Els fitxers que no s'han llegit es compten a `n_files_dropped_*` de
`comparison_status.csv`.

#### Pas 3: aparellar columnes i files

**Columnes** (`columns.py`):

1. Pel **nom**, també si només canvien els separadors (`marital-status` i
   `marital.status`).
2. Les que queden, pel **contingut** a les files ja aparellades. `sex` i
   `is_male` són la mateixa columna si `Male` sempre passa a `True` i `Female`,
   a `False`. També ho són si els valors són idèntics o si els explica una
   fórmula (multiplicar per 1.000, un logaritme...).

**Files** (`rows.py`):

1. Per una columna **clau**, si n'hi ha: sense buits, amb valors únics a les
   dues versions i amb la majoria en comú. Un número de fila no compta.
2. Si no, les files **idèntiques**, amb un hash de cada fila.
3. Després, les que només tenen una o dues cel·les editades.

Si hi ha files iguals entre elles, no se sap quina va amb quina: la parella es
marca com a dubtosa i no serveix per jutjar ni els valors ni l'ordre. Columnes i
files s'ajuden, perquè amb més columnes aparellades es reconeixen més files: per
això el motor alterna els dos aparellaments fins a dues vegades.

#### Pas 4: detectar els canvis

| Codis | Quan surten |
|---|---|
| C210 | Les columnes que hi ha a les dues versions estan en un altre ordre |
| C221, C222 | Hi ha una columna nova sense parella, o una d'antiga |
| C223 | Una parella de columnes té noms diferents |
| C311, C321 | Una columna passa de categòrica a numèrica (C311) o al revés (C321): el codi el dona el tipus antic. També és C321 passar de decimals a enters |
| C312, C322 | Canvien els valors d'una columna categòrica (C312) o numèrica (C322) a les files aparellades |
| C323 | Una columna numèrica té els mateixos valors, escrits d'una altra manera |
| C410 | Les files aparellades sense dubte surten en un altre ordre |
| C421, C422 | Hi ha files noves sense parella, o files antigues |
| C510, C520 | A les files aparellades, una cel·la amb valor queda buida (C510), o una de buida s'omple (C520) |
| C530 | A les files aparellades, canvia la distribució d'una columna o la correlació entre dues |

Els C5xx **només miren les files aparellades**, perquè afegir o eliminar files ja
és C421 o C422 (T-43). Si no se n'ha pogut aparellar cap, comparen les columnes
senceres. Per als canvis de distribució i de correlació cal una diferència mínima
(0,1; per a la distribució, `--min-distribution-distance`) i que una prova
estadística la confirmi.

#### Pas 5: el resultat

`change_classification.csv` té una fila per comparació i codi. El motor també
sap a quina columna passa i per què (p.e. C422 `had_nulls`: s'han eliminat les
files amb algun buit), però el pipeline no ho desa. Es veu a
`data/census_income/run_<id>/classification.csv` (secció 14.2).

**Límits.** Si una columna canvia de nom i també de valors, de manera que no es
poden relacionar, surt com a C222 i C221. I amb moltes files idèntiques entre
elles pot sortir un C410 que no hi és.

---

## 10. Fase 3 — Magatzem de dades

Un sol fitxer DuckDB, `data/warehouse/hf_changes.duckdb`, construït amb dbt.
**Les execucions s'hi acumulen**: cada una s'afegeix al costat de les anteriors,
i cap en substitueix una altra (T-49). La interfície i les figures només
llegeixen l'última capa, la gold.

```
bronze  data/run_<id>/*.csv, funnel_summary.json        el que escriu el pipeline (no es toca mai)
  │
  ▼
silver  warehouse/models/staging/stg_*.sql              els tipus de cada columna, de l'execució que es carrega
  │     warehouse/models/history/hist_*.sql             les files de totes les execucions carregades
  │     warehouse/models/intermediate/int_*             la mostra actual (una fila per dataset), mesures i intervals
  ▼
gold    warehouse/models/marts/core/                    les dues estrelles: versions i datasets
        warehouse/models/marts/analysis/                marts: una taula per pregunta
```

### 10.1 Com es regenera

Des de l'arrel del repositori:

```bash
python src/build_warehouse.py --run-dir data/run_<id>           # hi afegeix una execució
python src/build_warehouse.py --metadata-dir data/metadata_<id> # hi afegeix els codis de l'eina de MLEvol
python src/build_warehouse.py --rebuild                         # el torna a fer amb tot el de data/
python src/export_star.py                                       # copia la capa gold a web/data/ (secció 10.4)
dbt build --project-dir warehouse --profiles-dir warehouse      # prova amb la fixture sintètica (la de la CI)
```

`run_pipeline.py` fa el primer pas tot sol en acabar la Fase 2. Les proves amb
`--max-scanned` van a un magatzem a part, `data/warehouse/run_<id>.duckdb`. El
magatzem no és a git: en un clon nou es fa amb `--rebuild`, que triga un minut i
mig amb les 17 execucions i dona un fitxer de 52 MB.

**Què hi ha carregat:** 13 execucions del Joan, de 2.000 datasets, i 4 de MLEvol,
de 5.000, fetes amb el mateix codi (`run_931` a `run_934`).

**Un dataset compta un sol cop.** Les mostres són aleatòries i independents, i
algun dataset surt a més d'una. De les 46.000 files, 45.245 són datasets
diferents: 25.683 de les execucions del Joan i 20.000 de les de MLEvol, menys
438 que són a totes dues bandes. D'un dataset repetit es queda l'execució on
s'ha pogut classificar i, si n'hi ha més d'una, la més recent. La càrrega avisa
si els resultats no coincideixen (T-77).

**Un sol criteri d'elegibilitat** (T-60). Només es carreguen execucions amb el
criteri actual: els mateixos `session_gap_hours`, `max_commits` i `max_versions`
que el codi, que cada execució desa a `funnel_summary.json`. `--run-dir` rebutja
les altres, i `--rebuild` les salta. Per aprofitar-ne la mostra,
`reprocess_runs.py` la torna a passar per les Fases 0-2 en una carpeta nova.

**Els codis de MLEvol** (`--metadata-dir`) s'afegeixen a la comparació que té el
mateix dataset i els mateixos commits. No canvien els codis del motor, ni les
versions ni els estats. El log diu quants no troben cap comparació.

**L'origen.** Cada execució i cada codi diuen qui els va fer, `Joan` o
`MLEvol`. Les execucions de MLEvol són a la seed `run_origins`, i s'hi han
d'afegir abans de carregar-les.

**Detalls de dbt.** Les variables són `run_dir` (per defecte, la fixture) i
`census_dir` (`data/census_income/run_2/`); `WAREHOUSE_PATH` diu on es desa el
fitxer. Els models `history` no es buiden ni amb `--full-refresh`, perquè s'hi
perdrien les altres execucions.

### 10.2 Capes

#### Silver

- **Staging** (`stg_*`): una vista per fitxer de bronze, que hi posa els tipus.
  Les dates passen a UTC.
- **History** (`hist_*`): les mateixes files, de totes les execucions, amb el
  `run_id`. Tornar a carregar una execució en substitueix les files.
- **Intermediate** (`int_*`): la **mostra actual**, amb una execució per dataset.
  Tota la resta del magatzem en surt. També hi ha:
  - `int_version_measures` i `int_dataset_measures`: les mesures de cada versió
    i de cada dataset;
  - `int_repeated_datasets`: els datasets que són a més d'una execució;
  - `int_dataset_bins`: els **intervals k-means**. Cada mesura es divideix en 3
    grups sobre `log1p` del valor: `Few/Medium/Many` per a les descàrregues i
    `Low/Medium/High` per a la resta. La mida, les files i les columnes de
    l'última versió fan servir els grups de la primera, perquè passar de `Low` a
    `Medium` vulgui dir que el dataset ha crescut (T-78).

  Un recompte que no s'ha llegit és buit, no 0 (T-79): els commits tabulars, per
  exemple, només se saben dels datasets que s'han clonat.

#### Gold: les dues estrelles

Una estrella és una taula de **fets** (les mesures) envoltada de **dimensions**
(per què es pot filtrar o agrupar). N'hi ha dues, validades pel director (T-62):

```
 una fila per versió                       una fila per dataset de la mostra
 fact_version                              fact_dataset
  ├─ dim_dataset                            ├─ dim_owner
  ├─ dim_time (data del commit)             ├─ dim_time (data de creació)
  ├─ dim_differences                        ├─ dim_eligibility
  ├─ dim_version_kind                       ├─ dim_license
  ├─ dim_version_position                   ├─ dim_dataset_profile
  └─ dim_run                                └─ dim_run
```

Les mesures:

- **`fact_version`**: dies des de la versió anterior (`conception_days`) i fins a
  la següent (`lifespan_days`), mida i nombre de fitxers de dades i de
  metadades, commits de la sessió, files i columnes.
- **`fact_dataset`**: tags, branques, commits, commits tabulars, versions
  trobades a la Fase 0 (`num_versions_found`) i comparades (`n_versions`), i la
  mida, els fitxers, les files i les columnes de la primera versió (`initial_*`)
  i de l'última (`final_*`) de les que es guarden, 10 com a màxim. Les que surten
  de les versions només les tenen els elegibles.

Les dimensions:

| Dimensió | Què és |
|---|---|
| `dim_dataset` | Els atributs de cada dataset: autor, creació, elegibilitat, on s'atura a la Fase 0, llicència i intervals k-means |
| `dim_differences` | Les diferències d'una versió amb l'anterior. Una fila per **combinació** de codis (`C221+C421`), estat i origen, més `first_version`, `no_changes` i `not_compared`. Té un indicador per dimensió, categoria i codi de la taxonomia (`has_schema`, `has_c200`, `has_c221`...) |
| `dim_time` | Hores: any, trimestre, mes, dia i hora |
| `dim_version_kind`, `dim_version_position` | `tag` o `commit`; `First`, `Intermediate` o `Last` |
| `dim_dataset_profile` | Una fila per combinació dels nou intervals k-means |
| `dim_eligibility` | Elegibilitat (`Si`, `Restringit`, `NoElegible`), criteri (`A`, `B`) i on s'atura a la Fase 0 |
| `dim_owner`, `dim_license` | L'autor, i la combinació de llicències: un dataset en pot declarar més d'una |
| `dim_run` | L'execució d'on surt la fila, el dia i qui la va fer |
| `dim_kind_of_change` | Els 22 codis amb la jerarquia de la taxonomia. No la fa servir cap fet: és la llista de codis de `dim_differences` |

Les claus són l'md5 de la clau natural (macro `surrogate_key`). Cap clau forana
és buida: cada dimensió té un membre `Unknown`, amb la clau `-1`.

#### Gold: els marts

Una taula per pregunta, amb la pregunta i les columnes descrites a
`warehouse/models/marts/analysis/_analysis.yml`. Els que més es fan servir:

- `mart_star_versions` i `mart_star_datasets`: cada estrella en una sola taula,
  la que llegeix la interfície (T-70).
- `mart_change_units`: una fila per comparació, amb l'estat. És la base de les
  **proporcions**, que només compten les comparacions fetes. Un codi de MLEvol
  pot sortir en una que no s'ha fet: es veu a la versió, però no hi compta.
- `mart_version_codes`: una fila per versió i codi.
- `mart_version_detail`: el commit, l'etiqueta i la data exacta de cada versió.
- `mart_funnel`: l'embut de la secció 7.2.
- `mart_code_frequency`, `mart_changes_by_quarter`, `mart_criterion_comparison` i
  `mart_census_validation`: els de les figures de la memòria.

### 10.3 Tests i limitacions

`dbt build` construeix els models i en passa els tests. Els genèrics miren
claus, relacions i valors admesos. Els de `warehouse/tests/` són de dos tipus:

- `reconcile_*.sql`: les xifres del magatzem són les que va escriure el pipeline.
- `assert_*.sql`: els marts són coherents entre ells, totes les execucions tenen
  el mateix criteri i els datasets repetits coincideixen (aquest només avisa).

**Limitació.** La data de creació, la llicència i les descàrregues surten del
llistat del mostreig. A les mostres refetes amb `reprocess_runs.py` no n'hi ha i
es demanen a cada dataset: els restringits (403) i els esborrats no en tenen.

### 10.4 Interfície i publicació

`ui/` és una aplicació de Streamlit en anglès, de només lectura sobre la capa
gold (T-50). Cap pàgina té SQL: tot passa per `ui/data.py`.

```bash
streamlit run ui/app.py                                                # el magatzem local
WAREHOUSE_PATH=web/data/hf_star_schema.duckdb streamlit run ui/app.py  # les dades publicades
```

| Pàgina | Què hi ha |
|---|---|
| Home | Un resum del projecte, les xifres clau (cada una amb un enllaç a la pàgina del detall), els 22 codis i les dades per descarregar |
| Datasets | L'estrella dels datasets: un filtre per dimensió, un resum, gràfics per data de creació i un *roll-up* per qualsevol atribut |
| Versions | L'estrella de les versions, igual, amb la data del commit |
| Explorer | Un dataset (`?dataset=` a l'adreça): versions, comparacions i codis. Si no és elegible, el filtre on s'ha aturat |

**Datasets i Versions són la mateixa pàgina** amb un model diferent: `ui/star.py`
declara les dimensions, els atributs i les mesures de cada estrella, i
`ui/star_view.py` els dibuixa. Per afegir un filtre n'hi ha prou amb declarar-lo
a `star.py`, si la columna ja és al mart. Com es comporten (T-65):

- **Filtres.** Els atributs es combinen amb AND. Alguns tenen pare (any →
  trimestre → mes; dimensió → nivell 1 → 2 → 3), i el fill només ofereix els
  valors que hi van a sota. Mentre no se'n tria cap, surt marcat *All* (T-80).
- **Files sense valor.** Tenen un valor propi (`Unknown` o "None"), i així triar
  tots els valors dona sempre el total. Les llicències són una llista: un dataset
  compta a cada una de les seves.
- **Mitjanes (*mean*).** Porten al costat la mediana i de quantes files surten,
  perquè poques files enormes les arrosseguen (T-73).
- **L'ajuda de cada xifra.** Diu què és, el total si se suma, la mitjana, la
  mediana i de quants elegibles se sap (T-79). *Versions found* surt de més
  datasets que els elegibles: 76 tenen versions, però les dades no hi canvien mai.
- ***Oldest* i *Latest version kept*.** La versió més antiga i la més recent de
  les que es guarden. Un desplegable a dalt de la pàgina ho explica.
- **Gràfics en el temps.** Un punt per trimestre: la mediana, amb una banda per
  al 50 % central o, en les mesures que se sumen, la mitjana. Els trimestres amb
  menys de 5 files no surten.
- ***Roll-up*.** El gràfic té els 15 grups més grans; la taula, fins a 1.000. Els
  grups on la mesura és 0 o no se sap no hi surten, i es diu quants són (T-80).
- **Origen.** La interfície no diu qui va fer cada execució ni cada codi (T-72).
  És al magatzem i als CSV.

**Què es publica.** `src/export_star.py` escriu quatre fitxers a `web/data/`:

| Fitxer | Què és |
|---|---|
| `hf_star_schema.duckdb` | La capa gold sencera (25 MB) |
| `hf_star_schema_csv.zip` | Dos CSV desnormalitzats, un per estrella: `versions.csv` i `datasets.csv` |
| `app.duckdb` | Només les taules que llegeix la interfície (12 MB), perquè la pàgina carregui abans (T-74) |
| `sizes.json` | La mida de cada fitxer un cop extret, que es veu a Home |

**Com funciona la pàgina.** No hi ha cap servidor: `web/index.html` carrega
stlite (Streamlit dins del navegador), que executa `ui/app.py` amb `app.duckdb`.
La primera càrrega triga entre 15 i 30 s. Vercel la construeix amb `node
web/build.mjs`, que copia `web/` i `ui/` a `dist/`. Publica la branca `main`, i
cada branca amb push té la seva pàgina de prova (*preview*).

**Per publicar dades noves:** `build_warehouse.py`, `export_star.py`, commit de
`web/data/` i pull request.

---

## 11. Fitxers que es generen

Cada execució crea **`data/run_<id>/`** (un número nou, mai sobreescriu) i hi
desa tot. Aquestes carpetes no es modifiquen mai.

| Fitxer | Fase | Una fila per... |
|---|---|---|
| `eligibility_report.csv` | 0 | dataset de la mostra |
| `funnel_summary.json` | 0 | (un sol resum de l'execució) |
| `versions.csv` | 1 | versió |
| `change_classification.csv` | 2 | comparació i codi |
| `comparison_status.csv` | 2 | comparació, també si no té cap codi |
| `failures.csv` | totes | fallada (només si n'hi ha) |

**`eligibility_report.csv`**

- `dataset_id`, `status` (`classified`, `access_restricted` o `error`),
  `error_category` i `error`.
- `eligible` i `eligibility_reason`: el criteri que compleix, o el filtre on
  s'ha aturat (secció 7.2).
- `num_tags`, `num_branches`, `num_commits`, `num_tabular_commits` i
  `num_versions` (les trobades, abans del límit de 10). Cada una només hi és si
  el dataset ha arribat al filtre que la calcula.
- `num_data_files` i `tabular_file_share`: quants fitxers de dades té i quina
  part són tabulars. `num_json_documents` i `json_documents`: els JSON que són
  documents (secció 7.3).
- `created_at`, `license` i `downloads` (els dels últims 30 dies).

**`funnel_summary.json`**: els recomptes i les proporcions de la secció 7.4, el
criteri de l'execució (`session_gap_hours`, `max_commits`, `max_versions`) i la
durada de cada fase (`duration_*_s`).

**`versions.csv`**

- `dataset_id`, `version_label`, `version_order`, `version_source` (`tag` o
  `commit_session`), `commit_sha`, `commit_date`, `authors`,
  `session_commit_count` i `status`.
- `approx_size_bytes` (tot el repositori), repartida en `data_size_bytes` i
  `metadata_size_bytes`, amb `n_data_files` i `n_metadata_files`.

**`change_classification.csv`**: `dataset_id`, `version_from` i `version_to` (els
`commit_sha` de `versions.csv`), `code` i `description`.

**`comparison_status.csv`**

- `dataset_id`, `version_from`, `version_to`, `status` (secció 9.1) i `n_codes`.
- De cada versió (`_from` i `_to`): `format`, `n_files`, `n_files_dropped` (els
  que no s'han llegit), `n_rows` i `n_columns`.
- `size_bytes`: la mida de les dues versions, sumades.

**`failures.csv`**: `timestamp`, `source` (la fase), `dataset_id`,
`error_category`, `error_message` i `retries_attempted`.

### Altres carpetes de `data/`

- **`data/warehouse/`**: el magatzem (secció 10), fora de git.
- **`data/census_income/run_<id>/`**: la validació del motor (secció 14.2).
- **`data/metadata_<id>/`**: els codis de l'eina de MLEvol, sobre les mateixes
  comparacions. Els noms dels fitxers són fixos:

| Fitxer | Contingut |
|---|---|
| `change_classification.csv` | Obligatori. Les mateixes columnes que el de la Fase 2, només amb C000, C100, C610, C621, C622, C710 i C720. `version_from` i `version_to` han de ser els SHA de `comparison_status.csv`. |
| `change_evidence.csv` | Opcional. Una fila per canvi trobat, compti o no: `dataset_id, version_from, version_to, code, elemento, description, evidence, file, origin, interes` (T-48). |

---

## 12. Gestió d'errors de l'API Hugging Face (`errors.py`)

- `with_retry(fn, ...)` embolcalla **totes** les crides a HF. Reintenta
  només els 429 i els errors de xarxa, fins a 5 intents, amb espera. Qualsevol
  altre error es propaga a la primera. Configurable amb `--retry-*`.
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
- Si el clon falla 3 vegades, el dataset queda com a error i se'n continua amb el
  següent (secció 7.2). Si `git` no està instal·lat, s'avisa un sol cop per
  execució.

---

## 13. Cost i complexitat

El cost no el posa el càlcul local, sinó **les crides a l'API i els bytes
descarregats**. Per això les decisions limiten *quantes* crides i descàrregues
es fan.

**Quant triga una mostra de 2.000 datasets** (`run_1` a `run_13`, les fases que en
tenen la durada):

| Etapa | Mediana | De... a... |
|---|---|---|
| Recórrer la població (~1M datasets) | 5 min | només a `run_1`: les altres refan una mostra que ja hi era |
| Elegibilitat | 25 min | 22 a 29 min |
| Fase 1 | 4 min | 2 a 11 min |
| Fase 2 | 1 h 30 min | 35 min a 4 h 40 min |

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
  per aquest hash. Un milió de files sense identificador es comparen en uns
  70 s, amb 1,9 GB de memòria.

**Límits fixos**, constants del codi:

| Límit | Valor | Constant |
|---|---|---|
| Commits per dataset | 500 (T-54) | `MAX_COMMITS` |
| Versions que es comparen per dataset | 10 (T-55) | `MAX_VERSIONS` |
| Grups de JSON que es miren per dataset | 250 (T-57) | `MAX_JSON_PROBES` |
| Temps per clonar | 60 s, 3 intents | `GIT_CLONE_TIMEOUT_S` |

**Límits que són paràmetres de l'execució:**

| Opció | Per defecte | Què limita |
|---|---|---|
| `--max-dataset-mb` | 500 MB | La mida de les dues versions, sumades (T-35) |
| `--max-memory-mb` | 6.144 MB | La memòria de cada comparació (T-59) |
| `--min-distribution-distance` | 0,1 | El canvi mínim de distribució per a un C530 (T-40) |
| `--formats` | `config/formats.toml` | Els formats que són dades (T-42) |

---

## 14. Validació i resultats

### 14.1 Tests

Més de 500 tests de `pytest` (secció 5.2) i els tests de dbt (secció 10.3).
Cap necessita xarxa ni token.

### 14.2 Validació del motor amb Census Income

`validate_census_income.py` compara D1-D7 amb D0 (secció 2.7) amb el mateix
motor de la Fase 2, i contrasta el resultat amb la Taula 1 del paper, codi per
codi i sense C100. Hi ha un **encert** si el paper i el motor marquen el codi, un
codi **que falta** si només ho fa el paper, i un **de més** si només ho fa el
motor.

D0 és `adult.data`, un dels dos fitxers de la UCI (l'altre és `adult.test`). És
l'únic amb què quadren els codis de files de la taula: D1, D2 i D5 en tenen
exactament les mateixes files. Cada versió es llegeix a una revisió fixada, la
més recent abans del paper.

| | Codis de la taula trobats | De més | Precisió | Recall | F1 |
|---|---|---:|---:|---:|---:|
| Primer motor | 20 de 26 | 11 | 64,5 % | 76,9 % | 70,2 % |
| **Motor actual, amb els C5xx del paper** (`run_2`) | **26 de 26** | 11 | **70,3 %** | **100 %** | **82,5 %** |
| Motor actual, amb els C5xx revisats (`run_3`) | 25 de 26 | 9 | 73,5 % | 96,2 % | 83,3 % |

**Per què hi ha dos resultats del mateix motor.** La Taula 1 fa servir la
taxonomia del paper, on un C5xx també pot venir d'afegir o eliminar files. En la
revisada, els C5xx només miren les files que són a les dues versions (T-43). Els
codis han canviat de significat, i per tant la taula ja no serveix per
validar-los. En tornar-ho a executar el 26 de desembre de 2026, només canvien
tres codis, i els tres per això:

- **C530 de D6** (ara falta): l'autor equilibra les classes, del 24 % al 50 %,
  eliminant files, i no canviant-ne els valors.
- **C510 de D6 i de D7** (ja no són de més): els `?` desapareixen perquè
  s'eliminen senceres les 2.399 files que en tenien.

El magatzem (`mart_census_validation`) i la figura `fig_census_validation.png` es
queden amb `run_2`, que és el que fa servir la mateixa definició que la taula.

**Els 9 codis de més no són errors del motor.** Són canvis que hi ha a les dades
i que la taula no recull:

| Codi | Versions | Què hi ha a les dades |
|---|---|---|
| C421 | D3, D4, D6 | Files que només són a `adult.test`. La taula compta files i, com que en total n'hi ha menys, no les veu |
| C422 | D7 | No hi ha cap de les 2.399 files d'`adult.data` amb algun `?`. En total n'hi ha més, i la taula no ho veu |
| C222 | D3, D6 | Desapareixen `education-num` (D3) i `fnlwgt` (D6) |
| C410 | D4, D6 | Les files estan en un altre ordre. D4 té les mateixes que D3, on la taula sí que ho marca |
| C311 | D7 | Les columnes categòriques passen a nombres. A D3 i D4 la taula sí que ho marca |

**Què no valida.** La Taula 1 només fa servir 10 dels 15 codis del motor. C321,
C322, C323, C510 i C520 no hi surten mai, i només estan provats amb els tests.

L'estudi complet (el primer motor, d'on surten les files de cada versió i cada
cas) ja no és al repositori, però sí al seu historial:
`git show b9a668c:docs/validacio_census_income.md`.

---

## 15. Convencions i on trobar més informació

### Convencions

- **Git Flow** (`docs/GIT_FLOW.md`): `main` i `develop` estan protegides. Es
  treballa en `feature/*` o `fix/*`, i s'entra a `develop` per pull request.
- **Missatges de commit** en anglès i amb prefix: `feat:`, `fix:`, `docs:`,
  `refactor:`, `test:`, `chore:`.
- **CI** (`.github/workflows/ci.yml`): a cada push i pull request, `ruff`,
  `pytest`, `dbt build` amb la fixture i la imatge Docker.
- **Docstrings** en català, format Sphinx (`:param:`, `:return:`) i curts: què fa
  la funció. El perquè de les decisions va a `decisions_tfg.txt`.
- **Una carpeta numerada per execució**: cap resultat se sobreescriu mai.
- **Resultats i errors separats**: cada fase té el seu CSV, i les fallades van
  sempre a `failures.csv`.

### Documents

- `docs/README.md`: l'ordre de lectura.
- `docs/taxonomy.md`: els 22 codis, amb la jerarquia i les notes.
- `docs/decisions_tfg.txt`: totes les decisions, amb el seu perquè.
- `docs/GIT_FLOW.md`: branques, pull requests, CI i publicació.
- `docs/figures/README.md`: les figures de la memòria i com es regeneren.
