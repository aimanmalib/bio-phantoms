"""Tests for the demo job in .github/workflows/ci.yml (ADR 0033).

The job runs `make demo` on a clean runner after the check job, holds the run
to the committed demo/stuck/RESULTS.md and keeps the logs as an artifact. The
expected cycles live in RESULTS.md, not in the workflow. The workflow text is
read with the standard library; no network.
"""
from __future__ import annotations

import re
import unittest

from test_ci_pages import CI, PINNED, ROOT, jobs, value

RESULTS = "demo/stuck/RESULTS.md"


def steps(job: str) -> list[str]:
    """The step blocks of one job, in order."""
    return re.split(r"^      - ", job.split("\n    steps:\n", 1)[1], flags=re.M)[1:]


class DemoJobTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.jobs = jobs(CI.read_text(encoding="utf-8"))
        cls.job = cls.jobs.get("demo", "")

    def test_job_exists_and_waits_for_check(self) -> None:
        self.assertIn("demo", self.jobs, "ci.yml has no demo job")
        self.assertEqual(value(self.job, "needs", 4), "check")
        self.assertIsNone(value(self.job, "if", 4), "the demo job runs on every push and pull request")
        self.assertLessEqual(int(value(self.job, "timeout-minutes", 4) or 0), 30)

    def test_runs_make_demo_then_compares_with_the_committed_table(self) -> None:
        runs = [value(s, "run", 8) or "" for s in steps(self.job)]
        self.assertIn("make demo", runs)
        demo_at = runs.index("make demo")
        later = "\n".join(steps(self.job)[demo_at + 1:])
        self.assertIn(f"git diff --exit-code -- {RESULTS}", later)
        self.assertTrue((ROOT / RESULTS).is_file())

    def test_expected_cycles_are_not_repeated_in_the_workflow(self) -> None:
        table = (ROOT / RESULTS).read_text(encoding="utf-8")
        rows = re.findall(r"^\| (stuck|control|patched) \|.*\| (\w+) \| (\d+) \|$", table, flags=re.M)
        self.assertEqual([r[0] for r in rows], ["stuck", "control", "patched"])
        for _, rise, limit in rows:
            for number in {rise, limit} - {"none"}:
                self.assertNotRegex(self.job, rf"\b{number}\b")

    def test_artifact_keeps_the_table_and_the_logs_even_on_failure(self) -> None:
        upload = [s for s in steps(self.job) if "actions/upload-artifact@" in s]
        self.assertEqual(len(upload), 1)
        step = upload[0]
        self.assertRegex(re.search(r"uses: *(\S+)", step).group(1), PINNED)
        self.assertEqual(value(step, "if", 8), "always()")
        paths = step.split("path: |\n", 1)[1]
        for want in (RESULTS, "build/demo/out/", "stuck.dis", "control.dis", "patched.dis"):
            self.assertIn(want, paths)


if __name__ == "__main__":
    unittest.main()
