# Branques, pull requests, CI i publicació

## Branques

```
main        ← estable; és el que es publica a Vercel
  ↑ PR
develop     ← integració
  ↑ PR
feature/*   ← funcionalitats noves (feature/public-dashboard)
fix/*       ← correccions (fix/tabular-eligibility)
```

- **`main` i `develop` estan protegides:** només s'hi entra per pull request
  i amb la CI en verd. No cal cap aprovació, perquè és un projecte d'una sola
  persona i GitHub no deixa aprovar la pull request pròpia.
- Les branques de treball surten de `develop` i hi tornen per pull request.
  Quan `develop` és estable, una pull request `develop` → `main` la publica.
- Les carpetes `data/run_<id>/` no es modifiquen mai: una execució nova és
  una carpeta nova.

Flux d'una branca:

```bash
git checkout develop && git pull
git checkout -b feature/nom-curt
# ... canvis, amb ruff, pytest i dbt build en verd ...
git commit -m "feat(warehouse): load each run into one shared warehouse"
git push -u origin feature/nom-curt
# pull request a GitHub cap a develop
```

## Missatges de commit

En anglès, curts i amb prefix (àmbit opcional): `feat`, `fix`, `docs`,
`refactor`, `test`, `chore`. Per exemple:

```
feat(ui): rebuild the interface in English with four pages
fix(errors): write the failures file from one thread at a time
chore(data): add run_16 and publish the data of every run
```

## CI (`.github/workflows/ci.yml`)

A cada push a `main`, `develop`, `feature/**`, `fix/**`, `release/**` i
`hotfix/**`, i a cada pull request cap a `main` o `develop`. Dos jobs:

- **Lint & tests:** `ruff check src tests ui`, `pytest` i `dbt build` del
  magatzem amb la fixture sintètica (`tests/fixtures/run_sample/`). Cap pas
  necessita xarxa ni un token real: els tests simulen l'API de Hugging Face.
- **Docker build:** construeix la imatge, sense publicar-la, per detectar de
  seguida si un canvi trenca el `Dockerfile`.

Abans de fer commit, el mateix en local:

```bash
ruff check src tests ui
pytest -q
dbt build --project-dir warehouse --profiles-dir warehouse
```

## Publicació

- **Pàgina web (Vercel).** Vercel executa `node web/build.mjs` i serveix
  `dist/` (`vercel.json`). Publica `main`, i cada branca amb push té la
  seva pàgina de prova (*preview*). Les dades són les de `web/data/`, que es
  regeneren amb `python src/export_star.py` i van a git
  (`docs/architecture.md`, secció 10.4).
- **Imatge Docker (GHCR).** `.github/workflows/docker-publish.yml` es dispara
  quan es puja un tag `vX.Y.Z` a `main`, i publica
  `ghcr.io/<owner>/hf-dataset-version-analysis` amb els tags `X.Y.Z`, `X.Y` i
  `latest`. Fa servir el `GITHUB_TOKEN` de l'Action; no cal cap altre
  secret. Encara no s'ha creat cap tag.
