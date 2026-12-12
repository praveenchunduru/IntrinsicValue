"""An invitation-only web runner for one anonymously archived memo."""

import base64
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import secrets
from threading import Lock, Thread, Timer
from time import monotonic, sleep
from urllib.parse import parse_qs, urlencode, urlsplit

from investmentideas import core, pipeline, preflight
from investmentideas.costs import cost_summary
from investmentideas.runs import find_run_folder, saved_ledger
from investmentideas.sec_http import sec_contact_scope
from tools import memo_worker
from tools.public_memos import (ArchiveError, ArchiveUnavailable, BRANCH, OPENROUTER_KEY_PATTERN, REPOSITORY,
                               check_archive_access, publish_completed_memo, reviewed_bundle)


PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Request a research memo · IntrinsicValue</title>
<style>
body{margin:10vh auto;padding:0 1.2rem;max-width:32rem;font:1rem/1.6 system-ui,sans-serif;color:#192b27;background:#f7faf8}
h1{font-size:2rem;line-height:1.2}label,button{display:block}input,button{font:inherit}
input[type=text],button{width:100%;box-sizing:border-box;padding:.65rem;border:1px solid #55746b;border-radius:.35rem}
button{background:#163f32;color:white;margin-top:1.4rem;cursor:pointer}button:disabled{opacity:.55}
.approval{margin-top:1rem}a{color:#174a3a}[hidden]{display:none}
</style>
<h1>Request a research memo</h1>
<p>OpenRouter bills your account. The reviewed memo, report and Excel model go into the
public archive without your name, account details or the source of the request.</p>
<form>
<label for="ticker">Stock ticker</label>
<input type="text" id="ticker" placeholder="MSFT" maxlength="15" autocapitalize="characters" required>
<label class="approval"><input type="checkbox" required id="approve">
I authorize up to $__BUDGET__ in OpenRouter charges and agree to public posting of the research.</label>
<p>Sign in to OpenRouter and <a href="https://openrouter.ai/settings/credits" target="_blank" rel="noreferrer">add credits</a> if needed. Keep the one-day expiry. No key to copy. If research pauses, the connection can stay in memory for up to one hour to finish this request.</p>
<button type="submit" disabled>Continue to OpenRouter</button>
</form>
<p id="status" role="status"></p>
<a id="memo" hidden>View the archived research on GitHub</a>
<button id="continue" type="button" hidden>Continue saved research</button>
<button id="archive" type="button" hidden>Retry GitHub archive</button>
<details id="costs" hidden><summary id="cost-total"></summary><ul id="cost-stages"></ul></details>
<script>
const form=document.querySelector('form'),button=form.querySelector('button'),status=document.querySelector('#status');
const resume=document.querySelector('#continue');
const archive=document.querySelector('#archive');
const ticker=document.querySelector('#ticker');
const suggested=new URLSearchParams(location.search).get('ticker');
if(suggested && /^[A-Za-z0-9][A-Za-z0-9.-]{0,14}$/.test(suggested))ticker.value=suggested.toUpperCase();
let token=location.hash.slice(1);
if(token){sessionStorage.setItem('memo-invitation',token);history.replaceState(null,'','/');}
token=token||sessionStorage.getItem('memo-invitation');
const headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'};
async function poll(){
  const reply=await fetch('/status',{headers});const data=await reply.json();
  status.textContent=data.message;
  resume.hidden=!data.can_continue;
  form.hidden=data.status!=='ready'&&(!data.resume_ticker||data.can_continue);
  if(data.resume_ticker){
    ticker.value=data.resume_ticker;ticker.readOnly=true;
    button.textContent='Reconnect OpenRouter for '+ticker.value+' · up to $'+data.remaining.toFixed(2);
    document.querySelector('.approval').hidden=true;
    document.querySelector('#approve').required=false;
    status.textContent+=data.can_continue?' Continue '+ticker.value+' with the existing OpenRouter connection.':
      ' The temporary connection ended. Reconnect for the remaining amount only.';
    button.dataset.resume='1';
    status.textContent+=' Up to $'+data.remaining.toFixed(2)+' remains after earlier charges and holds. Resuming keeps the original limit.';
  }
  button.disabled=data.status!=='ready'&&!data.resume_ticker;
  archive.hidden=data.status!=='archive_pending';
  if(data.url){const link=document.querySelector('#memo');link.href=data.url;link.hidden=false;}
  if(data.costs){
    const usd=value=>'$'+value.toFixed(2);
    const totals=data.costs.totals;
    document.querySelector('#cost-total').textContent=
      `${totals.request_count} model calls · ${usd(totals.known_usage_cost_usd)} reported · ${usd(totals.retained_estimates_usd)} held`;
    const items=data.costs.by_stage.map(stage=>{
      const item=document.createElement('li');
      item.textContent=`${stage.stage.replaceAll('_',' ')} · ${stage.request_count} calls · ${usd(stage.known_usage_cost_usd)} reported · ${usd(stage.retained_estimates_usd)} held`;
      return item;
    });
    document.querySelector('#cost-stages').replaceChildren(...items);
    document.querySelector('#costs').hidden=false;
  }
  if(['pending','running','archiving'].includes(data.status))setTimeout(refresh,3000);
}
function refresh(){poll().catch(()=>{status.textContent='Waiting for the worker. Reload to check again.';});}
resume.addEventListener('click',async()=>{
  resume.disabled=true;
  try{await fetch('/continue',{method:'POST',headers});await poll();}
  catch{status.textContent='Reload to check the saved run.';}
  finally{resume.disabled=false;}
});
archive.addEventListener('click',async()=>{
  archive.disabled=true;
  try{await fetch('/archive',{method:'POST',headers});await poll();}
  catch{status.textContent='Could not reach the archive worker. Try again.';}
  finally{archive.disabled=false;}
});
form.addEventListener('submit',async event=>{
  event.preventDefault();button.disabled=true;
  try{
    const data=await fetch(button.dataset.resume?'/resume':'/start',{method:'POST',headers,body:JSON.stringify({
      ticker:ticker.value,approved:button.dataset.resume==='1'||document.querySelector('#approve').checked
    })});
    const reply=await data.json();
    if(data.ok){location.assign(reply.url);return;}
    status.textContent=reply.message;
  }catch{status.textContent='Could not reach the worker. Try again.';}
  button.disabled=false;
});
refresh();
</script>
</html>"""


def _exchange(code, verifier):
    result = core.request_json('https://openrouter.ai/api/v1/auth/keys', payload={
        'code': code, 'code_verifier': verifier, 'code_challenge_method': 'S256',
    }, timeout=30)
    return preflight.check_key_format(result.get('key'))


def _has_short_expiry(value):
    if not isinstance(value, str):
        return False
    try:
        expires = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return False
    now = datetime.now(timezone.utc)
    # Allow for a small clock difference between the worker and OpenRouter.
    return expires.tzinfo is not None and now < expires <= now + timedelta(days=1, minutes=1)


def _research(ticker, key, budget, directory, *, resume=None):
    if resume:
        return pipeline.run(ticker, key, budget=budget, directory=directory, profile='balanced', memo=True, resume=resume)
    return pipeline.run(ticker, key, budget=budget, directory=directory, profile='balanced', memo=True)


def create_server(*, address, origin, invitation, budget, directory, sec_contact, app_token,
                  exchange=_exchange, key_check=preflight.check_key, research=None,
                  publish=publish_completed_memo, archive_check=check_archive_access):
    """Persist the invitation's job status while holding provider credentials only in memory."""
    parsed = urlsplit(origin)
    if parsed.scheme != 'https' or not parsed.netloc or origin != 'https://' + parsed.netloc or parsed.username:
        raise ValueError('Set the worker origin to its HTTPS origin.')
    if not re.fullmatch(r'[A-Za-z0-9_-]{32,}', invitation):
        raise ValueError('Use a randomly generated private invitation.')
    if not math.isfinite(budget) or not 1 <= budget <= 100 or budget != round(budget, 2):
        raise ValueError('Set a budget from $1 to $100 in dollars and cents.')
    if not sec_contact or (not callable(app_token) and not re.fullmatch(r'ghs_[A-Za-z0-9_]+', app_token or '')):
        raise ValueError('Set the service SEC contact and repository archive credential.')
    preflight.check_contact(sec_contact, {})
    directory = Path(directory)
    invitation_dir = directory / ('invitation-' + hashlib.sha256(invitation.encode()).hexdigest())
    invitation_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    receipt = invitation_dir / 'job.json'
    job_dir = invitation_dir / 'research'
    lock = Lock()
    state = {'status': 'ready', 'message': 'Enter a stock ticker to get started.'}
    pending = {}
    worker = None
    closing = False
    # Only this invitation's server may retain a paused credential. Never add
    # these fields to the receipt, job snapshot, logs or a child environment.
    paused = {}

    def forget():
        timer = paused.get('timer')
        paused.clear()
        if timer:
            timer.cancel()

    def retain(key, expires, retry):
        def expire():
            with lock:
                if paused.get('timer') is timer:
                    forget()
        until = datetime.fromisoformat(expires.replace('Z', '+00:00'))
        seconds = min(3600, (until - datetime.now(timezone.utc)).total_seconds())
        if seconds <= 0 or closing:
            return
        forget()
        timer = Timer(seconds, expire)
        timer.daemon = True
        paused.update(key=key, retry=retry, deadline=monotonic() + seconds, timer=timer)
        timer.start()

    def connected(retry):
        return bool(retry and paused.get('retry') == retry and monotonic() < paused['deadline'])

    def token():
        try:
            value = app_token() if callable(app_token) else app_token
        except OSError:
            raise ArchiveUnavailable('The GitHub archive credential is unavailable.') from None
        if not isinstance(value, str) or not re.fullmatch(r'ghs_[A-Za-z0-9_]+', value):
            raise ArchiveUnavailable('The GitHub archive credential is unavailable.')
        return value

    def update_job(status, message, **values):
        updated = dict(state, status=status, message=message, **values)
        core.save(receipt, updated)
        state.update(updated)

    def finish(status, message, **values):
        with lock:
            update_job(status, message, **values)

    def locate(ticker, folder=None):
        if folder is None:
            folder = job_dir if (job_dir / 'state.json').is_file() else find_run_folder(job_dir, ticker, 0)
        if folder is not None:
            resolved = Path(folder).resolve()
            if resolved.is_relative_to(job_dir.resolve()):
                return resolved

    def remember_costs(ticker, folder=None):
        folder = locate(ticker, folder)
        if folder is None:
            return
        try:
            summary = cost_summary(saved_ledger(folder))
        except (OSError, ValueError, ArithmeticError, RecursionError):
            return
        state['costs'] = {'totals': summary['totals'], 'by_stage': summary['by_stage'], 'by_model': summary['by_model']}

    def resumable(ticker):
        # A new key cannot replenish the original allowance. Require a real
        # unfinished named run and its checkpoint, never reconstruct spend
        # from a potentially out-of-date usage export.
        folder = locate(ticker)
        if (state.get('budget_blocked') or folder is None or not re.fullmatch(r'full-[a-f0-9]{16}', folder.name)
                or folder != job_dir.resolve() / ticker / folder.name
                or not (folder / 'run-identity.json').is_file() or not state.get('can_recover_archive')):
            return None
        try:
            saved = json.loads((folder / 'state.json').read_text(encoding='utf-8'))
            if (saved['ticker'] != ticker or saved['complete'] is not False
                    or saved.get('artifact_integrity_blocked') or not isinstance(saved['ledger'], list)):
                return None
            cost_summary(saved['ledger'])
            spent = sum((Decimal(str(row['charged_or_reserved_usd'])) for row in saved['ledger']), Decimal(0))
            cap = min(Decimal(str(state['allowance'])), Decimal(str(budget)))
            left = (cap - spent).quantize(Decimal('0.01'), rounding=ROUND_DOWN)
            if left <= 0 or spent < 0 or left > cap:
                return None
            return folder.name, float(spent), float(left)
        except (OSError, TypeError, KeyError, ValueError, ArithmeticError, RecursionError):
            return None

    def recover_archive(ticker):
        folder = locate(ticker)
        if folder is None:
            return None
        try:
            path, _ = reviewed_bundle(folder, ticker, private_values=(sec_contact, invitation))
        except (ArchiveError, OSError, RecursionError):
            return None
        return {'archive_path': path, 'folder': str(folder.relative_to(job_dir.resolve()))}

    def restore():
        if not receipt.exists():
            if job_dir.exists() or any(directory.glob('memo-*')):
                raise ValueError('This output directory already holds a job without an invitation receipt.')
            return
        try:
            saved = json.loads(receipt.read_text(encoding='utf-8'))
            if (saved['status'] not in ('running', 'archiving', 'archive_pending', 'complete', 'stopped')
                    or not re.fullmatch(r'[A-Z0-9][A-Z0-9-]{0,14}', saved['ticker'])):
                raise ValueError
            if saved['status'] in ('archiving', 'archive_pending') and not all(
                    isinstance(saved.get(name), str) and saved[name] for name in ('folder', 'archive_path')):
                raise ValueError
        except (KeyError, OSError, TypeError, ValueError):
            raise ValueError('The saved invitation receipt is unreadable. Preserve its run directory.') from None
        state.update(saved)
        remember_costs(saved['ticker'])
        if state['status'] == 'running':
            archive_files = recover_archive(saved['ticker']) if saved.get('can_recover_archive') is True else None
            if archive_files is None:
                update_job('stopped', 'The worker restarted during research. Saved work and any charges are kept.')
            else:
                update_job('archive_pending', 'The reviewed research is saved. Retry the GitHub archive.', **archive_files)
        elif state['status'] == 'archiving':
            update_job('archive_pending', 'The reviewed research is saved. Retry the GitHub archive.')

    def archive(ticker, folder, expected, private_values):
        try:
            if folder is None:
                raise ArchiveError('The saved reviewed files could not be found.')
            for attempt in range(2):
                try:
                    credential = token()
                    path, _ = reviewed_bundle(folder, ticker, private_values=(*private_values, credential))
                    if path != expected:
                        raise ArchiveError('The saved package differs from the one prepared for publication.')
                    path = publish(folder, ticker, credential, private_values=private_values)
                    if path != expected:
                        raise ArchiveUnavailable('GitHub did not confirm the expected archive path.')
                    finish('complete', 'Your research is ready and archived.',
                           url=f'https://github.com/{REPOSITORY}/tree/{BRANCH}/{path}')
                    return
                except ArchiveUnavailable:
                    if attempt == 0:
                        sleep(2)
            finish('archive_pending', 'The reviewed research is saved. Retry the GitHub archive.')
        except ArchiveError as exc:
            finish('stopped', str(exc))

    def start_worker(target, *args):
        nonlocal worker

        def guarded():
            try:
                target(*args)
            except Exception:
                # Never serialize a provider exception, key or traceback. A
                # failed write must not leave this process advertising progress.
                with lock:
                    status = 'archive_pending' if state['status'] == 'archiving' else 'stopped'
                    message = 'The worker stopped. Saved files and spending records are retained.'
                    try:
                        remember_costs(state['ticker'])
                        update_job(status, message)
                    except Exception:
                        state.update(status=status, message=message)
        thread = Thread(target=guarded)
        thread.start()
        worker = thread

    def work(ticker, code, verifier, retry, existing=None):
        folder = None
        charged_request = False
        try:
            archive_check(token())
            key = existing or exchange(code, verifier)
            # Only a process exit without an outcome can retry automatically,
            # once. Ordinary errors pause until a deliberate continuation.
            for attempt in range(2):
                limits = key_check(key)
                remaining = limits.get('limit_remaining')
                maximum = retry[2] if retry and not existing else min(budget, state.get('allowance', budget))
                if (not isinstance(remaining, (int, float)) or isinstance(remaining, bool)
                        or not 0 < remaining <= maximum):
                    finish('stopped', 'OpenRouter did not confirm a spending limit for this request.')
                    return
                if not _has_short_expiry(limits.get('expires_at')):
                    finish('stopped', 'OpenRouter did not confirm a key that expires within one day. No further calls were made.')
                    return
                if retry and (not OPENROUTER_KEY_PATTERN.fullmatch(key) or resumable(ticker) != retry):
                    finish('stopped', 'The saved run could not be verified. No further requests were made.')
                    return
                if OPENROUTER_KEY_PATTERN.fullmatch(key):
                    with lock:
                        update_job('running', state['message'], can_recover_archive=True,
                                   allowance=state['allowance'] if retry else remaining)
                if not retry:
                    job_dir.mkdir(mode=0o700)
                total = min(state['allowance'], budget, retry[1] + remaining) if retry else remaining
                options = {'resume': retry[0]} if retry else {}
                charged_request = True
                try:
                    if research is None:
                        result = memo_worker.run_attempt(ticker, key, total, job_dir, contact=sec_contact, **options)
                    else:
                        with sec_contact_scope(sec_contact):
                            result = research(ticker, key, total, job_dir, **options)
                    folder = locate(ticker, result)
                    break
                except memo_worker.WorkerExited:
                    with lock:
                        retry = resumable(ticker)
                        remember_costs(ticker)
                        totals = state.get('costs', {}).get('totals', {})
                        count = totals.get('request_count')
                        if (attempt or closing or not retry or not count
                                or totals['requests_with_known_usage_cost'] != count
                                or totals['request_statuses'] != {'complete': count}):
                            raise
                        update_job('running', 'Restarting research from the saved checkpoint.')
                    existing = key
            with lock:
                remember_costs(ticker, folder)
            if folder is None:
                raise ArchiveError('The saved reviewed files could not be found.')
            private_values = (key, sec_contact, invitation)
            path, _ = reviewed_bundle(folder, ticker, private_values=private_values)
            finish('archiving', 'Research reviewed. Publishing the archive.', archive_path=path,
                   folder=str(folder.relative_to(job_dir.resolve())))
            archive(ticker, folder, path, private_values)
        except ArchiveUnavailable:
            finish('stopped', 'The GitHub archive is unavailable. No model calls were made.')
        except ArchiveError as exc:
            finish('stopped', str(exc))
        except core.BudgetExceeded as exc:
            with lock:
                remember_costs(ticker, getattr(exc, 'folder', None))
            initial = re.search(r'allowance is below the \$([\d,.]+) known-context', str(exc))
            message = (f'This memo needs at least ${initial.group(1)} of allowance to start. Nothing was charged.'
                       if initial and not retry else 'The next step exceeds the approved allowance. Finished work is saved.')
            finish('stopped', message, budget_blocked=True)
        except Exception as exc:
            with lock:
                remember_costs(ticker, getattr(exc, 'folder', None))
                recovery = resumable(ticker) if charged_request else None
                if recovery:
                    retain(key, limits['expires_at'], recovery)
                message = ('Research paused. Saved work and charges are retained.' if charged_request else
                           'The request stopped before any model calls.')
                update_job('stopped', message)

    class Handler(BaseHTTPRequestHandler):
        # Never log callback codes, form fields or authorizing headers.
        def log_message(self, *args):
            return

        def setup(self):
            self.request.settimeout(10)
            super().setup()

        def respond(self, status, data=None, *, html=False, location=None):
            body = data.encode() if html else json.dumps(data).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'text/html; charset=utf-8' if html else 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; "
                             "style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            if location:
                self.send_header('Location', location)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            supplied = self.headers.get('Authorization', '').encode()
            return secrets.compare_digest(supplied, ('Bearer ' + invitation).encode())

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == '/':
                with lock:
                    displayed = min(budget, state.get('allowance', budget))
                return self.respond(200, PAGE.replace('__BUDGET__', f'{displayed:.2f}'), html=True)
            if url.path == '/status' and self.authorized():
                with lock:
                    if state['status'] == 'pending' and pending and monotonic() > pending['expires']:
                        state.update(status='stopped' if pending.get('retry') else 'ready',
                                     message='Authorization expired. Please approve again.')
                        pending.clear()
                    if state['status'] == 'running':
                        remember_costs(state['ticker'])
                    snapshot = {name: state[name] for name in ('status', 'message', 'url', 'costs') if name in state}
                    if state['status'] == 'stopped':
                        retry = resumable(state['ticker'])
                        if retry:
                            snapshot.update(resume_ticker=state['ticker'], remaining=retry[2],
                                            can_continue=connected(retry))
                return self.respond(200, snapshot)
            if url.path.startswith('/oauth/'):
                nonce = url.path.removeprefix('/oauth/')
                try:
                    code = parse_qs(url.query, max_num_fields=8).get('code', [''])[0]
                except ValueError:
                    return self.respond(400, {'message': 'Invalid OpenRouter callback.'})
                with lock:
                    if (closing or state['status'] != 'pending' or not pending
                            or not secrets.compare_digest(nonce.encode(), pending['nonce'].encode())
                            or monotonic() > pending['expires']):
                        return self.respond(403, {'message': 'This authorization link has expired.'})
                    ticker, verifier = pending['ticker'], pending['verifier']
                    retry = pending.get('retry')
                    pending.clear()
                    if not code or len(code) > 4096:
                        state.update(status='stopped' if retry else 'ready', message='OpenRouter authorization did not complete.')
                        return self.respond(303, location='/')
                    try:
                        update_job('running', 'Preparing the memo. You can close this tab and return.', ticker=ticker)
                    except OSError:
                        state.update(status='stopped' if retry else 'ready', message='The worker could not save this authorization.')
                        return self.respond(503, {'message': 'The worker could not save this authorization.'})
                    forget()
                    start_worker(work, ticker, code, verifier, retry)
                return self.respond(303, location='/')
            return self.respond(403, {'message': 'Open your private invitation link.'})

        def can_start(self, ticker):
            if self.path == '/resume':
                return state['status'] == 'stopped' and ticker == state.get('ticker') and resumable(ticker) is not None
            return state['status'] == 'ready' or (state['status'] == 'pending' and not pending.get('retry'))

        def do_POST(self):
            if (self.path not in ('/start', '/resume', '/archive', '/continue') or not self.authorized()
                    or self.headers.get('Origin') != origin):
                return self.respond(403, {'message': 'Open your private invitation link.'})
            if self.path == '/continue':
                if self.headers.get('Content-Length', '0') != '0':
                    return self.respond(400, {'message': 'Continuation accepts no changes to the request.'})
                with lock:
                    retry = resumable(state['ticker']) if state['status'] == 'stopped' else None
                    if closing or not connected(retry):
                        return self.respond(409, {'message': 'No connected run to continue.'})
                    update_job('running', 'Continuing the saved research under the original limit.')
                    key = paused['key']
                    forget()
                    start_worker(work, state['ticker'], None, None, retry, key)
                return self.respond(202, {'message': 'Continuing research.'})
            if self.path == '/archive':
                with lock:
                    if closing or state['status'] != 'archive_pending':
                        return self.respond(409, {'message': 'There is no finished package waiting for publication.'})
                    folder = locate(state['ticker'], job_dir / state['folder'])
                    update_job('archiving', 'Publishing the saved research package.')
                    start_worker(archive, state['ticker'], folder, state['archive_path'], (sec_contact, invitation))
                return self.respond(202, {'message': 'Publishing the saved research package.'})
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 1024:
                    raise ValueError
                data = json.loads(self.rfile.read(size))
                if (not isinstance(data, dict) or set(data) != {'ticker', 'approved'}
                        or data['approved'] is not True):
                    raise ValueError
            except (TimeoutError, ValueError, RecursionError):
                return self.respond(400, {'message': 'Enter a ticker and approve the spend and public archive.'})
            try:
                ticker = preflight.check_ticker(data['ticker'])
            except preflight.PreflightError as exc:
                return self.respond(400, {'message': str(exc)})
            with lock:
                if closing or not self.can_start(ticker):
                    return self.respond(409, {'message': 'This invitation already started a request.'})
            try:
                archive_check(token())
            except ArchiveError:
                return self.respond(503, {'message': 'The GitHub archive is unavailable. No model calls were made.'})
            with lock:
                if closing or not self.can_start(ticker):
                    return self.respond(409, {'message': 'This invitation already started a request.'})
                nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
                retry = resumable(ticker) if self.path == '/resume' else None
                if self.path == '/resume' and not retry:
                    return self.respond(409, {'message': 'No verified run to resume.'})
                pending.update(retry=retry, nonce=nonce, verifier=verifier, ticker=ticker, expires=monotonic() + 600)
                state.update(status='pending', message='Waiting for OpenRouter authorization.')
            digest = hashlib.sha256(verifier.encode()).digest()
            challenge = base64.urlsafe_b64encode(digest).decode().rstrip('=')
            query = urlencode({'callback_url': f'{origin}/oauth/{nonce}', 'limit': retry[2] if retry else budget, 'expiration': '1-day',
                               'code_challenge': challenge, 'code_challenge_method': 'S256'})
            return self.respond(200, {'url': 'https://openrouter.ai/auth?' + query})

    class WorkerServer(ThreadingHTTPServer):
        def __init__(self):
            self.ownership = ExitStack()
            try:
                self.ownership.enter_context(pipeline._lock(invitation_dir))
                restore()
                super().__init__(address, Handler)
            except BaseException:
                self.ownership.close()
                raise

        def server_close(self):
            nonlocal closing
            with lock:
                closing = True
                forget()
            try:
                super().server_close()
                if worker is not None:
                    worker.join()
            finally:
                self.ownership.close()

    return WorkerServer()


if __name__ == '__main__':
    token_file = os.environ.get('MEMO_ARCHIVE_TOKEN_FILE')
    with create_server(
        address=(os.environ.get('MEMO_BIND', '127.0.0.1'), int(os.environ.get('PORT', '3000'))),
        origin=os.environ['MEMO_ORIGIN'], invitation=os.environ['MEMO_INVITATION'],
        budget=float(os.environ.get('MEMO_BUDGET', '10')),
        directory=os.environ.get('MEMO_OUTPUT', 'research-output/public-web'),
        sec_contact=os.environ['SEC_CONTACT_EMAIL'],
        app_token=(lambda: Path(token_file).read_text(encoding='utf-8').strip()) if token_file else os.environ['MEMO_ARCHIVE_TOKEN'],
    ) as server:
        server.serve_forever()
