# HF Dataset Version Analysis

Aquest treball té com a objectiu analitzar com canvien els datasets allotjats al repositori de codi obert Hugging Face entre les seves versions successives. Per assolir aquest objectiu, es dissenyarà i implementarà un pipeline automatitzat que, mitjançant l'API pública de HF, permeti identificar els datasets amb múltiples versions, extreure'n les diferències rellevants entre versions consecutives i classificar el tipus de canvi produït.

## Estructura

| Carpeta | Contingut |
|---|---|
| `src/` | El pipeline: `run_pipeline.py` (orquestrador), les fases, el motor de detecció de canvis (`src/diffengine/`) i les figures de la memòria (`src/figures/`) |
| `warehouse/` | El magatzem de la Fase 3: projecte dbt sobre DuckDB (`docs/architecture.md`, secció 10) |
| `ui/` | La interfície de consulta (Streamlit, en anglès), de només lectura sobre el magatzem |
| `web/` | La pàgina publicada a Vercel: la mateixa interfície al navegador (stlite) i les dades per descarregar (`web/data/`) |
| `tests/` | Tests (`pytest`), sense xarxa; `tests/fixtures/run_sample/` és una execució sintètica |
| `data/` | Resultats: una carpeta per execució (`data/run_<id>/`) i les de la validació de Census Income (`data/census_income/run_<id>/`) |
| `docs/` | Documentació. **Ordre de lectura: `docs/README.md`** |

## Configuració

1. Crea i activa l'entorn virtual, i instal·la les dependències:
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Genera un token de Hugging Face** (necessari per fer les crides a l'API):
   1. Inicia sessió a [huggingface.co](https://huggingface.co) i ves a
      [Settings → Access Tokens](https://huggingface.co/settings/tokens).
   2. Fes clic a **"New token"**.
   3. Dona-li un nom (p.e. `tfg-dataset-analysis`) i tria el rol **"Read"**
      (n'hi ha prou: aquest pipeline només llegeix metadades públiques/gated
      de repositoris, mai n'escriu res).
   4. Copia el token generat (comença per `hf_...`). Només es mostra un cop.

3. **Desa el token en un fitxer `.env`** a l'arrel del repositori (al mateix
   nivell que `requirements.txt`):
   ```bash
   echo "HF_TOKEN=hf_el_teu_token_aqui" > .env
   ```
   El fitxer `.env` ja està exclòs a `.gitignore`: **no el pugis mai al
   repositori**. Si el token es filtra per error, revoca'l immediatament des
   de la mateixa pàgina de tokens i genera'n un de nou.

   El script falla ràpid amb un missatge clar (`Cap token HF detectat...`) si
   no troba `HF_TOKEN` a l'entorn, així que aquest pas és obligatori abans
   d'executar res.

## Executar sense Docker

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
echo "HF_TOKEN=hf_el_teu_token_aqui" > .env
python src/run_pipeline.py --sample-size 2000 --threads 4 --seed 42 # execucio principal
# Resultats a data/run_<id>/: eligibility_report.csv, funnel_summary.json, versions.csv, change_classification.csv
```

## Quickstart

```bash
source venv/bin/activate
python src/run_pipeline.py --sample-size 50 --threads 4 --seed 42 --max-scanned 5000  # prova rapida
python src/run_pipeline.py --sample-size 2000 --threads 4 --seed 42                    # execucio principal
```

`run_pipeline.py` és l'orquestrador: encadena mostreig+elegibilitat
(`eligibility_scan.py`, Fase 0-1), extracció de versions
(`version_extractor.py`, Fase 1b) i classificació de canvis dels elegibles
(Fase 2) en un sol comandament: cada fase llegeix el que escriu l'anterior
(la Fase 2 compara les versions de `versions.csv`), sense pas manual d'un
run a l'altre. `--skip-version-extraction` omet la Fase 1 i, per tant, la 2;
`--skip-classification` omet la Fase 2; `--input-csv <csv>` salta el
mostreig i reutilitza un CSV d'un run previ.

### Scripts individuals

Per a proves o depuració d'una sola fase, cada script també s'invoca per
separat:

```bash
python src/eligibility_scan.py --sample-size 50 --threads 4 --seed 42  # només Fase 0-1
python src/version_extractor.py --input data/run_<id>/eligibility_report.csv            # només Fase 1
python src/eligibility_scan.py --classify-versions data/run_<id>/versions.csv            # només Fase 2
```

## Ús amb Docker

Alternativa a l'entorn virtual local: no cal instal·lar Python ni les
dependències, només Docker. Cal el mateix fitxer `.env` amb `HF_TOKEN`
descrit més amunt. Si el teu usuari no és al grup `docker` del sistema,
anteposa `sudo` a totes les comandes següents (`sudo docker compose ...`).

```bash
docker compose build

# Pipeline complet en un sol comandament (Fase 0-1 + 1b + 2, mateix CSV
# encadenat entre fases -- vegeu Quickstart més amunt):
docker compose run --rm --remove-orphans run-pipeline --sample-size 50 --threads 4 --seed 42 --max-scanned 5000
ls data/run_<id>/                           # eligibility_report.csv, funnel_summary.json, versions.csv,
# change_classification.csv (nomes
```

`--remove-orphans` neteja contenidors aturats d'execucions anteriors amb
`docker compose run` (cadascuna en crea un de nou, amb un nom únic tipus
`..._run_<hash>`, que no s'esborra sol) -- evita l'avís "Found orphan
containers" a cada crida, no és obligatori per al funcionament.

**Important -- torna a fer `docker compose build` sempre que canviï el
codi a `src/`** (per exemple, en afegir `version_extractor.py`):
`docker compose run` NO reconstrueix la imatge automàticament, així que
reutilitza la que ja tenia en caché. Si veus un error tipus `python: can't
open file '/app/src/<script>.py': No such file or directory`, és
exactament això -- la imatge és anterior a aquell fitxer; `docker compose
build` (o `docker compose run --build ...`) ho arregla.

`data/` es munta com a volum (`./data:/app/data`), així que els CSV/JSON de
sortida apareixen directament al repositori de l'host, igual que executant
els scripts en local. Els scripts individuals **necessiten que la Fase 0-1
s'hagi executat abans**: llegeixen el CSV que aquesta genera, no en creen
cap de nou. Sense `docker compose`, l'equivalent amb `docker run` (l'imatge
usa `run_pipeline.py` com a entrypoint per defecte; sobreescriu-lo per a un
script individual):

## Esquema, interfície i figures (Fase 3)

El magatzem és un sol fitxer, `data/warehouse/hf_changes.duckdb`, amb totes
les execucions. `run_pipeline.py` hi afegeix cada execució nova al final
(`--skip-warehouse` ho omet); les anteriors no es tornen a llegir.

```bash
python src/build_warehouse.py --run-dir data/<run_id>    # afegeix una execució ja feta (dbt build: models i tests)
python src/build_warehouse.py --rebuild                  # el torna a fer amb totes les de data/
streamlit run ui/app.py                                  # interfície a http://localhost:8501
python src/export_star.py                                # la capa gold a web/data/, el que es publica
python src/figures/make_all.py                           # figures a docs/figures/
```

Amb Docker: `docker compose run --rm warehouse --run-dir data/<run_id>` i
`docker compose up ui` (per defecte, munta les dades publicades,
`web/data/hf_star_schema.duckdb`, de només lectura; un altre fitxer amb
`WAREHOUSE_FILE=...`).

**Pàgina publicada.** Vercel (`vercel.json`) executa `node web/build.mjs` i
serveix `dist/`: la interfície s'executa al navegador amb stlite, sobre
`web/data/hf_star_schema.duckdb`. Per publicar dades noves, n'hi ha prou amb
`export_star.py` i fer commit de `web/data/` (`docs/architecture.md`, secció 10.4).

La navegació, la capçalera i les targetes de la interfície són components HTML
amb Tailwind (`ui/components/`, decisió T-33). El CSS ja és compilat a
`ui/static/tailwind.css`; només cal tornar-lo a compilar si es canvien les
classes dels components (cal Node 20+): `cd ui/styles && npm ci && npm run build`.

Detall: `docs/architecture.md`, secció 10 (capes i esquema en estrella), i
`docs/figures/README.md`.

## Variables utils

- `--sample-size`: mida de la mostra
- `--threads`: processament en paral·lel
- `--max-scanned`: limit opcional nomes per proves rapides
- `--seed`: mostra reproduible
- `--max-dataset-mb`: mida màxima del dataset (tots els seus fitxers, de les dues versions), en MB (500 per defecte); els més grans no es comparen i queden com a `too_large`
- `--min-distribution-distance`: distància mínima entre les distribucions d'una columna per reportar-ne el canvi (C530), entre 0 i 1 (0,1 per defecte)
- `config/formats.toml` (fitxer, no variable): quins formats compten com a tabulars; si una versió en té més d'un, tots formen el dataset. Els fitxers d'una versió han de tenir les mateixes columnes (si no, queden com a `mixed_columns`), i un fitxer que repeteix files d'un altre més gran no es llegeix
- `--formats`: els formats d'una execució, separats per comes (p.e. `--formats json,csv`); substitueixen la llista de `config/formats.toml`, que llavors no es llegeix, i només compten els que s'hi donen
- `--skip-version-extraction` / `--skip-classification` (`run_pipeline.py`): ometen una fase concreta
- `--input-csv` (`run_pipeline.py`): salta el mostreig, reutilitza un CSV d'un run previ