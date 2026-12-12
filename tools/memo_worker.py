"""One isolated research attempt for the invitation server. No OAuth or publishing here."""
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from investmentideas import core
from investmentideas.sec_http import sec_contact_scope


class WorkerExited(RuntimeError):
    """The interpreter exited without reporting an outcome."""


def run_attempt(ticker, key, budget, directory, *, contact, resume=None):
    # A new interpreter reads the installed worker code on each retry. Never
    # expose a credential through argv, environment, log output or a temp file.
    env = {k: v for k, v in os.environ.items() if k in {
        'PATH', 'HOME', 'USER', 'LANG', 'LC_ALL', 'TMPDIR', 'TMP', 'TEMP', 'SystemRoot',
        'SSL_CERT_FILE', 'SSL_CERT_DIR', 'HTTPS_PROXY', 'NO_PROXY', 'XDG_RUNTIME_DIR',
        'LD_LIBRARY_PATH', 'CHROME_BIN', 'CHROME_PATH'}}
    data = dict(ticker=ticker, key=key, budget=budget, directory=str(Path(directory).resolve()),
                contact=contact, resume=resume)
    result = subprocess.run([sys.executable, '-m', 'tools.memo_worker'],
                            cwd=Path(__file__).resolve().parents[1], env=env,
                            input=json.dumps(data).encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise WorkerExited()
    if result.stdout.startswith(b'budget:'):
        amount = result.stdout[7:].decode('ascii', errors='ignore')
        minimum = f'allowance is below the ${amount} known-context' if re.fullmatch(r'[0-9.,]+', amount) else ''
        raise core.BudgetExceeded(minimum)
    if not re.fullmatch(rb'full-[a-f0-9]{16}', result.stdout):
        raise RuntimeError('Research stopped.')
    name = result.stdout.decode('ascii')
    if resume and name != resume:
        raise RuntimeError('Run identity changed.')
    return Path(directory) / ticker / name


def main():
    from tools.hosted_memo import _research
    try:
        with redirect_stdout(sys.stderr):
            args = json.load(sys.stdin)
            with sec_contact_scope(args.pop('contact')):
                folder = _research(**args)
        result = Path(folder).name
    except core.BudgetExceeded as exc:
        initial = re.search(r'allowance is below the \$([\d,.]+) known-context', str(exc))
        result = 'budget:' + (initial.group(1) if initial else '')
    except Exception:
        # A handled failure needs diagnosis. Do not retry it as a process crash.
        result = 'stopped'
    sys.stdout.write(result)


if __name__ == '__main__':
    main()
