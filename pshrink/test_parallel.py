"""Tests for --parallel / --parallel auto adaptive scheduling: python3 -m unittest -v test_parallel.py."""

import ast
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
import threading
import time
import unittest
from concurrent.futures import FIRST_COMPLETED
from unittest.mock import patch


SCRIPT = Path(__file__).with_name('pshrink')
loader = importlib.machinery.SourceFileLoader('pshrink', str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
pshrink = importlib.util.module_from_spec(spec)
loader.exec_module(pshrink)


class CliTests(unittest.TestCase):
    def test_cli_help_strings_are_valid_argparse_formats(self):
        tree = ast.parse(SCRIPT.read_text())
        help_strings = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr != 'add_argument':
                continue
            for keyword in node.keywords:
                if keyword.arg == 'help' and isinstance(keyword.value, ast.Constant):
                    if isinstance(keyword.value.value, str):
                        help_strings.append(keyword.value.value)

        self.assertTrue(help_strings)
        for help_text in help_strings:
            parser = pshrink.argparse.ArgumentParser(add_help=False)
            parser.add_argument('--test-option', help=help_text)
            parser.format_help()

    def test_parallel_variants(self):
        self.assertEqual(pshrink.parse_args(['a.mkv']).parallel, 'auto')
        self.assertTrue(pshrink.parse_args(['a.mkv']).auto)
        self.assertFalse(pshrink.parse_args(['--no-auto', 'a.mkv']).auto)
        self.assertTrue(pshrink.parse_args(['--auto', 'a.mkv']).auto)
        self.assertFalse(pshrink.parse_args(['a.mkv']).debug)
        self.assertTrue(pshrink.parse_args(['--debug', 'a.mkv']).debug)
        self.assertEqual(pshrink.parse_args(['a.mkv', 'b.mkv']).parallel, 'auto')
        self.assertEqual(pshrink.parse_args(['--parallel', '1', 'a.mkv', 'b.mkv']).parallel, 1)
        self.assertEqual(pshrink.parse_args(['--parallel=1', 'a.mkv', 'b.mkv']).parallel, 1)

        args = pshrink.parse_args(['--parallel', 'a.mkv', 'b.mkv'])
        self.assertEqual(args.parallel, 'auto')
        self.assertEqual(args.paths, ['a.mkv', 'b.mkv'])

        args = pshrink.parse_args(['a.mkv', '--parallel'])
        self.assertEqual(args.parallel, 'auto')
        self.assertEqual(args.paths, ['a.mkv'])

        args = pshrink.parse_args(['--parallel', 'auto', 'a.mkv'])
        self.assertEqual(args.parallel, 'auto')
        self.assertEqual(args.paths, ['a.mkv'])

        args = pshrink.parse_args(['--parallel=auto', 'a.mkv'])
        self.assertEqual(args.parallel, 'auto')
        self.assertEqual(args.paths, ['a.mkv'])

        args = pshrink.parse_args(['--parallel', '3', 'a.mkv'])
        self.assertEqual(args.parallel, 3)
        self.assertEqual(args.paths, ['a.mkv'])

        args = pshrink.parse_args(['--parallel=4', 'a.mkv'])
        self.assertEqual(args.parallel, 4)
        self.assertEqual(args.paths, ['a.mkv'])

    def test_parallel_double_dash_and_numeric_filenames(self):
        args = pshrink.parse_args(['--parallel', '--', '2'])
        self.assertEqual(args.parallel, 'auto')
        self.assertEqual(args.paths, ['2'])

        args = pshrink.parse_args(['--parallel', '2.mkv'])
        self.assertEqual(args.parallel, 'auto')
        self.assertEqual(args.paths, ['2.mkv'])

    def test_parallel_invalid_values(self):
        for bad in (['--parallel', '0', 'a.mkv'],
                    ['--parallel', '-2', 'a.mkv'],
                    ['--parallel=foo', 'a.mkv'],
                    ['--parallel', '2']):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    pshrink.parse_args(bad)


class TelemetryTests(unittest.TestCase):
    def test_usable_cpus_respects_affinity_and_cgroup_quota(self):
        fake_max = io.StringIO('200000 100000\n')
        with patch.object(pshrink.os, 'sched_getaffinity', return_value=set(range(16)), create=True):
            with patch('builtins.open', return_value=fake_max):
                self.assertEqual(pshrink.get_usable_cpus(), 2)

        fake_fractional = io.StringIO('150000 100000\n')
        with patch.object(pshrink.os, 'sched_getaffinity', return_value=set(range(16)), create=True):
            with patch('builtins.open', return_value=fake_fractional):
                self.assertEqual(pshrink.get_usable_cpus(), 1)

        fake_unlimited = io.StringIO('max 100000\n')
        with patch.object(pshrink.os, 'sched_getaffinity', return_value=set(range(12)), create=True):
            with patch('builtins.open', return_value=fake_unlimited):
                self.assertEqual(pshrink.get_usable_cpus(), 12)

    def test_cpu_times_counts_iowait_as_busy_and_ignores_guest(self):
        # user=100 nice=0 system=0 idle=500 iowait=400 irq=0 softirq=0 steal=0 guest=999
        stat = 'cpu  100 0 0 500 400 0 0 0 999 0\ncpu0 100 0 0 500 400 0 0 0 999 0\n'
        with patch('builtins.open', return_value=io.StringIO(stat)):
            prev = pshrink.read_cpu_times()
        self.assertEqual(prev, (1000, 500))
        curr = (2000, 1000)
        # 500 idle delta out of 1000 total delta -> 50% busy (iowait counted as busy).
        self.assertAlmostEqual(pshrink.cpu_busy_ratio(prev, curr), 0.5)
        self.assertIsNone(pshrink.cpu_busy_ratio(prev, prev))
        self.assertIsNone(pshrink.cpu_busy_ratio(None, curr))

    def test_psi_and_meminfo_parsing(self):
        psi = 'some avg10=12.50 avg60=5.00 avg300=1.00 total=123\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n'
        with patch('builtins.open', return_value=io.StringIO(psi)):
            self.assertAlmostEqual(pshrink.read_cpu_psi_avg10(), 12.5)
        with patch('builtins.open', side_effect=FileNotFoundError):
            self.assertIsNone(pshrink.read_cpu_psi_avg10())

        meminfo = 'MemTotal:       16384000 kB\nMemAvailable:    4194304 kB\n'
        with patch('builtins.open', return_value=io.StringIO(meminfo)):
            self.assertEqual(pshrink.read_mem_available_bytes(), 4194304 * 1024)

    def test_can_scale_up_thresholds(self):
        gib = 1024 ** 3
        self.assertTrue(pshrink.can_scale_up(0.79, 14.9, 4 * gib, 2 * gib))
        self.assertTrue(pshrink.can_scale_up(0.50, None, None, 2 * gib))
        self.assertFalse(pshrink.can_scale_up(None, 0.0, 10 * gib, 2 * gib))
        self.assertFalse(pshrink.can_scale_up(0.80, 0.0, 10 * gib, 2 * gib))
        self.assertFalse(pshrink.can_scale_up(0.40, 15.0, 10 * gib, 2 * gib))
        self.assertFalse(pshrink.can_scale_up(0.40, 0.0, 4 * gib - 1, 2 * gib))
        self.assertFalse(pshrink.can_scale_up(0.40, 0.0, 5 * gib - 1, 3 * gib))
        self.assertTrue(pshrink.can_scale_up(0.40, 0.0, 5 * gib, 3 * gib))


class TelemetryRowTests(unittest.TestCase):
    def test_auto_telemetry_formats_states_and_samples_realtime_cpu(self):
        gib = 1024 ** 3
        now = [0.0]
        cpu_samples = iter([(1000, 500), (2000, 1200), (3000, 1350)])
        psi_val = [1.5]
        mem_val = [16 * gib]
        telemetry = pshrink.AutoTelemetry(
            max_workers=3,
            total_jobs=4,
            mem_per_job=2 * gib,
            ramp_interval=15.0,
            sample_interval=1.0,
            clock_fn=lambda: now[0],
            cpu_fn=lambda: next(cpu_samples),
            psi_fn=lambda: psi_val[0],
            mem_fn=lambda: mem_val[0],
        )
        telemetry.update_scheduler(active=1, pending=3, last_launch=0.0)
        first = telemetry.format_line()
        self.assertEqual(first, ' adaptive  cpu --%/80%  psi 1.5/15  mem 16.0G/4.0G  next 15s')

        # Within sample_interval (<1s), CPU baseline does not re-sample, countdown updates.
        now[0] = 0.4
        self.assertIn('next 15s', telemetry.format_line())

        # After >=1s, real-time CPU delta (300 busy out of 1000 -> 30%) and countdown update.
        now[0] = 2.0
        second = telemetry.format_line()
        self.assertEqual(second, ' adaptive  cpu 30%/80%  psi 1.5/15  mem 16.0G/4.0G  next 13s')

        # Gate hold reason shows once settling window elapses.
        now[0] = 16.0
        telemetry.record_gate(0.85, 1.5, 16 * gib, 'hold: cpu')
        self.assertTrue(telemetry.format_line().endswith('hold: cpu'))

        telemetry.update_scheduler(active=3, pending=1, last_launch=16.0)
        self.assertTrue(telemetry.format_line().endswith('at max'))

        telemetry.update_scheduler(active=3, pending=0, last_launch=16.0)
        self.assertTrue(telemetry.format_line().endswith('encoding'))
        telemetry.update_scheduler(active=0, pending=0, last_launch=16.0)
        self.assertTrue(telemetry.format_line().endswith('draining'))

        telemetry.update_scheduler(active=1, pending=2, last_launch=16.0, paused=1, paused_reason='cpu')
        paused_line = telemetry.format_line()
        self.assertIn('adaptive', paused_line)
        self.assertNotIn('(1p)', paused_line)
        self.assertTrue(paused_line.endswith('paused: cpu'))

    def test_status_board_renders_paused_row_and_freezes_eta(self):
        board = pshrink.StatusBoard(True, 2)
        board.start('a.mkv', 1)
        board.duration('a.mkv', 100)
        board.progress('a.mkv', {'out_time_us': '50000000', 'speed': '2.0x'})
        board.start('b.mkv', 2)
        board.duration('b.mkv', 100)
        board.progress('b.mkv', {'out_time_us': '25000000', 'speed': '2.0x'})
        board.set_paused('b.mkv', True)
        output = io.StringIO()
        with patch.object(pshrink.shutil, 'get_terminal_size', return_value=os.terminal_size((100, 10))):
            with contextlib.redirect_stdout(output):
                board.draw()
        lines = output.getvalue().splitlines()
        self.assertIn('2.000x', lines[0])
        self.assertIn('ETA 00:00:25', lines[0])
        self.assertIn('paused', lines[1])
        self.assertIn('ETA --:--:--', lines[1])
        self.assertEqual(lines[0].index('a.mkv'), lines[1].index('b.mkv'))

    def test_status_board_renders_telemetry_on_last_row_even_with_overflow(self):
        gib = 1024 ** 3
        telemetry = pshrink.AutoTelemetry(
            max_workers=4,
            total_jobs=10,
            mem_per_job=3 * gib,
            clock_fn=lambda: 5.0,
            cpu_fn=lambda: (1000, 500),
            psi_fn=lambda: None,
            mem_fn=lambda: 12 * gib,
        )
        telemetry.update_scheduler(active=2, pending=8, last_launch=0.0)
        board = pshrink.StatusBoard(True, 10, telemetry=telemetry)
        for i in range(5):
            board.start(f'{i}.mkv', i + 1)
        output = io.StringIO()
        with patch.object(pshrink.shutil, 'get_terminal_size', return_value=os.terminal_size((100, 6))):
            with contextlib.redirect_stdout(output):
                board.draw()
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn('+4 more', lines[1])
        self.assertEqual(lines[-1], ' adaptive  cpu --%/80%  psi --/15  mem 12.0G/5.0G  next 10s')


class AdaptiveSchedulerTests(unittest.TestCase):
    def _run_sim(self, paths, max_workers, mem_per_job, telemetry_fn, job_duration=100.0):
        """Deterministic virtual-clock harness driving run_adaptive with real futures."""
        clock = [0.0]
        lock = threading.Lock()
        active = {}
        events = []
        max_concurrent = [0]

        def clock_fn():
            return clock[0]

        def worker_fn(path, number):
            with lock:
                active[path] = clock[0] + job_duration
                max_concurrent[0] = max(max_concurrent[0], len(active))
                events.append(('start', clock[0], path, len(active)))
            while True:
                with lock:
                    if path not in active:
                        break
                time.sleep(0.001)
            return path != 'fail.mkv'

        def wait_fn(futures, timeout=None, return_when=FIRST_COMPLETED):
            # Let newly submitted worker threads register themselves in `active`.
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                with lock:
                    if all(p in active for p in futures.values()):
                        break
                time.sleep(0.001)

            with lock:
                next_finish = min(active.values()) if active else clock[0]
            if timeout is None or clock[0] + timeout >= next_finish:
                clock[0] = max(clock[0], next_finish)
                with lock:
                    finished_paths = {p for p, end in active.items() if end <= clock[0]}
                    for p in finished_paths:
                        active.pop(p)
                        events.append(('end', clock[0], p))
                done = {f for f, p in futures.items() if p in finished_paths}
                for f in done:
                    f.result()
                return done, set(futures) - done

            clock[0] += timeout
            return set(), set(futures)

        cpu_counter = [0]

        def cpu_fn():
            busy = telemetry_fn(clock[0], len(active))[0]
            total = cpu_counter[0] * 1000
            idle = int(round(cpu_counter[0] * 1000 * (1.0 - busy)))
            cpu_counter[0] += 1
            return total, idle

        def psi_fn():
            return telemetry_fn(clock[0], len(active))[1]

        def mem_fn():
            return telemetry_fn(clock[0], len(active))[2]

        failures = pshrink.run_adaptive(
            paths,
            worker_fn,
            max_workers=max_workers,
            mem_per_job=mem_per_job,
            ramp_interval=15.0,
            sample_window=5.0,
            poll_interval=2.0,
            clock_fn=clock_fn,
            cpu_fn=cpu_fn,
            psi_fn=psi_fn,
            mem_fn=mem_fn,
            wait_fn=wait_fn,
        )
        return failures, max_concurrent[0], events

    def test_ramps_up_with_headroom_and_respects_max_workers(self):
        gib = 1024 ** 3
        failures, peak, events = self._run_sim(
            ['1.mkv', '2.mkv', '3.mkv', '4.mkv', '5.mkv'],
            max_workers=3,
            mem_per_job=2 * gib,
            telemetry_fn=lambda t, active: (0.25 * active, 1.0, 32 * gib),
            job_duration=100.0,
        )
        self.assertEqual(failures, 0)
        self.assertEqual(peak, 3)
        starts = [(t, p) for kind, t, p, *_ in events if kind == 'start']
        self.assertEqual(starts[:3], [(0.0, '1.mkv'), (15.0, '2.mkv'), (30.0, '3.mkv')])

    def test_100_percent_cpu_runs_sequentially_without_deadlock(self):
        gib = 1024 ** 3
        failures, peak, _ = self._run_sim(
            ['a.mkv', 'fail.mkv', 'c.mkv'],
            max_workers=4,
            mem_per_job=2 * gib,
            telemetry_fn=lambda t, active: (1.0, 20.0, 32 * gib),
            job_duration=20.0,
        )
        self.assertEqual(failures, 1)
        self.assertEqual(peak, 1)

    def test_psi_and_memory_guards_hold_back_extra_jobs(self):
        gib = 1024 ** 3
        # PSI spike blocks scale-up despite low CPU.
        failures, peak, _ = self._run_sim(
            ['a.mkv', 'b.mkv'],
            max_workers=2,
            mem_per_job=2 * gib,
            telemetry_fn=lambda t, active: (0.2, 20.0, 32 * gib),
            job_duration=30.0,
        )
        self.assertEqual(failures, 0)
        self.assertEqual(peak, 1)

        # Low MemAvailable blocks scale-up for slow/4K jobs needing 3 GiB + 2 GiB reserve.
        failures, peak, _ = self._run_sim(
            ['a.mkv', 'b.mkv'],
            max_workers=2,
            mem_per_job=3 * gib,
            telemetry_fn=lambda t, active: (0.2, 0.0, 4 * gib),
            job_duration=30.0,
        )
        self.assertEqual(failures, 0)
        self.assertEqual(peak, 1)


class PoolsAndNiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='parallel-test-', dir='/tmp/opencode')
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.bin = self.directory / 'bin'
        self.bin.mkdir()
        self.make_exe('ffprobe', """
import json, os, sys
path = sys.argv[-1]
height = 2160 if '4k' in os.path.basename(path) else 1080
print(json.dumps({
    'format': {'duration': '10'},
    'streams': [{'codec_type': 'video', 'width': height * 16 // 9, 'height': height}],
}))
""")
        self.make_exe('nice', """
import json, os, sys
with open('nice_calls.jsonl', 'a') as f:
    f.write(json.dumps(sys.argv[1:]) + '\\n')
os.execvp(sys.argv[3], sys.argv[3:])
""")
        self.make_exe('ffmpeg', """
import json, os, sys, time
with open('commands.jsonl', 'a') as f:
    f.write(json.dumps(sys.argv[1:]) + '\\n')
if '-progress' in sys.argv:
    for i in range(1, 3):
        print('out_time_us=' + str(i * 4000000))
        print('speed=2.0x')
        print('progress=continue', flush=True)
        time.sleep(float(os.environ.get('TEST_DELAY', '0.05')))
    print('progress=end', flush=True)
with open(sys.argv[-2], 'w') as f:
    f.write('x')
""")
        self.make_exe('ffpb', "import json, sys; open('commands.jsonl', 'a').write(json.dumps(sys.argv[1:]) + '\\n'); open(sys.argv[-2], 'w').write('x')")
        for name in ('a.mkv', 'b.mkv', 'c_4k.mkv'):
            (self.directory / name).write_text('input' * 100)
        self.env = dict(os.environ, PATH=str(self.bin) + ':' + os.environ['PATH'], TERM='xterm')

    def make_exe(self, name, body):
        path = self.bin / name
        path.write_text(f'#!{sys.executable}\n' + body.lstrip())
        path.chmod(0o755)

    def test_choose_x265_pools(self):
        with patch.object(pshrink, 'ARGS', pshrink.parse_args(['--parallel', 'a.mkv', 'b.mkv']), create=True):
            cfg_1080 = {'vertical': 0, 'streams': [{'codec_type': 'video', 'width': 1920, 'height': 1080}]}
            cfg_4k = {'vertical': 0, 'streams': [{'codec_type': 'video', 'width': 3840, 'height': 2160}]}
            self.assertIsNone(pshrink.choose_x265_pools(cfg_1080, 'a.mkv', 1, 16))
            self.assertEqual(pshrink.choose_x265_pools(cfg_1080, 'a.mkv', 2, 16), 4)
            self.assertEqual(pshrink.choose_x265_pools(cfg_4k, 'c_4k.mkv', 2, 16), 6)
            self.assertEqual(pshrink.choose_x265_pools(cfg_4k, 'c_4k.mkv', 2, 3), 3)

        with patch.object(pshrink, 'ARGS', pshrink.parse_args(['--parallel', '3', 'a.mkv', 'b.mkv']), create=True):
            cfg = {'vertical': 0, 'streams': []}
            self.assertEqual(pshrink.choose_x265_pools(cfg, 'a.mkv', 2, 22), 7)
            self.assertEqual(pshrink.choose_x265_pools(cfg, 'a.mkv', 2, 4), 2)

        with patch.object(pshrink, 'ARGS', pshrink.parse_args(['--parallel', '--script', 'a.mkv', 'b.mkv']), create=True):
            cfg = {'vertical': 0, 'streams': []}
            self.assertIsNone(pshrink.choose_x265_pools(cfg, 'a.mkv', 2, 16))

    def test_opus_side_surround_streams_use_supported_layout(self):
        streams = [
            {'index': 0, 'codec_type': 'video'},
            {'index': 1, 'codec_type': 'audio', 'channel_layout': '5.1(side)'},
            {'index': 2, 'codec_type': 'audio', 'channel_layout': 'stereo'},
            {'index': 3, 'codec_type': 'audio', 'channel_layout': '5.1(side)'},
        ]
        self.assertEqual(
            pshrink.opus_channel_layout_options(streams, dropped=[1]),
            ['-filter:a:1', 'channelmap=channel_layout=5.1'],
        )
        self.assertEqual(pshrink.opus_channel_layout_options(streams, stereo=True), [])

    def test_default_mkv_reencodes_mov_text_subtitles(self):
        path = self.directory / 'mov-text.mkv'
        path.write_text('input')
        info = {
            'format': {'duration': '10'},
            'streams': [
                {'index': 0, 'codec_type': 'video', 'codec_name': 'h264',
                 'width': 1280, 'height': 720},
                {'index': 1, 'codec_type': 'subtitle', 'codec_name': 'mov_text'},
                {'index': 2, 'codec_type': 'subtitle', 'codec_name': 'ass'},
            ],
        }
        args = pshrink.parse_args([str(path)])
        output = io.StringIO()
        with patch.object(pshrink, 'ARGS', args, create=True), \
                patch.object(pshrink, 'run_ffmpeg', return_value=False) as run_ffmpeg, \
                contextlib.redirect_stdout(output):
            self.assertFalse(pshrink.shrink(str(path), stream_info=info))

        opts = run_ffmpeg.call_args.args[0]
        self.assertEqual(opts[opts.index('-c:s:0') + 1], 'srt')
        self.assertNotIn('-c:s:1', opts)
        self.assertEqual(
            pshrink.subtitle_codec_options(info['streams'], [], convert_text=True),
            ['-c:s:0', 'srt', '-c:s:1', 'srt'],
        )
        self.assertEqual(
            pshrink.subtitle_codec_options(info['streams'], [], convert_mov_text=False),
            [],
        )

    def test_shrink_adds_channelmap_for_opus_side_surround_audio(self):
        path = self.directory / 'surround.mkv'
        path.write_text('input')
        info = {
            'format': {'duration': '10'},
            'streams': [
                {'index': 0, 'codec_type': 'video', 'codec_name': 'h264',
                 'width': 1920, 'height': 1080},
                {'index': 1, 'codec_type': 'audio', 'codec_name': 'ac3',
                 'bit_rate': '384000', 'channels': 6, 'channel_layout': '5.1(side)'},
            ],
        }
        args = pshrink.parse_args([str(path)])
        output = io.StringIO()
        with patch.object(pshrink, 'ARGS', args, create=True), \
                patch.object(pshrink, 'run_ffmpeg', return_value=False) as run_ffmpeg, \
                contextlib.redirect_stdout(output):
            self.assertFalse(pshrink.shrink(str(path), stream_info=info))

        opts = run_ffmpeg.call_args.args[0]
        self.assertIn('-filter:a:0', opts)
        self.assertEqual(opts[opts.index('-filter:a:0') + 1], 'channelmap=channel_layout=5.1')

    def test_auto_parallel_uses_nice_and_pools_in_pipe_mode(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), '--parallel', 'a.mkv', 'c_4k.mkv'],
            cwd=self.directory, env=self.env, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        nice_calls = [json.loads(line) for line in (self.directory / 'nice_calls.jsonl').read_text().splitlines()]
        self.assertEqual(len(nice_calls), 2)
        self.assertTrue(all(call[:2] == ['-n', '10'] for call in nice_calls))

        commands = [json.loads(line) for line in (self.directory / 'commands.jsonl').read_text().splitlines()]
        self.assertEqual(len(commands), 2)
        by_input = {cmd[cmd.index('-i') + 1]: cmd for cmd in commands}
        self.assertEqual(by_input['a.mkv'][by_input['a.mkv'].index('-x265-params') + 1], 'pools=4')
        self.assertEqual(by_input['c_4k.mkv'][by_input['c_4k.mkv'].index('-x265-params') + 1], 'pools=4')
        self.assertEqual(
            by_input['a.mkv'][by_input['a.mkv'].index('-vf') + 1],
            'pad=ceil(iw/2)*2:ceil(ih/2)*2',
        )
        self.assertIn('force_divisible_by=2', by_input['c_4k.mkv'][by_input['c_4k.mkv'].index('-vf') + 1])

    def test_auto_parallel_engages_automatically_for_multiple_files(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), 'a.mkv', 'c_4k.mkv'],
            cwd=self.directory, env=self.env, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        nice_calls = [json.loads(line) for line in (self.directory / 'nice_calls.jsonl').read_text().splitlines()]
        self.assertEqual(len(nice_calls), 2)
        self.assertTrue(all(call[:2] == ['-n', '10'] for call in nice_calls))

        commands = [json.loads(line) for line in (self.directory / 'commands.jsonl').read_text().splitlines()]
        self.assertEqual(len(commands), 2)
        by_input = {cmd[cmd.index('-i') + 1]: cmd for cmd in commands}
        self.assertEqual(by_input['a.mkv'][by_input['a.mkv'].index('-x265-params') + 1], 'pools=4')
        self.assertEqual(by_input['c_4k.mkv'][by_input['c_4k.mkv'].index('-x265-params') + 1], 'pools=4')

    def test_fixed_parallel_does_not_use_nice(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), '--parallel', '2', 'a.mkv', 'b.mkv'],
            cwd=self.directory, env=self.env, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.directory / 'nice_calls.jsonl').exists())
        commands = [json.loads(line) for line in (self.directory / 'commands.jsonl').read_text().splitlines()]
        self.assertEqual(len(commands), 2)
        self.assertTrue(all('-x265-params' in cmd for cmd in commands))

    def test_auto_parallel_tty_board_and_interrupt(self):
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 100, 0, 0))
        process = subprocess.Popen(
            [sys.executable, str(SCRIPT), '--parallel', 'a.mkv', 'b.mkv'],
            cwd=self.directory, env=dict(self.env, TEST_DELAY='10'),
            stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
        )
        os.close(slave)
        output = bytearray()
        deadline = time.monotonic() + 10
        signaled = False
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
                if b'2.000x' in output and not signaled:
                    os.killpg(process.pid, signal.SIGINT)
                    signaled = True
            else:
                self.fail('auto-parallel subprocess hung')
            process.wait(timeout=2)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            os.close(master)

        self.assertIn(b'Ctrl+C', bytes(output))
        self.assertIn(b'\033[1A\033[2K', bytes(output))
        self.assertRegex(bytes(output), rb'adaptive .*cpu .*mem ')
        # Job #1 launched immediately while job #2 was still held back during the 15s settling window.
        commands = [json.loads(line) for line in (self.directory / 'commands.jsonl').read_text().splitlines()]
        self.assertEqual(len(commands), 1)


class PauseResumeTests(unittest.TestCase):
    def test_hysteresis_thresholds(self):
        gib = 1024 ** 3
        self.assertIsNone(pshrink.overload_reason(0.79, 14.9, 2 * gib))
        self.assertEqual(pshrink.overload_reason(0.80, 0.0, 10 * gib), 'cpu')
        self.assertEqual(pshrink.overload_reason(0.50, 15.0, 10 * gib), 'psi')
        self.assertEqual(pshrink.overload_reason(0.50, 0.0, 2 * gib - 1), 'mem')

        self.assertFalse(pshrink.can_resume_paused(0.70, 0.0, 10 * gib, 2 * gib))
        self.assertFalse(pshrink.can_resume_paused(0.50, 10.0, 10 * gib, 2 * gib))
        self.assertFalse(pshrink.can_resume_paused(0.50, 5.0, 4 * gib - 1, 2 * gib))
        self.assertTrue(pshrink.can_resume_paused(0.69, 9.9, 4 * gib, 2 * gib))

    def test_controller_sigstop_and_sigcont_real_processes(self):
        board = pshrink.StatusBoard(False, 2)
        board.start('a.mkv', 1)
        board.start('b.mkv', 2)
        controller = pshrink.ActiveJobController(board=board)
        p1 = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        p2 = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        try:
            controller.register('a.mkv', p1)
            controller.register('b.mkv', p2)
            self.assertEqual(controller.pause_newest('cpu'), 'b.mkv')
            self.assertEqual(controller.counts(), (1, 1))
            self.assertTrue(board.rows['b.mkv']['paused'])
            # A single running job may also be paused when the system is overloaded.
            self.assertEqual(controller.pause_newest('cpu'), 'a.mkv')
            self.assertEqual(controller.counts(), (0, 2))

            # Verify p2 is actually stopped in /proc/<pid>/stat ('T').
            deadline = time.monotonic() + 2.0
            state = None
            while time.monotonic() < deadline:
                stat = Path(f'/proc/{p2.pid}/stat').read_text()
                state = stat[stat.rindex(')') + 2:].split()[0]
                if state == 'T':
                    break
                time.sleep(0.01)
            self.assertEqual(state, 'T')

            self.assertEqual(controller.resume_oldest(), 'b.mkv')
            self.assertEqual(controller.counts(), (1, 1))
            self.assertFalse(board.rows['b.mkv']['paused'])
            self.assertTrue(board.rows['a.mkv']['paused'])
        finally:
            controller.resume_all()
            for proc in (p1, p2):
                proc.terminate()
                proc.wait(timeout=2)

    def test_adaptive_pauses_under_overload_and_resumes_on_headroom(self):
        gib = 1024 ** 3
        clock = [0.0]
        lock = threading.Lock()
        remaining = {}
        last_tick = [0.0]
        events = []

        class FakeProc:
            def __init__(self, path):
                self.path = path
                self.paused = False

            def send_signal(self, sig):
                with lock:
                    if sig == signal.SIGSTOP:
                        self.paused = True
                        events.append(('pause', clock[0], self.path))
                    elif sig == signal.SIGCONT:
                        self.paused = False
                        events.append(('resume', clock[0], self.path))

        controller = pshrink.ActiveJobController()

        def advance_work(new_t):
            dt = new_t - last_tick[0]
            if dt > 0:
                for p, (rem, proc) in list(remaining.items()):
                    if not proc.paused:
                        remaining[p] = (max(0.0, rem - dt), proc)
            last_tick[0] = new_t

        def worker_fn(path, number):
            proc = FakeProc(path)
            with lock:
                remaining[path] = (100.0, proc)
                events.append(('start', clock[0], path))
            controller.register(path, proc)
            try:
                while True:
                    with lock:
                        if path not in remaining or remaining[path][0] <= 0.0:
                            break
                    time.sleep(0.001)
            finally:
                controller.unregister(path, proc)
            return True

        def wait_fn(futures, timeout=None, return_when=FIRST_COMPLETED):
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                with lock:
                    if all(p in remaining for p in futures.values()):
                        break
                time.sleep(0.001)

            with lock:
                running_rems = [rem for rem, proc in remaining.values() if not proc.paused]
                next_finish = clock[0] + min(running_rems) if running_rems else clock[0] + 1000.0
            if timeout is None or clock[0] + timeout >= next_finish:
                with lock:
                    advance_work(next_finish)
                    clock[0] = next_finish
                    finished = {p for p, (rem, _) in remaining.items() if rem <= 0.0}
                    for p in finished:
                        remaining.pop(p)
                        events.append(('end', clock[0], p))
                done = {f for f, p in futures.items() if p in finished}
                for f in done:
                    f.result()
                return done, set(futures) - done

            with lock:
                advance_work(clock[0] + timeout)
                clock[0] += timeout
            return set(), set(futures)

        cpu_counter = [0]

        def cpu_fn():
            t = clock[0]
            # Low load until t=25, sustained overload (>=90%) during [25, 45), drops at t>=45.
            if t < 25.0:
                busy = 0.30
            elif t < 45.0:
                busy = 0.95
            else:
                busy = 0.40
            total = cpu_counter[0] * 1000
            idle = int(round(cpu_counter[0] * 1000 * (1.0 - busy)))
            cpu_counter[0] += 1
            return total, idle

        failures = pshrink.run_adaptive(
            ['1.mkv', '2.mkv', '3.mkv'],
            worker_fn,
            max_workers=3,
            mem_per_job=2 * gib,
            ramp_interval=15.0,
            sample_window=5.0,
            pause_hold=10.0,
            poll_interval=2.0,
            clock_fn=lambda: clock[0],
            cpu_fn=cpu_fn,
            psi_fn=lambda: 1.0,
            mem_fn=lambda: 32 * gib,
            wait_fn=wait_fn,
            controller=controller,
        )
        self.assertEqual(failures, 0)
        self.assertIn(('pause', 40.0, '2.mkv'), events)
        self.assertIn(('resume', 55.0, '2.mkv'), events)
        # Job 3 only starts after paused job 2 is resumed and another settling window passes.
        start_3 = next(t for kind, t, p in events if kind == 'start' and p == '3.mkv')
        self.assertEqual(start_3, 70.0)

    def test_paused_job_waits_for_headroom_after_last_running_job_finishes(self):
        gib = 1024 ** 3
        clock = [0.0]
        lock = threading.Lock()
        remaining = {}
        last_tick = [0.0]
        events = []

        class FakeProc:
            def __init__(self, path):
                self.path = path
                self.paused = False

            def send_signal(self, sig):
                with lock:
                    if sig == signal.SIGSTOP:
                        self.paused = True
                        events.append(('pause', clock[0], self.path))
                    elif sig == signal.SIGCONT:
                        self.paused = False
                        events.append(('resume', clock[0], self.path))

        controller = pshrink.ActiveJobController()

        def advance_work(new_t):
            dt = new_t - last_tick[0]
            if dt > 0:
                for p, (rem, proc) in list(remaining.items()):
                    if not proc.paused:
                        remaining[p] = (max(0.0, rem - dt), proc)
            last_tick[0] = new_t

        def worker_fn(path, number):
            proc = FakeProc(path)
            with lock:
                remaining[path] = (50.0 if path == '1.mkv' else 60.0, proc)
            controller.register(path, proc)
            try:
                while True:
                    with lock:
                        if path not in remaining or remaining[path][0] <= 0.0:
                            break
                    time.sleep(0.001)
            finally:
                controller.unregister(path, proc)
            return True

        def wait_fn(futures, timeout=None, return_when=FIRST_COMPLETED):
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                with lock:
                    if all(p in remaining for p in futures.values()):
                        break
                time.sleep(0.001)
            with lock:
                running_rems = [rem for rem, proc in remaining.values() if not proc.paused]
                next_finish = clock[0] + min(running_rems) if running_rems else clock[0] + 1000.0
            if timeout is None or clock[0] + timeout >= next_finish:
                with lock:
                    advance_work(next_finish)
                    clock[0] = next_finish
                    finished = {p for p, (rem, _) in remaining.items() if rem <= 0.0}
                    for p in finished:
                        remaining.pop(p)
                done = {f for f, p in futures.items() if p in finished}
                for f in done:
                    f.result()
                return done, set(futures) - done
            with lock:
                advance_work(clock[0] + timeout)
                clock[0] += timeout
            return set(), set(futures)

        cpu_counter = [0]

        def cpu_fn():
            if clock[0] < 25.0:
                busy = 0.30
            elif clock[0] < 60.0:
                busy = 0.95
            else:
                busy = 0.40
            total = cpu_counter[0] * 1000
            idle = int(round(cpu_counter[0] * 1000 * (1.0 - busy)))
            cpu_counter[0] += 1
            return total, idle

        failures = pshrink.run_adaptive(
            ['1.mkv', '2.mkv'],
            worker_fn,
            max_workers=2,
            mem_per_job=2 * gib,
            ramp_interval=15.0,
            sample_window=5.0,
            pause_hold=10.0,
            poll_interval=2.0,
            clock_fn=lambda: clock[0],
            cpu_fn=cpu_fn,
            psi_fn=lambda: 20.0 if 25.0 <= clock[0] < 60.0 else 0.0,
            mem_fn=lambda: 32 * gib,
            wait_fn=wait_fn,
            controller=controller,
        )
        self.assertEqual(failures, 0)
        # Job 2 was paused at 40.0 and job 1 finished at 50.0, but job 2 is not resumed
        # until the load drops below the resume thresholds again.
        self.assertEqual(events[0], ('pause', 40.0, '2.mkv'))
        self.assertNotIn(('resume', 50.0, '2.mkv'), events)
        resumes = [t for kind, t, path in events if kind == 'resume' and path == '2.mkv']
        self.assertEqual(len(resumes), 1)
        self.assertGreaterEqual(resumes[0], 60.0)

    def test_pauses_single_job_under_sustained_cpu_load(self):
        gib = 1024 ** 3
        clock = [0.0]
        lock = threading.Lock()
        remaining = {}
        last_tick = [0.0]
        events = []

        class FakeProc:
            def __init__(self, path):
                self.path = path
                self.paused = False

            def send_signal(self, sig):
                with lock:
                    if sig == signal.SIGSTOP:
                        self.paused = True
                        events.append(('pause', clock[0], self.path))
                    elif sig == signal.SIGCONT:
                        self.paused = False
                        events.append(('resume', clock[0], self.path))

        controller = pshrink.ActiveJobController()

        def advance_work(new_t):
            dt = new_t - last_tick[0]
            if dt > 0:
                for path, (rem, proc) in list(remaining.items()):
                    if not proc.paused:
                        remaining[path] = (max(0.0, rem - dt), proc)
            last_tick[0] = new_t

        def worker_fn(path, number):
            proc = FakeProc(path)
            with lock:
                remaining[path] = (50.0, proc)
            controller.register(path, proc)
            try:
                while True:
                    with lock:
                        if path not in remaining or remaining[path][0] <= 0.0:
                            break
                    time.sleep(0.001)
            finally:
                controller.unregister(path, proc)
            return True

        def wait_fn(futures, timeout=None, return_when=FIRST_COMPLETED):
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                with lock:
                    if all(p in remaining for p in futures.values()):
                        break
                time.sleep(0.001)
            with lock:
                running_rems = [rem for rem, proc in remaining.values() if not proc.paused]
                next_finish = clock[0] + min(running_rems) if running_rems else clock[0] + 1000.0
            if timeout is None or clock[0] + timeout >= next_finish:
                with lock:
                    advance_work(next_finish)
                    clock[0] = next_finish
                    finished = {p for p, (rem, _) in remaining.items() if rem <= 0.0}
                    for p in finished:
                        remaining.pop(p)
                done = {f for f, p in futures.items() if p in finished}
                for f in done:
                    f.result()
                return done, set(futures) - done
            with lock:
                advance_work(clock[0] + timeout)
                clock[0] += timeout
            return set(), set(futures)

        cpu_counter = [0]

        def cpu_fn():
            if clock[0] < 25.0:
                busy = 0.30
            elif clock[0] < 50.0:
                busy = 0.95
            else:
                busy = 0.40
            total = cpu_counter[0] * 1000
            idle = int(round(cpu_counter[0] * 1000 * (1.0 - busy)))
            cpu_counter[0] += 1
            return total, idle

        failures = pshrink.run_adaptive(
            ['1.mkv'],
            worker_fn,
            max_workers=1,
            mem_per_job=2 * gib,
            ramp_interval=15.0,
            sample_window=5.0,
            pause_hold=10.0,
            poll_interval=2.0,
            clock_fn=lambda: clock[0],
            cpu_fn=cpu_fn,
            psi_fn=lambda: 0.0,
            mem_fn=lambda: 32 * gib,
            wait_fn=wait_fn,
            controller=controller,
        )
        self.assertEqual(failures, 0)
        pauses = [t for kind, t, path in events if kind == 'pause' and path == '1.mkv']
        resumes = [t for kind, t, path in events if kind == 'resume' and path == '1.mkv']
        self.assertEqual(len(pauses), 1)
        self.assertEqual(len(resumes), 1)
        self.assertGreaterEqual(pauses[0], 25.0)
        self.assertGreater(resumes[0], pauses[0])


if __name__ == '__main__':
    unittest.main()
