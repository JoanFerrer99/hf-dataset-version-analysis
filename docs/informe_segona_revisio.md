# Informe de la segona revisió de la interfície

23 de desembre de 2026, branca `fix/dashboard-improvements`. Totes les tasques estan fetes, menys la mesura a la
*preview* de Vercel, que necessita pujar la branca.

## 1. Tasques

| Tasca | Estat | Què s'ha fet |
|---|---|---|
| PF-0, PF-1, PF-2 | Feta | Els gràfics temporals dibuixen un punt per trimestre, i no un per dataset (T-67). |
| PF-3 | Feta | Les opcions d'un filtre es calculen quan s'obre (T-68). |
| PF-4 | Feta | Taules planes `mart_star_versions` i `mart_star_datasets` (T-70). |
| PF-5 | Feta | La web baixa `app.duckdb`: 4,6 MB amb gzip en lloc de 7,5, i el navegador el guarda (T-74). |
| PF-6 | **Parcial** | Mesurat amb la web construïda i servida en local. Falta la *preview*. |
| PF-7 | No feta | El botó *Apply* només calia si la *preview* no arriba a l'objectiu. |
| PF-8 | Feta | Un espai reservat a cada gràfic mentre es calcula. |
| TX-1 a TX-3 | Feta | Noms de la taxonomia v0.2 (T-69), magatzem i figures refets. |
| NO-1 a NO-6 | Feta | Un sol nom per a cada idea (T-72). |
| HO-1, HO-2 | Feta | Els 22 codis a la pàgina d'inici i la mida de cada fitxer per baixar. |
| DA-1 a DA-6 | Feta | Mediana a les targetes, files i columnes de l'última versió, *roll-up* sense zeros, filtre de diferències i llicències (T-70, T-73). |
| VE-1, VE-2 | Feta | Els títols diuen si és un total o una mitjana, i l'ajuda posa un exemple dels tres nivells. |
| OR-1, OR-2 | Feta | Sense *Origin* a la interfície. Les xifres són a l'apartat 3. |
| Roll-up aturat | Feta | Després de triar *Owner*, la taula no es refrescava: la consulta trigava 29,5 s al navegador, i ara 0,09 s (T-75). |
| `_band` | Feta | Els intervals es diuen `_bin`, com demana el director (T-76). |
| Repàs dels comentaris | Feta | Mida del zip un cop extret, ajudes de Versions, eixos per trimestre, i l'explicació de les versions només a Versions (T-78). |
| Datasets repetits | Feta | La càrrega avisa si un dataset no coincideix entre execucions. Ara coincideixen tots els que es poden comparar: 701 de 750 (T-77). |

**Un error trobat pel camí (T-71).** Els intervals k-means canviaven cada cop que es refeia el magatzem, perquè depenien
de l'ordre de les files. Ja no. Els límits s'han mogut una última vegada:

| Interval | Abans | Ara |
|---|---|---|
| *Downloads* | 0–21, 22–204, ≥ 205 | 0–21, 22–206, ≥ 207 |
| *First version: size* (límits) | 343.573 i 57.136.698 bytes | 328.542 i 55.354.539 bytes |
| *First version: columns* | 0–5, 6–34, ≥ 35 | 0–5, 6–38, ≥ 39 |

Els de files, versions i commits tabulars són iguals.

## 2. Rendiment

Un filtre a *Datasets* amb sis gràfics oberts, a la web servida en local:

| | Abans | Després |
|---|---:|---:|
| CPU normal | 16,0 s | 1,6 s |
| CPU 4 vegades més lenta | 41,9 s | 2,2 s |
| Tasca més llarga del navegador (CPU ×4) | 26,0 s | 0,7 s |
| Primera càrrega | 30 s | 23 s |

Amb els gràfics de defecte, el filtre triga 0,8 s. El detall és a [`rendiment.md`](rendiment.md).

## 3. Xifres

Les de control no han canviat:

| Xifra | Valor |
|---|---|
| Mostra / classificats / elegibles | 45.245 / 42.454 / 3.258 (7,67 %) |
| Elegibles: etiquetes / sessions | 117 / 3.141 |
| Versions | 9.294 |
| Parelles / comparades / amb diferències | 6.047 / 2.995 / 2.734 |
| Codis de la taxonomia | 22 |

Noves, de l'última versió:

| | Primera versió | Última versió |
|---|---|---|
| Datasets amb files i columnes conegudes | 1.784 | 1.731 |
| Mediana de files (els 1.701 amb totes dues) | 1.324 | 1.750 |
| Mediana de columnes (els mateixos) | 6 | 7 |
| Mida: mitjana / mediana | 5,0 GB / 4,3 MB | 14,7 GB / 9,1 MB |

Codis per dimensió, segons qui va fer l'execució o la carpeta d'on surten:

| Dimensió | Execucions del Joan | MLEvol |
|---|---:|---:|
| Schema | 1.408 | 1.110 |
| Instances | 2.162 | 1.697 |
| Related Information | 0 | 885 |
| Storage | 0 | 424 |

Els codis de Schema i Instances de la columna MLEvol també surten del motor d'aquest projecte, executat pel
col·laborador sobre altres datasets. El motor cobreix, per tant, **dues dimensions senceres**: Schema i Instances.

**Per a la memòria.** El 91,3 % de comparacions amb diferències (2.734 de 2.995) compta també els codis de metadades.
Només amb els del motor són 2.672, un **89,2 %**: aquest és el que es pot comparar amb el 89,3 % de les 13 execucions.

## 4. Canvis de l'esquema

- `fact_dataset` té dues columnes noves, `final_n_rows` i `final_n_columns`. La **figura 9.5** s'ha tornat a dibuixar
  (`Figura_9_5_estrella_datasets.png`, a l'arrel, només en local). La **9.4** també, pel nom dels intervals (`_bin`).
- Els sis intervals k-means acaben en `_bin` en lloc de `_band` (T-76).
- Dues taules de lectura noves, `mart_star_versions` i `mart_star_datasets`, que no són part de les estrelles.
- També han canviat, pels noms de la taxonomia, `fig_code_frequency.png` i `fig_criterion_comparison.png`.

## 5. Dubtes per al tutor

Són a [`dubtes_correccions.md`](dubtes_correccions.md), amb la decisió aplicada a cada un.

## 6. Captures

Per a la secció 10.5 de la memòria: [inici](captures/home.png), [Datasets](captures/datasets.png),
[Versions](captures/versions.png) i [Explorer](captures/explorer.png).

## 7. Per publicar

```bash
# 1. Pujar la branca: Vercel en fa una pàgina de prova
git push -u origin fix/dashboard-improvements
# 2. Mirar la preview i, si està bé, pull request cap a develop
gh pr create --base develop --title "Second review of the dashboard" --fill
# 3. Quan la CI sigui verda i el PR estigui fusionat, publicar: develop cap a main
gh pr create --base main --head develop --title "Publish the second review of the dashboard" --fill
```
