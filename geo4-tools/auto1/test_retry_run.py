import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import retry_run


class RetryRunTest(unittest.TestCase):
    def own_run(self, **changes):
        result = dict(id=42, run_attempt=1, conclusion="failure", status="completed",
                      head_branch="main", head_sha="a"*40, event="workflow_dispatch",
                      path=retry_run.WORKFLOW, head_repository={"full_name": retry_run.REPO})
        result.update(changes)
        return result

    def test_requires_current_trusted_revision_and_bounds_attempts(self):
        self.assertTrue(retry_run.trusted(self.own_run(), "a"*40))
        for change in (dict(run_attempt=4), dict(head_branch="other"), dict(event="pull_request"),
                       dict(head_repository={"full_name": "other/repo"}), dict(head_sha="b"*40)):
            self.assertFalse(retry_run.trusted(self.own_run(**change), "a"*40))

    def test_only_transport_marker_enables_retry(self):
        step = {"name": retry_run.MARKER, "conclusion": "success"}
        self.assertTrue(retry_run.flagged([dict(name="GEO4 plan", conclusion="failure", steps=[step])]))
        self.assertFalse(retry_run.flagged([dict(name="GEO4 build", conclusion="failure", steps=[])]))
        self.assertFalse(retry_run.flagged([dict(name="GEO4 protected publish", conclusion="failure", steps=[step])]))

    def test_does_not_rerun_if_another_attempt_started(self):
        for current, expected in ((self.own_run(), True), (self.own_run(run_attempt=2), False)):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as tmp:
                event = Path(tmp)/"event.json"
                event.write_text(json.dumps({"workflow_run": self.own_run()}))
                ref = {"object": {"sha": "a"*40}}
                jobs = {"jobs": [dict(name="GEO4 build", conclusion="failure",
                                      steps=[dict(name=retry_run.MARKER, conclusion="success")])]}
                with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event)}), \
                     patch("retry_run.time.sleep"), \
                     patch("retry_run.api", side_effect=[ref, jobs, current, ref, {}]) as api:
                    retry_run.main()
                calls = [call for call in api.call_args_list if call.args[-1] == "POST"]
                self.assertEqual(expected, bool(calls))
