"""Kubeflow PR triage: competing PRs, likely duplicates, stale PRs.

Reads public GitHub data and writes a static site/index.html.
Usage: python3 triage.py            # fetch live (set GITHUB_TOKEN to avoid rate limits)
       python3 triage.py --offline  # rebuild from data/raw.json
"""
import datetime as dt
import difflib
import html
import json
import os
import re
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

REPOS = ["kubeflow/sdk", "kubeflow/trainer", "kubeflow/mcp-server"]
STALE_DAYS = 30
DUP_RATIO = 0.75
ROOT = Path(__file__).parent
RAW = ROOT / "data" / "raw.json"
OUT = ROOT / "site" / "index.html"

_PREFIX = re.compile(r"^\s*(\[[^\]]*\]\s*)*([a-z]+(\([^)]*\))?!?:\s*)?", re.I)  # "[SDK] fix(trainer): "
_REF = re.compile(
    r"(?:github\.com/(?P<u_repo>[\w.-]+/[\w.-]+)/issues/(?P<u_num>\d+))"
    r"|(?:(?P<s_repo>[\w.-]+/[\w.-]+)#(?P<s_num>\d+))"
    r"|(?:(?<![\w/])#(?P<num>\d+))"
)


def get(url):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "kubeflow-pr-triage"})
    if os.environ.get("GITHUB_TOKEN"):
        req.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def get_all(url, max_pages=10):
    out = []
    for page in range(1, max_pages + 1):
        batch = get(f"{url}&per_page=100&page={page}")
        out += batch
        if len(batch) < 100:
            break
    return out


def fetch():
    data = {"fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "repos": {}}
    for repo in REPOS:
        base = f"https://api.github.com/repos/{repo}"
        pulls = get_all(f"{base}/pulls?state=open")
        issues = [i for i in get_all(f"{base}/issues?state=open") if "pull_request" not in i]
        data["repos"][repo] = {
            "pulls": [{k: p[k] for k in ("number", "title", "body", "html_url", "created_at", "updated_at", "draft")}
                      | {"author": p["user"]["login"]} for p in pulls],
            "issues": [{"number": i["number"], "title": i["title"], "html_url": i["html_url"],
                        "assignees": [a["login"] for a in i["assignees"]]} for i in issues],
        }
    RAW.parent.mkdir(exist_ok=True)
    RAW.write_text(json.dumps(data, indent=1))
    return data


def linked_issues(text, repo, open_issues):
    """Issue keys ("owner/repo#N") a PR body/title references, limited to known open issues."""
    found = set()
    for m in _REF.finditer(text or ""):
        r = m["u_repo"] or m["s_repo"] or repo
        n = m["u_num"] or m["s_num"] or m["num"]
        key = f"{r}#{n}"
        if key in open_issues:
            found.add(key)
    return found


def norm_title(t):
    return _PREFIX.sub("", t).lower().strip()


def analyze(data, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    open_issues = {f"{repo}#{i['number']}": i | {"repo": repo}
                   for repo, d in data["repos"].items() for i in d["issues"]}
    prs = [p | {"repo": repo} for repo, d in data["repos"].items() for p in d["pulls"]
           if not p["author"].endswith("[bot]")]

    by_issue = defaultdict(list)
    for p in prs:
        p["links"] = linked_issues(f"{p['title']}\n{p['body']}", p["repo"], open_issues)
        for key in p["links"]:
            by_issue[key].append(p)
    competing = sorted(
        ([open_issues[k], sorted(ps, key=lambda p: p["created_at"])] for k, ps in by_issue.items() if len(ps) > 1),
        key=lambda x: -len(x[1]))

    # ponytail: O(n^2) title similarity per repo; fine for a few hundred PRs, switch to changed-files overlap if noisy
    dups = []
    for repo in data["repos"]:
        rp = [p for p in prs if p["repo"] == repo]
        for i, a in enumerate(rp):
            for b in rp[i + 1:]:
                if a["links"] & b["links"]:
                    continue  # already shown as competing
                ratio = difflib.SequenceMatcher(None, norm_title(a["title"]), norm_title(b["title"])).ratio()
                if ratio >= DUP_RATIO:
                    dups.append((round(ratio, 2), *sorted((a, b), key=lambda p: p["created_at"])))
    dups.sort(key=lambda x: -x[0])

    def age(ts):
        return (now - dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))).days

    stale = sorted((p for p in prs if age(p["updated_at"]) >= STALE_DAYS), key=lambda p: p["updated_at"])
    unlinked = sorted((p for p in prs if not p["links"]), key=lambda p: p["created_at"])
    summary = {repo: {"open_prs": sum(p["repo"] == repo for p in prs),
                      "competing_issues": sum(i["repo"] == repo for i, _ in competing),
                      "stale": sum(p["repo"] == repo for p in stale),
                      "unlinked": sum(p["repo"] == repo for p in unlinked)} for repo in data["repos"]}
    return {"summary": summary, "competing": competing, "dups": dups, "stale": stale,
            "unlinked": unlinked, "age": age}


def render(data, r):
    e = html.escape

    def pr(p):
        return (f'<a href="{e(p["html_url"])}">{e(p["repo"].split("/")[1])}#{p["number"]}</a> '
                f'{e(p["title"])} <span class="m">by {e(p["author"])} · {p["created_at"][:10]}'
                f'{" · draft" if p["draft"] else ""}</span>')

    rows = "".join(f"<tr><td>{e(repo)}</td><td>{s['open_prs']}</td><td>{s['competing_issues']}</td>"
                   f"<td>{s['unlinked']}</td><td>{s['stale']}</td></tr>" for repo, s in r["summary"].items())
    comp = "".join(
        f'<li><a href="{e(i["html_url"])}">{e(i["repo"].split("/")[1])}#{i["number"]}</a> {e(i["title"])}'
        f'<span class="m"> · {len(ps)} PRs{" · assigned: " + e(", ".join(i["assignees"])) if i["assignees"] else ""}</span>'
        f'<ol>{"".join(f"<li>{pr(p)}</li>" for p in ps)}</ol></li>' for i, ps in r["competing"])
    dups = "".join(f"<li><span class=\"m\">{ratio:.0%} similar</span><ol><li>{pr(a)}</li><li>{pr(b)}</li></ol></li>"
                   for ratio, a, b in r["dups"])
    stale = "".join(f"<li>{pr(p)} <span class=\"m\">· idle {r['age'](p['updated_at'])}d</span></li>"
                    for p in r["stale"])
    unl = "".join(f"<li>{pr(p)}</li>" for p in r["unlinked"])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Kubeflow PR Triage</title>
<style>
:root{{--bg:#fff;--fg:#1f2328;--mut:#656d76;--line:#d0d7de;--a:#0969da}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0d1117;--fg:#e6edf3;--mut:#8d96a0;--line:#30363d;--a:#4493f8}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;max-width:980px;margin:0 auto;padding:16px}}
a{{color:var(--a)}} .m{{color:var(--mut);font-size:13px}} li{{margin:4px 0}} ol{{margin:2px 0 10px}}
table{{border-collapse:collapse;width:100%}} td,th{{border-bottom:1px solid var(--line);padding:6px;text-align:left}}
summary{{cursor:pointer;font-weight:600}} h2{{margin-top:28px}}
</style></head><body>
<h1>Kubeflow PR Triage</h1>
<p class="m">Open PRs (bots excluded) across {", ".join(e(x) for x in data["repos"])}. Updated {e(data["fetched_at"])}.
Unofficial, read-only, built from public GitHub data to help reviewers spot duplicate effort.</p>
<table><tr><th>Repo</th><th>Open PRs</th><th>Issues with 2+ PRs</th><th>PRs with no linked issue</th><th>Idle ≥{STALE_DAYS}d</th></tr>{rows}</table>
<h2>Issues referenced by 2+ open PRs ({len(r["competing"])})</h2>
<p class="m">Several open PRs reference the same open issue, listed oldest first. Umbrella or tracking issues are expected here; for single bugs it may mean duplicate effort.</p><ul>{comp or "<li>None</li>"}</ul>
<h2>Possible duplicate PRs ({len(r["dups"])})</h2>
<p class="m">Different linked issues (or none) but near-identical titles. Heuristic; check before acting.</p><ul>{dups or "<li>None</li>"}</ul>
<details><summary>PRs idle ≥{STALE_DAYS} days ({len(r["stale"])})</summary><ul>{stale or "<li>None</li>"}</ul></details>
<details><summary>PRs with no linked open issue ({len(r["unlinked"])})</summary><ul>{unl or "<li>None</li>"}</ul></details>
<p class="m">Source: <a href="https://github.com/rahulXbarnwal/kubeflow-pr-triage">rahulXbarnwal/kubeflow-pr-triage</a></p>
</body></html>"""


def main():
    data = json.loads(RAW.read_text()) if "--offline" in sys.argv else fetch()
    r = analyze(data)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(render(data, r))
    print(json.dumps(r["summary"], indent=1), f"\ncompeting={len(r['competing'])} dups={len(r['dups'])} -> {OUT}")


if __name__ == "__main__":
    main()
