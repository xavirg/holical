# holical

Public holiday calendars as subscribable iCalendar feeds, rebuilt automatically by
GitHub Actions and served from GitHub Pages. Subscribe once; every year updates itself.

| Feed | Contents | Language |
|---|---|---|
| [Barcelona](https://xavirg.github.io/holical/es/ct/barcelona.ics) | Spain + Catalonia + Barcelona local holidays | Catalan |
| [Berlin](https://xavirg.github.io/holical/de/be/berlin.ics) | Germany + Berlin | German |
| [Tiana](https://xavirg.github.io/holical/es/ct/tiana.ics) | Spain + Catalonia + Tiana local holidays | Catalan |

All feeds are also listed on the [index page](https://xavirg.github.io/holical/).

## Subscribe

- **Google Calendar** (in a web browser on a computer; the mobile apps can't add calendars by URL): next to
  **Other calendars**, click **+** → **From URL**, paste the feed URL, then **Add calendar**. It then also appears in
  the phone app. Google refreshes subscribed calendars on its own, undocumented schedule, so changes can take a day or
  more to show up.
- **iPhone** (iOS 26 or later): in the Calendar app, tap **Calendars** → **Add Calendar** → **Add Subscription
  Calendar**, paste the feed URL, tap **Find**, set **Account** to **iCloud**, then tap Done.
- **Mac:** in Calendar, choose **File** → **New Calendar Subscription**, paste the feed URL, click **Subscribe**,
  set **Location** to **iCloud**, then click **OK**.

Choosing iCloud syncs the subscription to all devices signed in with the same Apple Account.

Subscribe; don't import. Imported events never update.

## Documentation

- [Configuration](docs/configuration.md): adding calendars and manual overrides.
- [Operations](docs/operations.md): GitHub setup, how publishing stays correct, the yearly routine.
- [Data sources](docs/sources.md): where each holiday comes from.
- [Development](docs/development.md): running checks and tests locally.
