# Data sources

## Spain

Holidays come in three layers. Each year has at most 14 paid holidays, 2 of them local
(Estatuto de los Trabajadores, art. 37.2).

| Layer | Set by | Published in | Used here |
|---|---|---|---|
| National | Ministerio de Trabajo | BOE, yearly *Resolución … fiestas laborales* | `holidays` library |
| Regional | Comunidad autónoma | BOE + regional bulletin | `holidays` library |
| Local (2/municipality) | Ayuntamiento | Regional bulletin, one order listing every municipality | Per-region source |

### Catalonia (`source: catalonia`)

Generalitat de Catalunya open data at `analisi.transparenciacatalunya.cat` (Socrata):

- **`yf2b-mjr6`**, *Calendari laboral de Catalunya*. The official national and regional dates. When a year is
  present, the library's dates must match it exactly or the build fails. When it is absent, the library's dates
  are published as provisional (`STATUS:TENTATIVE`, title suffixed "(provisional)").
- **`b4eh-r8up`**, *Calendari de festes locals a Catalunya*. Local holidays by INE municipality code. Only rows with
  `festiu` = "Festiu local"/"Festa local", the main `pedania` (`000`), and a real municipality name are used. Some
  years (e.g. 2023, 2025) contain spurious "Festa local" rows attributed to nobody ("null") or to an autonomous
  community ("C. A. de Catalunya", "C. A. de Catalunya - Aran"); every "C. A. …" row is ignored. The build fails
  on more than 2 local dates, and on municipalities whose local holidays are listed only under sub-localities
  (some merged municipalities, e.g. Bigues i Riells del Fai), which can't be configured yet.

The dataset has no names for local holidays, so they are titled "Festa local de <place>" (with Catalan
contractions, e.g. "d'Esplugues", "del Masnou"). To give a day its proper name, add a `rename` in
`overrides/<year>.yaml`.

INE codes: [INE municipality list](https://www.ine.es/daco/daco42/codmun/codmunmapa.htm) (5 digits: province + municipality).

## Germany

Public holidays are set by federal and state law. There are no municipal holidays.
`holidays.country_holidays("DE", subdiv="BE")` covers Berlin, including Internationaler Frauentag (8 March, since
2019). Because the dates are statutory, future years are published as confirmed.

## Adding a region with municipal holidays

1. Implement the `Source` protocol (`src/holical/sources/base.py`): `fetch(year) -> OfficialYear` and `local_name()`.
2. Register it in `make_source` (`src/holical/sources/__init__.py`) and add its name to `SourceRef.name`.
3. Record real API responses under `tests/fixtures/` and add tests like `tests/test_catalonia.py`.
