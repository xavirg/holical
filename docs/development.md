# Development

```sh
uv sync
uv run pytest --cov          # tests (coverage ≥ 90% enforced)
uv run ruff check . && uv run ruff format --check . && uv run mypy src tests
uv run holical --help        # subcommands; `uv run holical <subcommand> --help` for flags
uv run holical check         # validate config + overrides offline
uv run holical build --out dist --report report.json
uv run holical diff <published-dir> dist
```

If a `holidays` upgrade changes Berlin's names or dates, `tests/golden/berlin.ics` fails. Review the change, then run
`uv run python tests/golden/regenerate.py`.
