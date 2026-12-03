import datetime as dt

from triage import analyze, linked_issues, norm_title, render

OPEN = {"kubeflow/sdk#10", "kubeflow/sdk#11", "kubeflow/trainer#5"}


def pr(n, title, body="", created="2026-11-01T00:00:00Z", updated="2026-11-30T00:00:00Z", author="a"):
    return {"number": n, "title": title, "body": body, "html_url": f"u{n}", "created_at": created,
            "updated_at": updated, "draft": False, "author": author}


def test_linked_issues():
    assert linked_issues("Fixes #10", "kubeflow/sdk", OPEN) == {"kubeflow/sdk#10"}
    assert linked_issues("see kubeflow/trainer#5 and https://github.com/kubeflow/sdk/issues/11",
                         "kubeflow/sdk", OPEN) == {"kubeflow/trainer#5", "kubeflow/sdk#11"}
    assert linked_issues("bumps #999 and abc#10", "kubeflow/sdk", OPEN) == set()  # unknown / not a ref
    assert linked_issues(None, "kubeflow/sdk", OPEN) == set()


def test_norm_title():
    assert norm_title("fix(trainer): Return logs") == "return logs"
    assert norm_title("[SDK] Snapshot") == "snapshot"


def test_analyze():
    data = {"fetched_at": "x", "repos": {
        "kubeflow/sdk": {
            "issues": [{"number": 10, "title": "bug", "html_url": "i10", "assignees": []}],
            "pulls": [
                pr(1, "fix: thing", "Fixes #10", created="2026-11-02T00:00:00Z"),
                pr(2, "fix(sdk): thing again", "closes #10", created="2026-11-01T00:00:00Z"),
                pr(3, "chore: add unit tests for OptimizerClient"),
                pr(4, "test(optimizer): add unit tests for OptimizerClient"),
                pr(5, "old one", updated="2026-10-01T00:00:00Z"),
                pr(6, "bump deps", "#10", author="dependabot[bot]"),
            ]}}}
    r = analyze(data, now=dt.datetime(2026, 12, 3, tzinfo=dt.timezone.utc))
    (issue, prs), = r["competing"]
    assert issue["number"] == 10 and [p["number"] for p in prs] == [2, 1]  # oldest first, bot excluded
    assert [(a["number"], b["number"]) for _, a, b in r["dups"]] == [(3, 4)]
    assert [p["number"] for p in r["stale"]] == [5]
    assert r["summary"]["kubeflow/sdk"] == {"open_prs": 5, "competing_issues": 1, "stale": 1, "unlinked": 3}
    page = render(data, r)
    assert "Issues referenced by 2+ open PRs (1)" in page and "<script" not in page


def test_render_escapes():
    data = {"fetched_at": "x", "repos": {"kubeflow/sdk": {"issues": [], "pulls": [pr(1, "<img onerror=x>")]}}}
    page = render(data, analyze(data, now=dt.datetime(2026, 12, 3, tzinfo=dt.timezone.utc)))
    assert "<img onerror" not in page and "&lt;img" in page


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
