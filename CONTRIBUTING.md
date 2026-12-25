# Contributing

[English](CONTRIBUTING.md) | [日本語](CONTRIBUTING.ja.md)

Please report bugs and feature requests via GitHub Issues. Including
reproduction steps, your Windows version, monitor setup, and the hotkey
you used helps a lot.

If you send a pull request, keep changes small and make sure the tests pass.

```text
python -m unittest discover -s tests
```

Comment headings in code use the one-line emoji format (for example
`# 📌 ○○`), and comment bodies are written in Japanese.

## Issues and pull requests

- Create one issue per small topic. Split large work into small topics,
  open an issue for each, and link the child issues from the parent issue,
  which keeps only the overall picture.
- As work progresses, add memo comments to the issue at each milestone:
  progress, decisions and their reasons, verification results, and
  remaining work. Before closing an issue, comment the outcome (commits,
  tests/CI, anything unverified) so the issue alone tells the story.
- Use the issue templates (bug report / feature request / task).
  Labels: type `bug` / `enhancement` / `task` / `documentation`,
  priority `priority: high` / `priority: low`,
  state `blocked` / `needs decision`.
- Keep pull requests small and scoped to one issue; link it with
  `Closes #<number>`. Write verification results in the pull request
  and merge only with CI green.
- Commit messages are in English
  [Conventional Commits](https://www.conventionalcommits.org/) format
  and commits are GPG-signed.
- Never write secrets or personal information in issues or pull
  requests; mask them first.

## Dependency updates

- Direct dependencies are pinned in the declaration file (`pyproject.toml`,
  `requirements.txt`, etc.) and transitive ones in
  `requirements.lock.txt`. Do not return to version ranges. Install with
  the lock as constraints (for example
  `pip install . -c requirements.lock.txt`).
- Updates arrive as Dependabot PRs (weekly; minor/patch grouped, major
  separate, GitHub Actions included). Merge only when CI (tests, the lock
  consistency check `scripts/check_dependencies.py`, and the `pip-audit`
  dependency audit) is green. Review major updates for impact first.
- To update manually, change the declaration pins and
  `requirements.lock.txt` in the same change, and pass
  `python scripts/check_dependencies.py --installed` and
  `pip-audit -r requirements.lock.txt --no-deps --disable-pip`.
  Updating only one side is stopped by the CI consistency check.
- Audit exclusions are allowed one at a time, only when no fixed version
  exists, with the reason and confirmation date recorded. Remove the
  exclusion and upgrade once a fix is released.
- To roll back, revert the update commit so the declaration and lockfile
  return together. Never revert only one of them.
