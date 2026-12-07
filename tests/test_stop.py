"""Stopping a run (POSIX signals): the jobs it started stop with it and no further job starts."""
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

RUNNER = '''
import os, signal, sys
sys.path.insert(0, sys.argv[1])
from citybuild import jobs as J
signal.signal(signal.SIGINT, signal.default_int_handler)  # as in a terminal, whatever started the test
J.stop_on_sigterm()
d, first, rest = sys.argv[2], sys.argv[3], sys.argv[4]
job = "import os, signal, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); {}"
jobs = [(f"j{i}", [sys.executable, "-c", job.format(first if i == 0 else rest), f"{d}/started-{i}"], f"{d}/log-{i}")
        for i in range(4)]
try:
    J.run_many(jobs, dict(os.environ, CITYBUILD_WORKSPACE=d), 2, "test")
except KeyboardInterrupt:
    J.stop()
    sys.exit(130)
'''


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@unittest.skipIf(os.name == 'nt', 'POSIX signals')
class Stop(unittest.TestCase):
    def runner(self, d, first, rest='time.sleep(60)'):
        return subprocess.Popen([sys.executable, '-c', RUNNER, str(ROOT), d, first, rest], stdout=subprocess.DEVNULL)

    def started(self, d, jobs, timeout=30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if all((Path(d) / f'started-{i}').exists() for i in jobs):
                time.sleep(.3)
                return [int((Path(d) / f'started-{i}').read_text()) for i in jobs]
            time.sleep(.1)
        self.fail('jobs did not start')

    def test_sigterm_to_the_command_stops_its_jobs(self):
        with tempfile.TemporaryDirectory() as d:
            proc = self.runner(d, 'time.sleep(60)')
            pids = self.started(d, [0, 1])
            proc.send_signal(signal.SIGTERM)
            self.assertEqual(proc.wait(timeout=30), 143)
            self.assertFalse(any(alive(p) for p in pids))
            self.assertFalse((Path(d) / 'started-2').exists() or (Path(d) / 'started-3').exists())

    def test_ctrl_c_to_the_command_stops_its_jobs(self):
        with tempfile.TemporaryDirectory() as d:
            proc = self.runner(d, 'time.sleep(60)')
            pids = self.started(d, [0, 1])
            proc.send_signal(signal.SIGINT)
            self.assertEqual(proc.wait(timeout=30), 130)
            self.assertFalse(any(alive(p) for p in pids))
            self.assertFalse((Path(d) / 'started-2').exists() or (Path(d) / 'started-3').exists())

    def test_a_job_killed_on_its_own_is_a_failed_job(self):
        """`kill` of one stuck job skips it; the run goes on with the others."""
        with tempfile.TemporaryDirectory() as d:
            proc = self.runner(d, 'time.sleep(1); os.kill(os.getpid(), signal.SIGTERM)', 'time.sleep(2)')
            self.assertEqual(proc.wait(timeout=30), 0)
            self.assertTrue(all((Path(d) / f'started-{i}').exists() for i in range(4)))
            self.assertIn('[exit -15', (Path(d) / 'log-0').read_text())


if __name__ == '__main__':
    unittest.main()
