# Documentació: ordre de lectura

| # | Document | Per què llegir-lo |
|---|---|---|
| 1 | [`../README.md`](../README.md) | L'estat actual, com veure els resultats, com afegir-hi els codis de MLEvol i com executar el pipeline |
| 2 | [`architecture.md`](architecture.md) | Què fa el projecte, com és cada fase (0–3), el magatzem, la interfície i on és cada cosa |
| 3 | [`taxonomy.md`](taxonomy.md) | Els 22 codis de canvi: els 15 que detecta el motor i els 7 de MLEvol |
| 4 | [`validacio_census_income.md`](validacio_census_income.md) | El motor de detecció de canvis: per què n'hi ha una segona versió, com està muntat i com es valida amb la Taula 1 del paper (Census Income) |

Segons qui llegeix:

- **Per veure els resultats:** `../README.md`, secció «Veure els resultats», i
  `architecture.md`, secció 10 (les taules de l'esquema en estrella).
- **Per afegir-hi els codis de MLEvol:** `../README.md`, secció «Per a MLEvol»,
  i la decisió T-48 de `decisions_tfg.txt`.
- **Per entendre o canviar el codi:** `architecture.md` sencer i `GIT_FLOW.md`.

Altres:

- [`decisions_tfg.txt`](decisions_tfg.txt): totes les decisions del projecte,
  amb el seu perquè. El codi s'hi refereix pels identificadors (T-xx
  tècniques, M-xx metodològiques, A-xx d'abast).
- [`GIT_FLOW.md`](GIT_FLOW.md): branques, pull requests, CI i publicació.
- [`informe_segona_revisio.md`](informe_segona_revisio.md): què s'ha canviat a la
  segona revisió de la interfície, amb les xifres i les captures (`captures/`).
- [`dubtes_correccions.md`](dubtes_correccions.md): els dubtes d'aquesta revisió i
  la decisió aplicada a cada un.
- [`rendiment.md`](rendiment.md): els temps de la interfície, abans i després.
- [`figures/README.md`](figures/README.md): les figures de la memòria i com es
  regeneren.
