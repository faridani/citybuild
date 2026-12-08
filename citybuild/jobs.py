"""Running engine scripts: one Python or Blender process per job, N at a time, each with its own log file."""
import concurrent.futures
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ENGINE = Path(__file__).resolve().parent / 'engine'
CITYNEXT = ENGINE / 'citynext'
OPENBUILD = ENGINE / 'openbuild'
PALMS = ENGINE / 'palms'
STREETLIB = ENGINE / 'streetlib'
REGIONAL = ENGINE / 'regional'
INTERIORS = ENGINE / 'interiors'

# Set once by the CLI from --nice and --progress (or the CITYBUILD_NICE / CITYBUILD_PROGRESS environment variables).
NICE = int(os.environ.get('CITYBUILD_NICE') or 0)
PROGRESS = os.environ.get('CITYBUILD_PROGRESS') or None


def environment(ws, blender=None, device=None, threads=None, samples=None):
    env = dict(os.environ)
    env['CITYBUILD_WORKSPACE'] = str(ws)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    if blender:
        env['CITYBUILD_BLENDER'] = str(blender)
    if device:
        env['CITYBUILD_DEVICE'] = device
    if threads is not None:
        env['CITYBUILD_THREADS'] = str(threads)
    if samples is not None:
        env['CITYBUILD_SAMPLES'] = str(samples)
    return env


def python(script, *args):
    """Command line for an engine script run with this interpreter."""
    return [sys.executable, '-B', str(script), *map(str, args)]


def blender(exe, script, *args):
    """Command line for an engine script run inside Blender (background, factory settings)."""
    return [str(exe), '-b', '--factory-startup', '--python-exit-code', '1', '--python', str(script), '--', *map(str, args)]


def progress(line):
    """One human-readable progress line in the --progress file (for a status display or a banner), if one is set."""
    if not PROGRESS:
        return
    try:
        path = Path(PROGRESS)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_text(line + '\n', encoding='utf-8')
        os.replace(tmp, path)
    except OSError:
        pass


def _lower_priority():
    if NICE > 0:
        try:
            os.nice(NICE)
        except OSError:
            pass


# The processes this run started. Stopping the command (SIGTERM from `kill`, or Ctrl+C) ends them with it and starts no
# other job, so nothing outlives the command that started it. A job killed on its own is just a failed job.
LIVE = set()
STOPPING = threading.Event()


def stop(signum=None, frame=None):
    STOPPING.set()
    procs = list(LIVE)
    for proc in procs:
        try:
            proc.terminate()
        except OSError:
            pass
    for proc in procs:
        try:
            proc.wait(timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            pass
    if signum is not None:
        raise SystemExit(128 + signum)


def stop_on_sigterm():
    """SIGTERM stops this run's jobs with it (left alone when the launcher set the signal to be ignored)."""
    if signal.getsignal(signal.SIGTERM) == signal.SIG_DFL:
        signal.signal(signal.SIGTERM, stop)


def run(cmd, env, log, cwd=None, echo=True):
    """Run one command, streaming its output to the log (and to the console when echo is set). Returns the exit code."""
    if STOPPING.is_set():
        return 143
    log = Path(log)
    log.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    extra = {}
    if os.name == 'nt':
        if NICE > 0:
            extra['creationflags'] = subprocess.BELOW_NORMAL_PRIORITY_CLASS
    else:
        extra['preexec_fn'] = _lower_priority
    with log.open('w', encoding='utf-8', errors='replace') as stream:
        stream.write('$ ' + ' '.join(cmd) + '\n')
        stream.flush()
        proc = subprocess.Popen(cmd, cwd=cwd or env['CITYBUILD_WORKSPACE'], env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', bufsize=1, **extra)
        LIVE.add(proc)
        if STOPPING.is_set():
            proc.terminate()
        try:
            for line in proc.stdout:
                stream.write(line)
                if echo:
                    print('  ' + line.rstrip(), flush=True)
            code = proc.wait()
        except KeyboardInterrupt:
            stop()
            raise
        finally:
            LIVE.discard(proc)
        stream.write(f'\n[exit {code} after {time.time() - started:.1f} s]\n')
    return code


def run_many(jobs, env, workers, label, retries=0, on_done=None):
    """jobs: list of (name, cmd, log). Runs them `workers` at a time; prints one line per finished job.

    Failed jobs are run again up to `retries` times, after the first pass (network hiccups, a file two jobs raced for).
    on_done(name, code) is called as each job finishes (e.g. to write a done marker)."""
    jobs = list(jobs)
    if not jobs:
        print(f'{label}: nothing to do')
        progress(f'{label}: nothing to do')
        return {}
    results = {}
    started = time.time()
    total = len(jobs)
    pending = jobs
    for attempt in range(retries + 1):
        if attempt:
            print(f'{label}: retrying {len(pending)} failed job(s) (attempt {attempt + 1})', flush=True)
        n = max(1, min(workers, len(pending)))
        print(f'{label}: {len(pending)} job(s), {n} at a time', flush=True)
        progress(f'{label}: {sum(1 for c in results.values() if c == 0)} of {total} done')
        with concurrent.futures.ThreadPoolExecutor(max_workers=n) as pool:
            futures = {pool.submit(run, cmd, env, log, None, False): (name, cmd, log) for name, cmd, log in pending}
            try:
                for future in concurrent.futures.as_completed(futures):
                    name, cmd, log = futures[future]
                    code = future.result()
                    results[name] = code
                    if on_done:
                        on_done(name, code)
                    ok = sum(1 for c in results.values() if c == 0)
                    state = 'ok' if code == 0 else f'FAILED (exit {code}, see {log})'
                    print(f'  [{ok}/{total}] {name}: {state}  ({time.time() - started:.0f} s)', flush=True)
                    failed_now = sum(1 for c in results.values() if c)
                    progress(f'{label}: {ok} of {total} done' + (f', {failed_now} failed' if failed_now else ''))
            except KeyboardInterrupt:
                # Before the pool waits for its threads: they wait for their jobs.
                stop()
                raise
        pending = [j for j in jobs if results.get(j[0])]
        if not pending:
            break
    failed = [n for n, c in results.items() if c]
    print(f'{label}: {len(results) - len(failed)} ok, {len(failed)} failed', flush=True)
    progress(f'{label}: finished, {len(results) - len(failed)} ok' + (f', {len(failed)} failed' if failed else ''))
    return results
