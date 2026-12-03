# Kubeflow PR Triage

Unofficial, read-only dashboard that helps Kubeflow reviewers spot duplicate effort across
`kubeflow/sdk`, `kubeflow/trainer` and `kubeflow/mcp-server`:

- open issues referenced by 2+ open PRs
- possible duplicate PRs (near-identical titles; heuristic)
- PRs idle 30+ days, and PRs with no linked open issue

Built only from public GitHub data and refreshed daily by GitHub Actions onto GitHub Pages.

```sh
python3 test_triage.py   # self-check
python3 triage.py        # fetch + build site/index.html (set GITHUB_TOKEN to avoid rate limits)
python3 triage.py --offline  # rebuild from data/raw.json
```

Python standard library only. Feedback and repo suggestions welcome via issues.
