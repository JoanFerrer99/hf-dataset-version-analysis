# HF Dataset Version Analysis

Treball de Fi de Grau (GEI, UPC – FIB). Director: Alberto Abelló.

**Tauler interactiu:** <https://hf-dataset-version-analysis.vercel.app/>

**Com canvien els datasets de Hugging Face d'una versió a la següent, i amb
quina freqüència apareix cada tipus de canvi?** El projecte és un pipeline
automàtic que agafa una mostra aleatòria dels datasets del Hub, troba els que
tenen més d'una versió real, compara cada versió amb la següent i classifica
les diferències amb la taxonomia de canvis del grup (codis C210–C530). Els
resultats es carreguen en un esquema en estrella (DuckDB + dbt) i es consulten
amb una interfície web.

> *In English:* an automated pipeline that samples Hugging Face datasets,
> finds the ones with several real versions, compares consecutive versions and
> classifies each difference with a change taxonomy. The results live in a
> DuckDB star schema with a read-only web interface.

## Estat actual (21 de desembre de 2026)

17 execucions amb el mateix criteri d'elegibilitat:
- 13 de 2.000 datasets aleatoris cadascuna (`data/run_1` a
  `data/run_13`);
- 4 que incorporen els codis de metadades, de 5.000 cadascuna, fetes amb el mateix codi
  (`data/run_931` a `data/run_934`).

Els datasets que surten a més d'una execució es compten un cop.

| | |
|---|---|
| Datasets de la mostra | 45.245 |
| Elegibles (amb ≥2 versions reals) | 3.258 (7,7%): 117 pel Criteri A i 3.141 pel B |
| Versions | 9.294 |
| Comparacions (cada versió amb la següent) | 6.047 |
| Comparacions fetes | 2.995, i 2.734 tenen algun canvi (91%) |

Les comparacions que no es fan són, sobretot, de dos tipus:
- datasets de més de 500 MB (`too_large`);
- datasets amb fitxers de columnes diferents (`mixed_columns`).

Els codis de metadades i d'emmagatzematge (C000, C100, C6xx, C7xx) els
detecta l'eina de MLEvol. El magatzem en té 1.309 (`data/metadata_1`).

El magatzem i els CSV diuen qui ha fet cada execució i cada codi (`origin`:
Joan o MLEvol). La interfície no ho mostra.

## Veure els resultats

**Al navegador, sense instal·lar res:** [la pàgina publicada a Vercel](https://hf-dataset-version-analysis.vercel.app/)

**En local,** amb les dades publicades que ja hi ha al repositori
(`web/data/`). No cal cap token:

```bash
git clone https://github.com/JoanFerrer99/hf-dataset-version-analysis.git
cd hf-dataset-version-analysis
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
WAREHOUSE_PATH=web/data/hf_star_schema.duckdb streamlit run ui/app.py   # s'obre sola al navegador
```

O amb Docker: `docker compose up ui`. La interfície queda al port 8501 de
l'ordinador on s'executa.

La interfície, en anglès, té quatre pàgines:
- **Home**: xifres clau i descàrregues;
- **Datasets** i **Versions**: les dues estrelles, amb filtres per dimensió;
- **Explorer**: un dataset, amb les versions, les comparacions i els codis.

**Les dades:**
- `web/data/hf_star_schema.duckdb`: la capa gold sencera;
- `web/data/hf_star_schema_csv.zip`: dos CSV desnormalitzats, un per
  estrella (`versions.csv` i `datasets.csv`).

Les taules del DuckDB són les de `docs/architecture.md`, secció 10.2.

## Estructura

| Carpeta | Contingut |
|---|---|
| `src/` | El pipeline: `run_pipeline.py` (orquestrador), un script per fase, el motor de detecció de canvis (`src/diffengine/`) i les figures de la memòria (`src/figures/`) |
| `warehouse/` | El magatzem (Fase 3): projecte dbt sobre DuckDB |
| `ui/` | La interfície (Streamlit, en anglès), de només lectura sobre la capa gold |
| `web/` | La pàgina publicada: la mateixa interfície al navegador (stlite) i les dades per descarregar (`web/data/`) |
| `tests/` | Tests (`pytest`), sense xarxa; `tests/fixtures/run_sample/` és una execució sintètica |
| `data/` | Resultats: una carpeta per execució (`data/run_<id>/`, no es modifica mai), el magatzem (`data/warehouse/`, fora de git) i la validació de Census Income (`data/census_income/`) |
| `docs/` | Documentació. **Ordre de lectura: [`docs/README.md`](docs/README.md)** |


## Executar el pipeline

Cal Python 3.12, `git` i un token de Hugging Face. El pipeline només llegeix
dades públiques: no escriu mai res al Hub.

1. Entorn i dependències:
   ```bash
   python3 -m venv venv && source venv/bin/activate
   pip install -r requirements.txt
   ```
2. Token: a [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens),
   *New token*, amb el rol **Read**. Desa'l en un fitxer `.env` a l'arrel:
   ```bash
   echo "HF_TOKEN=hf_el_teu_token" > .env
   ```
   `.env` és a `.gitignore`: no el pugis mai. Si es filtra, revoca'l a la
   mateixa pàgina.
3. Execució:
   ```bash
   python src/run_pipeline.py --sample-size 50 --threads 4 --seed 42 --max-scanned 5000   # prova ràpida
   python src/run_pipeline.py --sample-size 2000 --threads 4 --seed 42                     # execució real (hores)
   ```

Cada execució crea `data/run_<id>/` (`eligibility_report.csv`,
`funnel_summary.json`, `versions.csv`, `change_classification.csv`,
`comparison_status.csv` i, si n'hi ha, `failures.csv`) i l'afegeix al
magatzem compartit. Les proves amb `--max-scanned` van a un magatzem a part.
Sense arguments, els scripts mostren l'ajuda i surten.

Una sola fase, per depurar:

```bash
python src/eligibility_scan.py --sample-size 50 --threads 4 --seed 42           # Fase 0: mostra i elegibilitat
python src/version_extractor.py --input data/run_<id>/eligibility_report.csv    # Fase 1: versions
python src/eligibility_scan.py --classify-versions data/run_<id>/versions.csv   # Fase 2: canvis
python src/build_warehouse.py --run-dir data/run_<id>                           # Fase 3: magatzem
```

**Amb Docker,** sense instal·lar Python (cal el mateix `.env`):

```bash
docker compose build                     # torna-la a fer sempre que canviï el codi
docker compose run --rm run-pipeline --sample-size 50 --threads 4 --seed 42 --max-scanned 5000
```

`data/` es munta com a volum: els resultats surten al repositori, com en
local. La resta de serveis (una fase cada un) són a `docker-compose.yml`.

### Opcions

| Opció | Què fa |
|---|---|
| `--sample-size`, `--seed` | Mida de la mostra i llavor (mostra reproduïble) |
| `--threads` | Datasets en paral·lel |
| `--max-scanned` | Recorre només una part de la població; només per a proves, perquè esbiaixa la mostra |
| `--max-dataset-mb` | Mida màxima del dataset (les dues versions, sumades), 500 MB per defecte; els més grans queden `too_large` |
| `--min-distribution-distance` | Distància mínima entre distribucions per reportar un C530 (0,1 per defecte) |
| `--formats` | Formats tabulars de l'execució (p.e. `json,csv`), en lloc dels de `config/formats.toml` |
| `--input-csv` | Salta la Fase 0 i fa servir un report d'una execució anterior |
| `--skip-version-extraction`, `--skip-classification`, `--skip-warehouse` | Ometen una fase (i les que en depenen) |

## Magatzem, publicació i figures

El magatzem és un sol fitxer, `data/warehouse/hf_changes.duckdb`, amb totes
les execucions: cada execució nova s'hi afegeix i no en substitueix cap
(decisió T-49). Totes han de tenir el mateix criteri d'elegibilitat (decisió
T-60). Els codis de metadades de l'eina de MLEvol se sumen als del motor; què
ha de tenir la seva carpeta, a `docs/architecture.md`, secció 11.

```bash
python src/build_warehouse.py --run-dir data/run_<id>    # afegeix una execució (dbt build: models i tests)
python src/build_warehouse.py --metadata-dir data/metadata_<id>  # hi afegeix els codis de l'eina de MLEvol
python src/build_warehouse.py --rebuild                  # el torna a fer amb tot el de data/
streamlit run ui/app.py                                  # la interfície sobre aquest magatzem
python src/export_star.py                                # la capa gold a web/data/ (el que es publica)
python src/figures/make_all.py                           # figures de la memòria a docs/figures/
```

**Publicació.** Vercel executa `node web/build.mjs` i serveix `dist/`: la
interfície corre al navegador amb stlite, sobre `web/data/app.duckdb`.
Per publicar dades noves: `export_star.py`, commit de `web/data/` i pull
request; Vercel publica `main`.

La capçalera i les targetes de la interfície són components HTML amb Tailwind
(`ui/components/`). El CSS ja és compilat (`ui/static/tailwind.css`); només
cal tornar-lo a compilar si es canvien les classes (Node 20+):
`cd ui/styles && npm ci && npm run build`.

## Tests

```bash
ruff check src tests ui
pytest -q                                                        # sense xarxa ni token
dbt build --project-dir warehouse --profiles-dir warehouse       # el magatzem amb la fixture sintètica
```

La CI de GitHub fa el mateix a cada push i pull request, i construeix la
imatge Docker (`docs/GIT_FLOW.md`).

## Documentació: carpeta /docs

[`docs/README.md`](docs/README.md) té l'ordre de lectura. El més important:
`docs/architecture.md` (com funciona tot), `docs/taxonomy.md` (els codis) i
`docs/decisions_tfg.txt` (el perquè de cada decisió, T-xx).
