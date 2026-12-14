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
    def test_refresh_flushes_only_after_the_redrawn_board(self):
        class TrackingOutput(io.StringIO):
            def __init__(self):
                super().__init__()
                self.flush_count = 0

            def flush(self):
                self.flush_count += 1
                super().flush()

        class OneRefresh:
            def __init__(self):
                self.calls = 0

            def wait(self, _timeout):
                self.calls += 1
                return self.calls > 1

        board = pshrink.StatusBoard(True, 1)
        board.start('a.mkv', 1)
        board.duration('a.mkv', 10)
        board.height = 1
        board.stop = OneRefresh()
        output = TrackingOutput()

        with contextlib.redirect_stdout(output):
            board.refresh()

        self.assertEqual(output.flush_count, 1)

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

    def test_encode_plan_formatting(self):
        streams = [
            {'codec_type': 'video', 'codec_name': 'h264', 'bit_rate': '8192000', 'height': 2160},
            {'codec_type': 'audio', 'codec_name': 'aac', 'bit_rate': '127000'},
        ]
        self.assertEqual(
            pshrink.format_encode_plan(streams, {'vertical': 1080, 'opus': True}),
            'h264 8192k -> x265, 2160p -> 1080p, aac 127k -> opus',
        )
        self.assertEqual(
            pshrink.format_encode_plan(streams, {'vertical': 0, 'opus': False}),
            'h264 8192k -> x265',
        )
        self.assertEqual(pshrink.format_encode_plan([], {'vertical': 0, 'opus': True}), '')
        self.assertEqual(
            pshrink.format_encode_plan(streams, {'vertical': 1080, 'opus': True, 'auto': True}),
            'auto: h264 8192k -> x265, 2160p -> 1080p, aac 127k -> opus',
        )
        self.assertEqual(
            pshrink.get_total_bitrate({'format': {'bit_rate': '8319000'}}, streams),
            8319000,
        )
        self.assertEqual(pshrink.get_total_bitrate({}, streams), 8319000)
        self.assertIsNone(pshrink.get_total_bitrate(None, []))
        self.assertEqual(
            pshrink.x265_video_filter(1080),
            'scale=w=-2:h=1080:force_original_aspect_ratio=decrease:force_divisible_by=2',
        )
        self.assertEqual(
            pshrink.x265_video_filter(0),
            'pad=ceil(iw/2)*2:ceil(ih/2)*2',
        )

    def test_board_prints_plan_on_the_right(self):
        plan = 'auto: h264 8192k -> x265, 2160p -> 1080p, aac 127k -> opus'
        board = pshrink.StatusBoard(True, 1)
        board.start('movie.mkv', 1)
        board.duration('movie.mkv', 100)
        board.set_plan('movie.mkv', plan, 8319000)

        # A zero-time progress report cannot produce a bitrate estimate.
        board.progress('movie.mkv', {'out_time_us': '0', 'speed': '2.0x',
                                     'total_size': '100000'})
        output = io.StringIO()
        with patch.object(pshrink.shutil, 'get_terminal_size', return_value=os.terminal_size((140, 8))):
            with contextlib.redirect_stdout(output):
                board.draw()
        self.assertNotIn('8319k -> ', output.getvalue())

        # Show an estimate on the first report with positive media time.
        board.progress('movie.mkv', {'out_time_us': '4000000', 'speed': '2.0x',
                                     'total_size': '600000'})
        output = io.StringIO()
        with patch.object(pshrink.shutil, 'get_terminal_size', return_value=os.terminal_size((140, 8))):
            with contextlib.redirect_stdout(output):
                board.draw()
        self.assertTrue(output.getvalue().rstrip('\n').endswith(plan + '  8319k -> 1200k'))

        # 3.75 MB written over 25 s of media -> 1200 kbit/s.
        board.progress('movie.mkv', {'out_time_us': '25000000', 'speed': '2.0x',
                                     'total_size': '3750000'})
        output = io.StringIO()
        with patch.object(pshrink.shutil, 'get_terminal_size', return_value=os.terminal_size((140, 8))):
            with contextlib.redirect_stdout(output):
                board.draw()
        line = output.getvalue().rstrip('\n')
        expected_plan = plan + '  8319k -> 1200k'
        self.assertEqual(len(line), 139)
        self.assertTrue(line.endswith(expected_plan))
        self.assertIn('movie.mkv', line)

        # Narrow terminals keep the filename and drop the plan.
        output = io.StringIO()
        with patch.object(pshrink.shutil, 'get_terminal_size', return_value=os.terminal_size((40, 8))):
            with contextlib.redirect_stdout(output):
                board.draw()
        line = output.getvalue().rstrip('\n')
        self.assertTrue(line.endswith('movie.mkv'))
        self.assertNotIn('h264', line)

    def test_board_aligns_live_bitrate_columns_across_rows(self):
        board = pshrink.StatusBoard(True, 2)
        rows = [
            ('short.mkv', 3_160_000, 507_000),
            ('long-name.mkv', 30_990_000, 1_226_000),
        ]
        for number, (path, original, estimate) in enumerate(rows, 1):
            board.start(path, number)
            board.duration(path, 100)
            board.set_plan(path, 'h264 -> x265', original)
            board.rows[path]['bitrate_est'] = estimate

        output = io.StringIO()
        with patch.object(pshrink.shutil, 'get_terminal_size', return_value=os.terminal_size((180, 8))):
            with contextlib.redirect_stdout(output):
                board.draw()

        lines = output.getvalue().splitlines()
        old_fields = [line.index(value) + len(value) - 1
                      for line, value in zip(lines, ('3160k', '30990k'))]
        new_fields = [line.rindex('k') for line in lines]
        self.assertEqual(old_fields[0], old_fields[1])
        self.assertEqual(new_fields[0], new_fields[1])
        self.assertTrue(lines[0].endswith(' 3160k ->  507k'))
        self.assertTrue(lines[1].endswith('30990k -> 1226k'))

    def test_done_lines_align_stats_and_include_final_bitrate(self):
        stats = {
            'elapsed': 1,
            'duration': 10,
            'old_size': 1_000_000,
            'new_size': 100_000,
        }
        with patch.object(pshrink, 'DONE_PATH_WIDTH', len('long-filename.mp4')):
            short = pshrink.format_done_line('a.mp4', 1, 2, True, stats)
            long = pshrink.format_done_line('long-filename.mp4', 2, 2, True, stats)

        self.assertEqual(short.index('-90%'), long.index('-90%'))
        self.assertIn('800k ->', short)
        self.assertIn('80k', short)

    def test_done_stats_formatting(self):
        self.assertEqual(pshrink.format_bytes(500), '500B')
        self.assertEqual(pshrink.format_bytes(1536), '1.5K')
        self.assertEqual(pshrink.format_bytes(25 * 1024 ** 2), '25M')
        self.assertEqual(pshrink.format_bytes(2 * 1024 ** 3), '2.0G')

        self.assertEqual(pshrink.format_size_delta(1000, 1000), '1000B -> 1000B')
        self.assertEqual(pshrink.format_size_delta(1000, 996), '1000B -> 996B')
        self.assertEqual(pshrink.format_size_delta(1000, 350), '1000B -> 350B')
        self.assertEqual(pshrink.format_size_pct(1000, 1000), '0%')
        self.assertEqual(pshrink.format_size_pct(1000, 996), '-0.4%')
        self.assertEqual(pshrink.format_size_pct(1000, 350), '-65%')
        self.assertEqual(pshrink.format_size_pct(1000, 1500), '+50%')

        summary = pshrink.format_done_stats({
            'elapsed': 125.0,
            'old_size': 2 * 1024 ** 3,
            'new_size': 512 * 1024 ** 2,
            'old_vcodec': 'h264',
            'new_vcodec': 'hevc',
            'old_height': 2160,
            'new_height': 1080,
            'old_acodec': 'aac',
            'new_acodec': 'opus',
            'duration': 250.0,
        }, True)
        self.assertEqual(
            summary,
            ' -75%   2.0G ->  512M  h264 -> hevc  2160p -> 1080p  aac -> opus   68719k ->  17180k',
        )

        kept = pshrink.format_done_stats({
            'elapsed': 12.3,
            'old_size': 100 * 1024 ** 2,
            'new_size': 110 * 1024 ** 2,
            'kept_original': True,
            'old_vcodec': 'hevc',
            'new_vcodec': 'hevc',
            'duration': 24.6,
        }, True)
        self.assertEqual(kept, ' +10%   100M ->  110M  not smaller, kept original')
        self.assertNotIn('hevc -> hevc', kept)

        self.assertEqual(pshrink.format_done_stats({'elapsed': 4.2, 'old_vcodec': 'h264'}, False), '')

        # Done line keeps the same n/m column layout as active rows, with "done"/"fail" in place of nn%.
        board = pshrink.StatusBoard(True, 10)
        board.start('movie.mkv', 1)
        board.start('other.mkv', 10)
        board.duration('other.mkv', 100)
        board.progress('other.mkv', {'out_time_us': '50000000', 'speed': '1.5x'})
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            board.finish('movie.mkv', True, stats={
                'elapsed': 125.0,
                'old_size': 1000,
                'new_size': 400,
                'old_vcodec': 'vp9',
                'new_vcodec': 'hevc',
                'duration': 250.0,
            })
        lines = output.getvalue().splitlines()
        self.assertEqual(
            lines[0],
            '  1/10  done    2.000x      00:02:05  movie.mkv   -60%  1000B ->  400B  vp9 -> hevc',
        )
        self.assertIn(' 10/10   50%    1.500x  ETA 00:00:34  other.mkv', lines[1])
        self.assertEqual(lines[0].index('movie.mkv'), lines[1].index('other.mkv'))

        fail_output = io.StringIO()
        with contextlib.redirect_stdout(fail_output):
            board.finish('other.mkv', False, stats={'elapsed': 4.0})
        self.assertEqual(
            fail_output.getvalue().splitlines()[-1],
            ' 10/10  fail   --.---x      00:00:04  other.mkv',
        )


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
        self.assertRegex(output, rb' 1/2  done +\d+\.\d{3}x +\d{2}:\d{2}:\d{2}  a\.mkv')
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
        self.assertRegex(output, rb'adaptive')
        self.assertNotIn(b'FFPB_FALLBACK', output)

    def test_forced_pipe_status_and_failure(self):
        result = self.run_pipe('--status', TEST_FAIL='1')
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'useful failure detail', result.stderr)
        self.assertRegex(result.stdout, rb' 1/1  fail +--\.---x +\d{2}:\d{2}:\d{2}  a\.mkv')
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

    def test_done_line_includes_codec_size_resolution_and_elapsed_stats(self):
        self.make_exe('ffprobe', '''import json
print(json.dumps({
    'format': {'duration': '10'},
    'streams': [
        {'index': 0, 'codec_type': 'video', 'codec_name': 'h264', 'width': 3840, 'height': 2160},
        {'index': 1, 'codec_type': 'audio', 'codec_name': 'aac', 'bit_rate': '192000'},
    ],
}))
''')
        code, output = self.run_tty(['--auto', 'a.mkv'], env={'TEST_DELAY': '0.01'})
        self.assertEqual(code, 0, output)
        self.assertRegex(
            output,
            rb' 1/1  done +\d+\.\d{3}x +\d{2}:\d{2}:\d{2}  a\.mkv   -99%\s+500B ->\s+7B  h264 -> hevc  2160p -> 1080p  aac -> opus',
        )

        # Kept original when output is larger than input.
        (self.directory / 'b.mkv').write_text('tiny')
        code, output = self.run_tty(['--auto', 'b.mkv'], env={'TEST_DELAY': '0.01'})
        self.assertEqual(code, 0, output)
        self.assertRegex(
            output,
            rb' 1/1  done +\d+\.\d{3}x +\d{2}:\d{2}:\d{2}  b\.mkv   \+75%\s+4B ->\s+7B  not smaller, kept original',
        )

        # Pipe / --no-status mode also logs the same n/m done line and stats.
        (self.directory / 'c.mkv').write_text('input' * 100)
        (self.directory / 'd.mkv').write_text('input' * 100)
        result = subprocess.run(
            [sys.executable, str(SCRIPT), '--auto', '--no-status', 'c.mkv', 'd.mkv'],
            cwd=self.directory,
            env=self.env,
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(
            result.stdout,
            rb' 2/2  done +\d+\.\d{3}x +\d{2}:\d{2}:\d{2}  d\.mkv   -99%\s+500B ->\s+7B  h264 -> hevc  2160p -> 1080p  aac -> opus',
        )

    def test_ffreports_are_written_to_logs_dir_for_success_and_failure(self):
        self.make_exe('ffmpeg', '''
import os, sys
ffreport = os.environ.get('FFREPORT', '')
if ffreport.startswith('file='):
    report_file = ffreport[5:].rsplit(':level=', 1)[0]
    with open(report_file, 'w') as f:
        f.write('ffmpeg log output\\n')
if os.environ.get('TEST_FAIL'):
    sys.exit(1)
with open(sys.argv[-2], 'w') as f:
    f.write('encoded')
''')
        code, output = self.run_tty(['a.mkv'])
        self.assertEqual(code, 0, output)
        self.assertFalse((self.directory / '0,log,a.mkv.log').exists())
        self.assertEqual((self.directory / 'logs' / 'a.mkv.log').read_text(), 'ffmpeg log output\n')

        code, output = self.run_tty(['b.mkv'], env={'TEST_FAIL': '1'})
        self.assertEqual(code, 1, output)
        self.assertFalse((self.directory / '0,log,b.mkv.log').exists())
        self.assertEqual((self.directory / 'logs' / 'b.mkv.log').read_text(), 'ffmpeg log output\n')

        # A successful encode that produced a larger file is abandoned, but its
        # report is still kept in logs/.
        (self.directory / 'c.mkv').write_text('tiny')
        code, output = self.run_tty(['c.mkv'])
        self.assertEqual(code, 0, output)
        self.assertIn(b'not smaller, kept original', output)
        self.assertFalse((self.directory / '0,log,c.mkv.log').exists())
        self.assertEqual((self.directory / 'logs' / 'c.mkv.log').read_text(), 'ffmpeg log output\n')


if __name__ == '__main__':
    unittest.main()
