"""Running engine scripts: one Python or Blender process per job, N at a time, each with its own log file."""
import concurrent.futures
import os
import subprocess
import sys
import time
from pathlib import Path

ENGINE = Path(__file__).resolve().parent / 'engine'
CITYNEXT = ENGINE / 'citynext'
OPENBUILD = ENGINE / 'openbuild'
PALMS = ENGINE / 'palms'
STREETLIB = ENGINE / 'streetlib'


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


def run(cmd, env, log, cwd=None, echo=True):
    """Run one command, streaming its output to the log (and to the console when echo is set). Returns the exit code."""
    log = Path(log)
    log.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    with log.open('w', encoding='utf-8', errors='replace') as stream:
        stream.write('$ ' + ' '.join(cmd) + '\n')
        stream.flush()
        proc = subprocess.Popen(cmd, cwd=cwd or env['CITYBUILD_WORKSPACE'], env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', bufsize=1)
        for line in proc.stdout:
            stream.write(line)
            if echo:
                print('  ' + line.rstrip(), flush=True)
        code = proc.wait()
        stream.write(f'\n[exit {code} after {time.time() - started:.1f} s]\n')
    return code


def run_many(jobs, env, workers, label):
    """jobs: list of (name, cmd, log). Runs them `workers` at a time; prints one line per finished job."""
    jobs = list(jobs)
    if not jobs:
        print(f'{label}: nothing to do')
        return {}
    workers = max(1, min(workers, len(jobs)))
    print(f'{label}: {len(jobs)} job(s), {workers} at a time', flush=True)
    results = {}
    started = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(run, cmd, env, log, None, False): (name, log) for name, cmd, log in jobs}
        for done, future in enumerate(concurrent.futures.as_completed(futures), 1):
            name, log = futures[future]
            code = future.result()
            results[name] = code
            state = 'ok' if code == 0 else f'FAILED (exit {code}, see {log})'
            print(f'  [{done}/{len(jobs)}] {name}: {state}  ({time.time() - started:.0f} s)', flush=True)
    failed = [n for n, c in results.items() if c]
    print(f'{label}: {len(results) - len(failed)} ok, {len(failed)} failed', flush=True)
    return results
