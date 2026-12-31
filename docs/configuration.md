# Configuration

`calendars.yaml` defines the feeds:

```yaml
start_year: 2026            # history kept from this year; feeds run through next year
calendars:
  - id: tiana               # -> es/ct/tiana.ics
    name: Festius Tiana     # calendar name shown in apps
    place: Tiana            # used in local holiday titles
    country: ES             # ISO 3166-1 alpha-2
    subdiv: CT              # ISO 3166-2 region; omit for country-wide holidays only
    language: ca            # a language `holidays` supports for the country (see below)
    timezone: Europe/Madrid
    source: {name: catalonia, municipality: "08282"}   # INE code; omit for no local holidays
```

To add a city, add an entry and open a PR against `main`. Without `subdiv` the feed is `<country>/<id>.ics`, e.g.
`country: FR` with `language: fr`, or `country: SI` with `language: sl`. Regions with municipal
holidays need a source, see [sources.md](sources.md). A calendar with a `source` also needs a language with a
"(provisional)" label in `PROVISIONAL_LABEL` (`src/holical/model.py`): `ca`, `de`, `en_US`, `es`, `fr` or `sl`.

`overrides/<year>.yaml` holds manual corrections, reviewed like code:

```yaml
es/ct/barcelona:           # feed path without .ics
  rename: {2026-09-24: La Mercè}
de/be/berlin:
  add: [{date: 2026-06-13, name: Stadtfest, kind: local}]
  remove: [2026-03-08]
```

Overrides that stop matching the data fail the build, so they never go stale silently. For example, renaming a day
that no longer exists, adding a public day the sources already have, or adding local days that differ from the
official list once it is published. A hand-added local day that the official source later confirms keeps its name;
the build only warns you to turn the `add` into a `rename`.

Until the official source publishes a year, its national and regional dates are marked provisional. If you have
checked them against another official page, such as a town hall's holiday calendar, record that page and the year is
published as confirmed. It only applies to calendars with a `source`; on any other calendar `holical check` and the
build reject it:

```yaml
es/ct/barcelona:
  confirmed_by: https://ajuntament.barcelona.cat/calendarifestius/ca/
```

Once the official source publishes the year, its dates are still cross-checked and the build warns you to remove
`confirmed_by`.
