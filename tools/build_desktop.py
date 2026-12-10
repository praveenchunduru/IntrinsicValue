"""Build and smoke-test the downloadable, local IntrinsicValue launcher."""

import argparse
from contextlib import closing
import hashlib
import http.client
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from urllib.request import urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PYTHON_RELEASE = '20261208'
PYTHON_VERSION = '3.13.18'
RUNTIMES = {
    'aarch64-apple-darwin': '84822e190b61355cb221ae0f376a29e386f0017e908876914c6bc0a15886b45a',
    'x86_64-apple-darwin': '6680a3d717b40d522eb4b5bc3ee564b12d78e1b9dfb4a04630d8f158640aa1d0',
    'x86_64-pc-windows-msvc': '6d098792842b513c60c6e96f087257553cc705b9e06e8d7a200e10021eaf1c05',
}
MAC = '''#!/bin/bash
set -e
cd -- "$(dirname -- "$0")/app"
case "$(uname -m)" in
    arm64) python=../runtime/aarch64-apple-darwin/python/bin/python3 ;;
    x86_64) python=../runtime/x86_64-apple-darwin/python/bin/python3 ;;
    *) echo 'This download needs an Apple silicon or Intel Mac.' >&2; exit 1 ;;
esac
exec "$python" -E -s -m intrinsicvalue --port 0 --output "$HOME/IntrinsicValue/research-output"
'''
WINDOWS = r'''@echo off
setlocal
cd /d "%~dp0app" || exit /b 1
"%~dp0runtime\x86_64-pc-windows-msvc\python\python.exe" -E -s -m intrinsicvalue --port 0 --output "%USERPROFILE%\IntrinsicValue\research-output"
if errorlevel 1 pause
'''


def install_runtime(target, root):
    filename = f'cpython-{PYTHON_VERSION}%2B{PYTHON_RELEASE}-{target}-install_only_stripped.tar.gz'
    url = f'https://github.com/astral-sh/python-build-standalone/releases/download/{PYTHON_RELEASE}/{filename}'
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / 'python.tar.gz'
        with urlopen(url, timeout=60) as response, archive.open('wb') as out:
            shutil.copyfileobj(response, out)
        with archive.open('rb') as downloaded:
            digest = hashlib.file_digest(downloaded, 'sha256').hexdigest()
        if digest != RUNTIMES[target]:
            raise ValueError(f'The downloaded Python checksum did not match for {target}.')
        destination = root / 'runtime' / target
        destination.mkdir(parents=True)
        with tarfile.open(archive) as packed:
            packed.extractall(destination, filter='data')


def build(platform, output):
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / 'IntrinsicValue'
        for name in ('intrinsicvalue', 'investmentideas'):
            package = folder / 'app' / name
            package.mkdir(parents=True)
            for source in (ROOT / name).glob('*.py'):
                shutil.copyfile(source, package / source.name)
        shutil.copyfile(ROOT / 'investmentideas' / 'company_tickers.json',
                        folder / 'app' / 'investmentideas' / 'company_tickers.json')
        shutil.copyfile(ROOT / 'LICENSE', folder / 'LICENSE')
        if platform == 'mac':
            install_runtime('aarch64-apple-darwin', folder)
            install_runtime('x86_64-apple-darwin', folder)
            launcher = folder / 'Start IntrinsicValue.command'
            launcher.write_text(MAC, encoding='utf-8', newline='\n')
            launcher.chmod(0o755)
            base, fmt = 'IntrinsicValue-Mac', 'gztar'
        else:
            install_runtime('x86_64-pc-windows-msvc', folder)
            launcher = folder / 'Start IntrinsicValue.cmd'
            launcher.write_text(WINDOWS, encoding='utf-8', newline='\r\n')
            base, fmt = 'IntrinsicValue-Windows', 'zip'
        (folder / 'Start Here.txt').write_text(
            f'''Start a research memo

1. Extract the download. Open the IntrinsicValue folder and double-click
   {launcher.name}. Your browser opens. Keep the launcher window open.
   If the browser stays closed, copy the full address from the launcher window
   into your browser and press Enter.
2. Enter a stock ticker such as MSFT and your email for SEC filings.
3. Paste your OpenRouter API key, approve up to $10, and click Start research.
   Download the memo and Excel model from the browser when the run finishes.

Need an OpenRouter key? Sign in and add credits:
https://openrouter.ai/settings/credits
Then choose Create API Key and copy it:
https://openrouter.ai/settings/keys

The app runs on your computer. It sends your key directly to OpenRouter,
and your own OpenRouter account pays for the run.
Research files are saved under IntrinsicValue/research-output in your home folder.
''', encoding='utf-8')
        return shutil.make_archive(str(output.resolve() / base), fmt, tmp, folder.name)


def smoke(archive):
    with tempfile.TemporaryDirectory(prefix='IntrinsicValue smoke ') as tmp:
        folder = Path(tmp) / 'IntrinsicValue'
        if os.name == 'nt':
            with zipfile.ZipFile(archive) as packed:
                packed.extractall(tmp)
            launcher = folder / 'Start IntrinsicValue.cmd'
            command = ['cmd.exe', '/d', '/c', 'call', str(launcher)]
        else:
            with tarfile.open(archive) as packed:
                packed.extractall(tmp, filter='data')
            launcher = folder / 'Start IntrinsicValue.command'
            command = [str(launcher)]
        home = Path(tmp) / 'home'
        home.mkdir()
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), INTRINSICVALUE_NO_BROWSER='1')
        env.pop('OPENROUTER_API_KEY', None)
        with (Path(tmp) / 'launch.log').open('w+', encoding='utf-8') as log:
            proc = subprocess.Popen(command, cwd=tmp, env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    log.seek(0)
                    result = log.read()
                    match = re.search(r'http://127\.0\.0\.1:(\d+)/#token=([\w-]+)', result)
                    if match:
                        with closing(http.client.HTTPConnection('127.0.0.1', int(match[1]), timeout=5)) as connection:
                            connection.request('GET', '/')
                            response = connection.getresponse()
                            page = response.read()
                            if (response.status != 200 or b'Create API Key' not in page
                                    or b'I authorize up to $' not in page or b'>10.00</span>' not in page):
                                raise RuntimeError('The launcher did not serve the key and $10 approval form.')
                        if not (home / 'IntrinsicValue' / 'research-output').is_dir():
                            raise RuntimeError('The launcher did not create the research output folder.')
                        return
                    if proc.poll() is not None:
                        raise RuntimeError(f'The launcher exited before serving the form.\n{result}')
                    time.sleep(0.1)
                raise RuntimeError(f'The launcher did not serve the form within 30 seconds.\n{result}')
            finally:
                if proc.poll() is None:
                    if os.name == 'nt':
                        subprocess.run(['taskkill', '/F', '/T', '/PID', str(proc.pid)], capture_output=True)
                    else:
                        proc.terminate()
                proc.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    assemble = commands.add_parser('build')
    assemble.add_argument('platform', choices=('mac', 'windows'))
    assemble.add_argument('--output', type=Path, default=Path('dist'))
    verify = commands.add_parser('smoke')
    verify.add_argument('archive', type=Path)
    args = parser.parse_args()
    if args.command == 'build':
        print(build(args.platform, args.output))
    else:
        smoke(args.archive)
        print('The packaged launcher served the local research form without a model call.')


if __name__ == '__main__':
    main()
