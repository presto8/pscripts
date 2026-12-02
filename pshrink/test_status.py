"""Dependency-free progress-display tests: python3 -m unittest test_status.py."""

import contextlib
import errno
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import pty
import select
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).with_name('pshrink')
loader = importlib.machinery.SourceFileLoader('pshrink', str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
pshrink = importlib.util.module_from_spec(spec)
loader.exec_module(pshrink)


class BoardTests(unittest.TestCase):
    def test_progress_and_unknown_duration(self):
        board = pshrink.StatusBoard(True, 2)
        board.start('a.mkv', 1)
        board.duration('a.mkv', 10)
        board.progress('a.mkv', {'out_time_us': '5000000', 'speed': '2.0x'})
        board.start('b.mkv', 2)
        board.duration('b.mkv', None)
        board.progress('b.mkv', {'out_time_ms': '3000000', 'speed': '1.0x'})
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            board.draw()
        self.assertIn('1/2   50%    2.000x  ETA 00:00:03  a.mkv', output.getvalue())
        self.assertIn('2/2   --%    1.000x  ETA --:--:--  b.mkv', output.getvalue())
        self.assertNotIn('encoding', output.getvalue())
        self.assertNotIn('00:00:05/00:00:10', output.getvalue())
        lines = output.getvalue().splitlines()
        self.assertEqual(lines[0].index('a.mkv'), lines[1].index('b.mkv'))
        board.progress('a.mkv', {'out_time_us': 'N/A'})
        self.assertEqual(board.rows['a.mkv']['seconds'], 5)

    def test_aligned_columns_and_speed_precision(self):
        board = pshrink.StatusBoard(True, 100)
        board.start('short.mkv', 1)
        board.duration('short.mkv', 10)
        board.progress('short.mkv', {'out_time_us': '5000000', 'speed': '0.12345x'})
        board.start('long-filename.mkv', 100)
        board.progress('long-filename.mkv', {'speed': 'N/A'})
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            board.draw()
        first, second = output.getvalue().splitlines()
        self.assertTrue(first.startswith('   1/100  '))
        self.assertTrue(second.startswith(' 100/100  '))
        self.assertIn('0.123x', first)
        self.assertIn('--.---x', second)
        self.assertEqual(first.index('short.mkv'), second.index('long-filename.mkv'))
        for value in ('N/A', 'nan', 'inf', '-1x'):
            self.assertEqual(pshrink.encoding_speed(value), '--.---x')
        self.assertEqual(pshrink.encoding_speed('0x'), '0.000x')

    def test_eta_calculation_and_fallbacks(self):
        row = {'duration': 100, 'seconds': 40, 'speed': '0.5x', 'state': 'encoding'}
        self.assertEqual(pshrink.remaining_time(row), 120)
        for speed in ('?', 'N/A', 'nan', 'inf', '0x', '-1x'):
            self.assertIsNone(pshrink.remaining_time(dict(row, speed=speed)))
        self.assertIsNone(pshrink.remaining_time(dict(row, duration=None)))
        self.assertEqual(pshrink.remaining_time(dict(row, seconds=101)), 0)
        self.assertEqual(pshrink.remaining_time(dict(row, state='finishing')), 0)
        self.assertEqual(pshrink.remaining_time(dict(row, speed='2.3456x')), 26)

    def test_eta_over_99_hours_keeps_columns_aligned(self):
        board = pshrink.StatusBoard(True, 2)
        for path, number, duration in [('a.mkv', 1, 360000), ('b.mkv', 2, 10)]:
            board.start(path, number)
            board.duration(path, duration)
            board.progress(path, {'speed': '1x'})
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            board.draw()
        first, second = output.getvalue().splitlines()
        self.assertIn('ETA 100:00:00', first)
        self.assertIn('ETA  00:00:10', second)
        self.assertEqual(first.index('a.mkv'), second.index('b.mkv'))

    def test_narrow_terminal_preserves_filename(self):
        board = pshrink.StatusBoard(True, 1)
        board.start('a.mkv', 1)
        board.duration('a.mkv', 10)
        board.progress('a.mkv', {'out_time_us': '5000000', 'speed': '0.123x'})
        output = io.StringIO()
        with patch.object(pshrink.shutil, 'get_terminal_size', return_value=os.terminal_size((40, 8))):
            with contextlib.redirect_stdout(output):
                board.draw()
        line = output.getvalue().rstrip('\n')
        self.assertTrue(line.endswith('a.mkv'))
        self.assertLess(len(line), 40)
        self.assertIn('50%', line)
        self.assertIn('0.123x', line)
        self.assertNotIn('ETA', line)

    def test_overflow_and_safe_filename(self):
        board = pshrink.StatusBoard(True, 20)
        for i in range(20):
            board.start(f'{i}.mkv', i + 1)
        output = io.StringIO()
        with patch.object(pshrink.shutil, 'get_terminal_size', return_value=os.terminal_size((40, 6))):
            with contextlib.redirect_stdout(output):
                board.draw()
        self.assertEqual(len(output.getvalue().splitlines()), 3)
        self.assertIn('+18 more', output.getvalue())
        self.assertEqual(pshrink.terminal_text('猫\n\033[31m', 4), '猫??')

    def test_duration_fallback(self):
        for value in (None, 'N/A', '-1', '0', 'inf', 'nan'):
            with patch.object(pshrink, 'get_stream_info', return_value={'format': {'duration': value}}):
                self.assertIsNone(pshrink.get_duration('a.mkv'))
        with patch.object(pshrink, 'get_stream_info', side_effect=FileNotFoundError):
            self.assertIsNone(pshrink.get_duration('a.mkv'))


class ProcessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='status-test-', dir='/tmp/opencode')
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.bin = self.directory / 'bin'
        self.bin.mkdir()
        self.make_exe('ffprobe', "import json; print(json.dumps({'format': {'duration': '10'}}))")
        self.make_exe('ffpb', "import sys; print('FFPB_FALLBACK'); open(sys.argv[-2], 'w').write('encoded')")
        self.make_exe('ffmpeg', '''
import json, os, signal, sys, time
with open('commands.jsonl', 'a') as f:
    f.write(json.dumps(sys.argv[1:]) + '\\n')
if '-progress' in sys.argv:
    # More than a pipe buffer: stderr must be drained concurrently.
    sys.stderr.write('diagnostic\\n' * 12000)
    sys.stderr.flush()
    sys.stderr.buffer.write(b'\\xff\\n')
    sys.stderr.buffer.flush()
    for i in range(1, 4):
        print('out_time_us=' + str(i * 2500000))
        print('speed=2.0x')
        print('progress=continue', flush=True)
        time.sleep(float(os.environ.get('TEST_DELAY', '0.25')))
    print('progress=end', flush=True)
if os.environ.get('TEST_FAIL'):
    print('useful failure detail', file=sys.stderr)
    sys.exit(1)
with open(sys.argv[-2], 'w') as f:
    f.write('encoded')
''')
        for name in ('a.mkv', 'b.mkv'):
            (self.directory / name).write_text('input' * 100)
        self.env = dict(os.environ, PATH=str(self.bin) + ':' + os.environ['PATH'], TERM='xterm')

    def make_exe(self, name, body):
        path = self.bin / name
        path.write_text(f'#!{sys.executable}\n' + body)
        path.chmod(0o755)

    def run_pipe(self, *args, **env):
        return subprocess.run([sys.executable, str(SCRIPT), *args, 'a.mkv'],
                              cwd=self.directory, env=dict(self.env, **env),
                              capture_output=True, timeout=10)

    def run_tty(self, args, env=None, interrupt=False, resize=False):
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 100, 0, 0))
        process = subprocess.Popen([sys.executable, str(SCRIPT), *args],
                                   cwd=self.directory, env=dict(self.env, **(env or {})),
                                   stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
        os.close(slave)
        output = bytearray()
        deadline = time.monotonic() + 10
        signaled = resized = False
        try:
            while time.monotonic() < deadline:
                ready, _, _ = select.select([master], [], [], 0.1)
                if ready:
                    try:
                        data = os.read(master, 65536)
                    except OSError as exc:
                        if exc.errno == errno.EIO:
                            break
                        raise
                    if not data:
                        break
                    output.extend(data)
                if b'2.000x' in output and resize and not resized:
                    fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack('HHHH', 8, 40, 0, 0))
                    resized = True
                if b'2.000x' in output and interrupt and not signaled:
                    os.killpg(process.pid, signal.SIGINT)
                    signaled = True
            else:
                self.fail('status subprocess hung')
            return process.wait(timeout=2), bytes(output)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            os.close(master)

    def test_parallel_terminal_board_and_resize(self):
        code, output = self.run_tty(['--parallel', '2', 'a.mkv', 'b.mkv'], resize=True)
        self.assertEqual(code, 0, output)
        self.assertRegex(output, rb'1/2 [^\n]*a.mkv\r\n 2/2 [^\n]*b.mkv')
        self.assertRegex(output, rb'1/2 +25% +2\.000x +ETA 00:00:04 +a.mkv')
        self.assertIn(b'50%', output)
        self.assertIn(b'\033[1A\033[2K', output)
        self.assertIn(b'done: a.mkv', output)
        commands = [json.loads(line) for line in (self.directory / 'commands.jsonl').read_text().splitlines()]
        self.assertEqual(len(commands), 2)
        self.assertTrue(all('-nostats' in cmd and '-nostdin' in cmd for cmd in commands))

    def test_legacy_output_non_tty_and_no_status(self):
        result = self.run_pipe()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'FFPB_FALLBACK', result.stdout)
        self.assertNotIn(b'\033[', result.stdout)
        code, output = self.run_tty(['--no-status', 'b.mkv'])
        self.assertEqual(code, 0, output)
        self.assertIn(b'FFPB_FALLBACK', output)
        self.assertNotIn(b'\033[', output)

    def test_single_job_uses_board_automatically(self):
        code, output = self.run_tty(['a.mkv'])
        self.assertEqual(code, 0, output)
        self.assertRegex(output, rb'1/1 [^\n]*a.mkv')
        self.assertNotIn(b'FFPB_FALLBACK', output)

    def test_forced_pipe_status_and_failure(self):
        result = self.run_pipe('--status', TEST_FAIL='1')
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'useful failure detail', result.stderr)
        self.assertIn(b'failed: a.mkv', result.stdout)
        self.assertNotIn(b'\033[', result.stdout)

    def test_dumb_terminal_and_scripts(self):
        code, output = self.run_tty(['a.mkv'], env={'TERM': 'dumb'})
        self.assertIn(b'FFPB_FALLBACK', output)
        result = self.run_pipe('--status', '--script')
        self.assertEqual(result.returncode, 0)
        self.assertNotIn(b'\033[', result.stdout)
        script = (self.directory / 'a.mkv.pshrink.sh').read_text()
        self.assertNotIn('-progress', script)

    def test_interrupt_cancels_queued_jobs_and_cleans_board(self):
        code, output = self.run_tty(['--parallel', '1', 'a.mkv', 'b.mkv'],
                                    env={'TEST_DELAY': '10'}, interrupt=True)
        self.assertIn(b'Ctrl+C', output)
        self.assertIn(b'\033[1A\033[2K', output)
        self.assertEqual(len((self.directory / 'commands.jsonl').read_text().splitlines()), 1)


if __name__ == '__main__':
    unittest.main()
