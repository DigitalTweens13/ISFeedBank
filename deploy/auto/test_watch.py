from unittest import TestCase
from unittest.mock import patch
import watch


class DeploymentGate(TestCase):
    def setUp(self):
        self.sha = 'a' * 40
        self.run_data = dict(id=14, event='push', head_branch='main', head_sha=self.sha,
                             path=watch.WORKFLOW, head_repository=dict(full_name=watch.REPO),
                             status='completed', conclusion='success')

    def test_only_exact_push(self):
        self.assertTrue(watch.approved(self.sha, [self.run_data]))
        self.assertFalse(watch.approved(self.sha, []))
        for changed in [dict(event='pull_request'), dict(event='workflow_dispatch'),
                        dict(head_branch='pr'), dict(head_sha='b'*40), dict(path='unrelated'),
                        dict(head_repository=None), dict(head_repository=dict(full_name='another/fork')),
                        dict(status='queued'), dict(conclusion='failure'), dict(conclusion='cancelled')]:
            with self.subTest(changed=changed):
                self.assertFalse(watch.approved(self.sha, [self.run_data | changed]))

    def test_new_run_blocks_old_success(self):
        self.assertFalse(watch.approved(self.sha, [self.run_data, self.run_data | dict(id=15, status='in_progress')]))

    @patch('watch.subprocess.run')
    @patch('watch.checks_passed')
    @patch('watch.main_head')
    @patch('watch.Path.read_text')
    def test_no_redeploy_or_unapproved_release(self, read, head, passed, execute):
        head.return_value = read.return_value = self.sha
        watch.run()
        passed.assert_not_called()
        read.return_value = 'b'*40
        passed.return_value = False
        watch.run()
        execute.assert_not_called()
        passed.return_value = True
        watch.run()
        execute.assert_called_once_with(['bash', str(watch.DEPLOY), watch.ORIGIN, self.sha], check=True)

    @patch('watch.checks_passed')
    @patch('watch.main_head')
    def test_require_approval_again_after_build(self, head, passed):
        head.return_value = 'b' * 40
        with self.assertRaises(SystemExit):
            watch.run(self.sha)
        passed.assert_not_called()
        head.return_value = self.sha
        passed.return_value = False
        with self.assertRaises(SystemExit):
            watch.run(self.sha)
        passed.return_value = True
        watch.run(self.sha)
