# Dubtes de la segona revisió

Els dubtes de les revisions anteriors estan resolts i ja no hi són. Aquests són els de la segona revisió (22 de
desembre de 2026). Tots tenen una decisió aplicada: només cal contestar si se'n vol una altra.

| Id | Dubte | Què s'ha fet |
|---|---|---|
| D-1 | Els noms de nivell 1 no són iguals al document i a l'arbre de la taxonomia v0.2 (*Column Set* i *Columns Set*). | Els de l'arbre (T-69). |
| D-2 | El dia 21 es van demanar etiquetes amb "changes"; la revisió demana un sol terme. | *Differences* a tot arreu, menys al títol i quan es parla de les dades (T-72). |
| D-3 | Falten filtres per intervals de l'última versió. | No s'han afegit: serien tres intervals més al filtre *Profile*. L'ajuda diu que els intervals descriuen com comença cada dataset. |
| D-4 | El correu parla de 23 codis de fulla. | Se'n mostren 22, els que té l'arbre: 2 de Related Information, 9 de Schema, 6 d'Instances i 5 de Storage. |
| D-5 | *Origin*: canviar-ne els valors o treure'l. | Tret de la interfície. Es conserva al magatzem i als CSV (T-72). El director veu bé conservar-lo per a la presentació si es pot treure fàcilment, però no ho demana. |
| D-6 | 750 datasets surten a més d'una execució (438, a una del Joan i a una de MLEvol). | **Resolt pel director:** es queda la més recent. Els que es poden comparar coincideixen tots, i la càrrega avisa si algun no ho fa (T-77). |
| D-7 | C323 inclou com s'escriuen els absents, i el motor no ho distingeix. | Es deixa com a limitació de la memòria. |

## Què fa cada eina

Les diferències de **dues** dimensions, Schema i Instances, les troba el motor d'aquest projecte. Les de Related
Information i Storage, l'eina de MLEvol. La revisió en proposava tres per al motor, però Storage també és de MLEvol.
