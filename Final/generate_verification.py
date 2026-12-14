"""Run the final project verification and write VERIFICATION.txt.
Run with the project's Python environment: python generate_verification.py
Exit codes: 0 = automated checks passed; 1 = failure; 2 = incomplete/skipped.
"""
from pathlib import Path
import os
import sys
import subprocess
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
import importlib.util
import traceback

ROOT = Path(__file__).resolve().parent
NOTEBOOK = ROOT / 'SVM_CancerDetection_Final_Project.ipynb'
REPORT = ROOT / 'VERIFICATION.txt'
ENV = dict(os.environ, PYTHONIOENCODING='utf-8', MPLBACKEND='Agg', PYTHONUNBUFFERED='1')
ENV.pop('PYTHONOPTIMIZE', None)
results = []
lines = []


def log(message):
    print(message, flush=True)
    lines.append(str(message))


def record(name, status, detail=''):
    results.append((name, status))
    log(f'{name}: {status}' + (f' — {detail}' if detail else ''))


def run(args, timeout=300):
    return subprocess.run([sys.executable, *args], cwd=ROOT, env=ENV,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding='utf-8', errors='replace', timeout=timeout)


def guarded(name, function):
    try:
        function()
    except Exception:
        log(traceback.format_exc())
        record(name, 'FAIL')


def syntax():
    files = [ROOT / name for name in ('analysis_core.py', 'app.py', 'test_project.py', 'generate_verification.py')]
    for path in files:
        compile(path.read_bytes(), str(path), 'exec')
    record('Python syntax compilation', 'PASS', ', '.join(p.name for p in files))


def unit_tests():
    for test in ('test_data_and_filters', 'test_metrics', 'test_streamlit'):
        name = f'Unit test {test}'
        def check():
            # Structured unittest results avoid treating skipped tests as passes.
            code = ("import unittest, sys\n"
                    f"suite = unittest.defaultTestLoader.loadTestsFromName('test_project.ProjectTests.{test}')\n"
                    "r = unittest.TextTestRunner(verbosity=2).run(suite)\n"
                    "sys.exit(1 if not r.wasSuccessful() or r.testsRun != 1 else 2 if r.skipped else 0)\n")
            p = run(['-c', code])
            log(p.stdout.rstrip())
            record(name, {0:'PASS', 2:'SKIPPED'}.get(p.returncode, 'FAIL'))
        guarded(name, check)


def notebook():
    if not NOTEBOOK.is_file():
        record('Notebook fresh execution', 'FAIL', 'Notebook missing')
        record('Section 8 parity', 'SKIPPED', 'Notebook unavailable')
        return
    if any(importlib.util.find_spec(m) is None for m in ('nbformat', 'nbclient', 'ipykernel')):
        record('Notebook fresh execution', 'SKIPPED', 'Install requirements-notebook.txt')
        record('Section 8 parity', 'SKIPPED', 'Notebook not executed')
        return
    # Use a temporary kernel spec pointing to this exact interpreter; never alter the source notebook.
    with tempfile.TemporaryDirectory() as tmp:
        import json
        import nbformat
        from nbclient import NotebookClient
        from jupyter_client.kernelspec import KernelSpecManager
        spec = Path(tmp) / 'verification'
        spec.mkdir()
        (spec / 'kernel.json').write_text(json.dumps({'argv':[sys.executable, '-m', 'ipykernel_launcher', '-f', '{connection_file}'], 'display_name':'Verification', 'language':'python', 'env':{'MPLBACKEND':'Agg','PYTHONOPTIMIZE':'0'}}), encoding='utf-8')
        nb = nbformat.read(NOTEBOOK, as_version=4)
        for cell in nb.cells:
            if cell.cell_type == 'code':
                cell.outputs = []
                cell.execution_count = None
        try:
            from jupyter_client import KernelManager
            km = KernelManager(kernel_name='verification', kernel_spec_manager=KernelSpecManager(kernel_dirs=[tmp]))
            client = NotebookClient(nb, km=km, timeout=180, resources={'metadata':{'path':str(ROOT)}}, allow_errors=False)
            try:
                client.execute(cwd=str(ROOT))
            finally:
                if km.has_kernel:
                    km.shutdown_kernel(now=True)
        except Exception:
            log(traceback.format_exc())
            record('Notebook fresh execution', 'FAIL')
            record('Section 8 parity', 'SKIPPED', 'Notebook execution failed')
            return
        code_cells = [c for c in nb.cells if c.cell_type == 'code']
        record('Notebook fresh execution', 'PASS', f'{len(nb.cells)} cells, {len(code_cells)} code cells')
        output = '\n'.join(o.get('text','') for c in code_cells for o in c.outputs if o.output_type == 'stream')
        for name, marker in [('Section 6 reproducibility', 'PASS: reproducible split, predictions, metrics, training-only scaling and confusion matrix.'), ('Section 8 parity', 'PASS: application analysis matches notebook metrics, predictions and confusion matrix; filter counts verified.')]:
            record(name, 'PASS' if marker in output else 'FAIL', marker if marker in output else 'Expected verification message absent')
        log(output.strip())


def server():
    if importlib.util.find_spec('streamlit') is None:
        record('Streamlit live server', 'SKIPPED', 'Streamlit not installed')
        return
    import socket
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    with tempfile.TemporaryFile(mode='w+b') as output:
        p = subprocess.Popen([sys.executable, '-m', 'streamlit', 'run', 'app.py', '--server.headless=true', '--server.address=127.0.0.1', f'--server.port={port}', '--browser.gatherUsageStats=false'], cwd=ROOT, env=ENV, stdout=output, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline and p.poll() is None:
                try:
                    with urllib.request.urlopen(f'http://127.0.0.1:{port}/_stcore/health', timeout=2) as response:
                        if response.status == 200 and response.read().strip() == b'ok':
                            record('Streamlit live server', 'PASS', 'Local HTTP health endpoint responded; AppTest separately checks app execution')
                            return
                except OSError:
                    time.sleep(0.5)
            record('Streamlit live server', 'FAIL', 'Server did not become healthy')
        finally:
            if p.poll() is None:
                p.terminate()
                try: p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.kill(); p.wait()
            output.seek(0)
            log(output.read().decode('utf-8', errors='replace').strip())


def main():
    os.chdir(ROOT)
    log('BREAST CANCER FINAL PROJECT — VERIFICATION')
    log(f'UTC timestamp: {datetime.now(timezone.utc).isoformat()}')
    log(f'Python: {sys.version.split()[0]} | {sys.executable}')
    log(f'Project: {ROOT}')
    try:
        guarded('Python syntax compilation', syntax)
        unit_tests()
        guarded('Notebook fresh execution / parity', notebook)
        guarded('Streamlit live server', server)
    finally:
        log('\nMANUAL CHECKS (not performed by this script)')
        log('PENDING: Browser visual inspection of charts, labels and controls.')
        log('PENDING: Streamlit Cloud deployment and public URL verification, if required.')
        log('PENDING: Canvas submission and receipt confirmation.')
        log('\nAUTOMATED VERIFICATION SUMMARY')
        for name, status in results:
            log(f'{name}: {status}')
        totals = {s: sum(status == s for _, status in results) for s in ('PASS','FAIL','SKIPPED')}
        log(' | '.join(f'{s}: {n}' for s,n in totals.items()))
        overall = 'FAIL' if totals['FAIL'] else 'INCOMPLETE' if totals['SKIPPED'] else 'PASS'
        log(f'Overall automated status: {overall}')
        temp = REPORT.with_suffix('.txt.tmp')
        temp.write_text('\n'.join(lines)+'\n', encoding='utf-8')
        temp.replace(REPORT)
        print(f'Report saved: {REPORT}')
    return 1 if totals['FAIL'] else 2 if totals['SKIPPED'] else 0


if __name__ == '__main__':
    sys.exit(main())
