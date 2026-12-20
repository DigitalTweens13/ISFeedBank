"""Exercise release.sh in a disposable directory with shell doubles, no Docker or network."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

OLD = 'a' * 40
NEW = 'b' * 40
DOUBLES = r'''
flock() { :; }
sleep() { :; }
git() { if [[ $* == *rev-parse* ]]; then echo "$NEW"; fi; }
find() { printf '%s\n' 001_initial.sql 004_review_batch_items.sql 004_assignment_recovery.sql 005_case_event_failures.sql; }
python3() { echo gate >> log; [[ $CASE != changed ]]; }
curl() { if [[ $* == */panel/ ]]; then echo 'action="/enter"'; else echo 401; fi; }
docker() {
    echo "$*" >> log
    case "$*" in
        *SELECT*purpose*) echo archive ;;
        *SELECT*version*) echo 001_initial.sql
            [[ $CASE == missing_batch ]] || echo 004_review_batch_items.sql
            [[ $CASE == missing_recovery ]] || echo 004_assignment_recovery.sql
            if [[ $CASE != migration ]]; then echo 005_case_event_failures.sql; fi ;;
        *" build "*)
            if [[ $* != *"-p isfeedbank-candidate "* ]]; then touch overwritten; fi
            [[ $CASE != build ]];;
        "image inspect sha256:old") [[ ! -e overwritten && $CASE != recovery && $CASE != missing ]] ;;
        "image inspect isfeedbank-recovery-"*) [[ $CASE == recovery && $* == *":$OLD" ]] ;;
        "tag sha256:old "*) [[ ! -e overwritten && $CASE != recovery && $CASE != missing ]] ;;
        "tag isfeedbank-candidate-gateway:"*) [[ $CASE != promote ]] ;;
        *" up "*)
            [[ $* == *"-p isfeedbank-team "* && $* == *"--no-deps api gateway worker" ]] || return 1
            if [[ $* == *previous-compose* ]]; then touch restored; fi ;;
        *State.Running*) echo true ;;
        "inspect "*) echo sha256:old ;;
        *rabbitmqctl*) if [[ $CASE != unhealthy || -e restored ]]; then echo 'reviews.labeling 1'; fi ;;
    esac
}
'''


class Release(TestCase):
    def simulate(self, scenario):
        script = Path(__file__).with_name('release.sh').read_text()
        with TemporaryDirectory() as work:
            root = Path(work)
            for name in ('source/.git', 'source/deploy', 'previous-compose'):
                (root / name).mkdir(parents=True)
            for name in ('team.env', 'current', 'source/deploy/compose.yaml'):
                (root / name).write_text(OLD)
            script = script.replace('state=/var/lib/isfeedbank-auto', 'state="$TEAM_DIR"')
            result = subprocess.run(
                ['/bin/bash', '-c', DOUBLES + script, 'release', 'test-origin', NEW],
                env=dict(PATH='/usr/bin:/bin', TEAM_DIR=work, NEW=NEW, OLD=OLD,
                         CASE=scenario, DEMO_ORIGIN='https://example.invalid'),
                cwd=work, capture_output=True, text=True, timeout=15,
            )
            log = (root / 'log').read_text()
            success = scenario in ('normal', 'recovery')
            rollback = scenario in ('unhealthy', 'promote')
            self.assertEqual(result.returncode == 0, success, result)
            self.assertEqual((root / 'current').read_text().strip(), NEW if success else OLD)
            self.assertFalse((root / 'overwritten').exists())
            self.assertEqual((root / 'restored').exists(), rollback)
            self.assertEqual((root / ('blocked-' + NEW)).exists(), rollback)
            if success or rollback:
                self.assertLess(log.index('isfeedbank-previous-worker:local'), log.index('gate\n'))
                self.assertLess(log.index('gate\n'), log.index('tag isfeedbank-candidate-api'))
            else:
                self.assertNotIn('tag isfeedbank-candidate-', log)
                self.assertNotIn(' up ', log)
            if rollback:
                self.assertIn('Previous release is healthy', result.stdout)
                self.assertEqual(log.count('tag isfeedbank-previous-'), 3)

    def test_promote(self):
        for case in ('normal', 'recovery'):
            with self.subTest(case=case):
                self.simulate(case)

    def test_no_switch(self):
        for case in ('missing', 'changed', 'build', 'migration', 'missing_batch', 'missing_recovery'):
            with self.subTest(case=case):
                self.simulate(case)

    def test_restore(self):
        for case in ('unhealthy', 'promote'):
            with self.subTest(case=case):
                self.simulate(case)
