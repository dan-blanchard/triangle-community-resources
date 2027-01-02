"""The workflow step that opens, updates and closes the two review issues, run with a pretend `gh`."""
import os
import subprocess

import pytest
import yaml

import build

WORKFLOW = yaml.safe_load((build.ROOT / ".github" / "workflows" / "daily.yml").read_text())
STEP = next(s for s in WORKFLOW["jobs"]["build"]["steps"] if "review issues" in s.get("name", ""))

# Logs the issue commands that change something, one file each. An open issue is a file named after its
# label, holding the issue's body.
GH = """#!/bin/bash
case "$1 $2" in
  "issue list") [ -f "$ISSUES/$4" ] && echo "$4" ;;
  "issue view") cat "$ISSUES/$3" ;;
  "issue "*) printf '%s' "$*" > "$LOG/$(ls "$LOG" | wc -l | tr -d ' ')" ;;
esac
exit 0
"""


@pytest.fixture
def run(tmp_path):
    (tmp_path / "gh").write_text(GH)
    (tmp_path / "gh").chmod(0o755)
    for d in ("issues", "log"):
        (tmp_path / d).mkdir()

    def review(name, line):
        path = tmp_path / name
        build.write_review(path, "Intro.", {"Section": [line]} if line else {})
        return path.read_text()

    def step(ordinary="", urgent="", already_open=None):
        """Run the step for these lists, with issues already open for the lists in `already_open`."""
        for label, line in (already_open or {}).items():
            (tmp_path / "issues" / label).write_text(review("open.md", line))
        review("build_review.md", ordinary)
        review("build_review_urgent.md", urgent)
        env = os.environ | {"PATH": f"{tmp_path}:{os.environ['PATH']}", "LOG": str(tmp_path / "log"), "ISSUES": str(tmp_path / "issues"), "OWNER": "someone"}
        subprocess.run(["bash", "-e", "-c", STEP["run"]], cwd=tmp_path, env=env, check=True)
        return [p.read_text() for p in sorted((tmp_path / "log").iterdir())]
    return step


def test_nothing_to_review(run):
    assert run() == []


def test_urgent_issue_mentions_the_owner_and_the_ordinary_one_does_not(run):
    urgent, ordinary = run(ordinary="a pantry", urgent="a shelter")
    assert "--label urgent-review --body @someone\n\nIntro." in urgent and "- a shelter" in urgent
    assert "--label build-review --body Intro." in ordinary and "@" not in ordinary


def test_unchanged_list_says_nothing(run):
    assert run(urgent="a shelter", already_open={"urgent-review": "a shelter"}) == []


def test_changed_list_comments_with_a_mention(run):
    edit, comment = run(urgent="another shelter", already_open={"urgent-review": "a shelter"})
    assert edit.startswith("issue edit urgent-review --body @someone") and "another shelter" in edit
    assert comment.startswith("issue comment urgent-review --body @someone The list changed")


def test_cleared_list_closes_the_issue(run):
    assert [x.split(" --")[0] for x in run(already_open={"build-review": "a pantry"})] == ["issue close build-review"]
