# Operations

## One-time GitHub setup

1. Create the repository (public, so the feeds are reachable) and push `main`.
2. **Settings → Pages → Source:** GitHub Actions.
3. **Settings → Actions → General → Workflow permissions:** enable *Allow GitHub Actions to create and approve pull
   requests*.
4. **Settings → Branches → Add classic branch protection rule** for `main`: require a pull request before merging
   and require the `test` status check (job of the `CI` workflow). Changes then land on `main` via PRs.
5. Optional: if you use a custom domain, set the repository variable `FEEDS_BASE_URL`.
6. Run **Actions → Refresh feeds → Run workflow** once. It creates the `feeds` branch and deploys the site.

## Schedule

The **Refresh feeds** workflow runs weekly (Monday 06:00 UTC), daily from October to January (06:30 UTC), on every
push to `main` that changes the config, overrides, code or dependencies, and on demand. A manual run on another
branch is a dry run: it builds and diffs that branch, but doesn't publish, deploy or open issues.

## How it stays correct

- **Sources:** national and regional holidays come from the [`holidays`](https://github.com/vacanza/holidays)
  library. Local holidays come from official open data. See [sources.md](sources.md).
- **Cross-check:** where an official regional calendar exists (Catalonia), the library's dates must match it
  exactly, or the build fails. Years not yet officially published are marked provisional (`TENTATIVE`), unless
  an override records `confirmed_by` (see [configuration.md](configuration.md)).
- **Validation:** config and overrides are schema-checked, plus sanity rules: holiday counts, the legal maximum of
  local holidays, no duplicates, every date in its year.
- **Atomic builds:** a build either fully succeeds or writes nothing.
- **Review gate:** published feeds live on the `feeds` branch. New events are published automatically.
  **Removals or modifications open a `feeds-review` PR against `feeds` and go live only after you merge it.** If a
  later build no longer has destructive changes, the PR is closed automatically as superseded. Rebuilding the same
  pending change reuses its timestamps, so the PR only changes when the data does.
- **Stable feeds:** UIDs never change. Unchanged events keep their `DTSTAMP`/`SEQUENCE`, so rebuilds are
  byte-identical. Changed events bump `SEQUENCE`, so calendar apps update them in place.
- **Alerts:** a failed run opens a `refresh-failure` issue, which closes itself on recovery. From 15 January,
  missing local or official data for the current year opens a `holical-alert` issue.
- **Self-healing deploys:** every run checks that the live site matches the `feeds` branch and redeploys if not.
  Each deploy ends with a smoke test of the live URLs.
- **Run summary:** each run's summary page shows the holiday counts per calendar and year, warnings, and the diff
  against the published feeds.
- **Least privilege:** actions are pinned by commit SHA, jobs get only the permissions they need, the push token is
  never on disk while dependencies run, and project code never runs in a step that holds a write token.

## Yearly routine

Nothing, usually. Between October and January the refresh runs daily and picks up next year's official data as
soon as it is published. If a feeds PR shows up, review the diff and merge it, or close it and fix the cause.
After merging, run **Refresh feeds** manually, or wait for the next run, to deploy.

Official orders often appear before the open data. For Catalonia, both are in the DOGC: the national and regional
calendar in spring (*… calendari oficial de festes laborals a Catalunya per a l'any …*) and the local holidays in
December (*… calendari de festes locals a Catalunya per a l'any …*). If a year is still provisional or missing its
local days when you need it, add the local days as `add` entries in `overrides/<year>.yaml` and, if needed,
`confirmed_by` pointing at the order (see [configuration.md](configuration.md)). Do the same for calendars whose
local holidays have no open data source, once the town publishes them.
