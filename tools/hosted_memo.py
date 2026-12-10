"""An invitation-only web runner for one anonymously archived memo."""

import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import secrets
from tempfile import mkdtemp
from threading import Lock, Thread
from time import monotonic, sleep
from urllib.parse import parse_qs, urlencode, urlsplit

from investmentideas import core, pipeline, preflight
from investmentideas.costs import cost_summary
from investmentideas.sec_http import sec_contact_scope
from tools.public_memos import ArchiveError, ArchiveUnavailable, BRANCH, REPOSITORY, publish_completed_memo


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
.approval{margin-top:1rem}a{color:#174a3a}
</style>
<h1>Request a research memo</h1>
<p>OpenRouter bills your account. The reviewed memo, report and Excel model go into the
public archive without your name, account details or the source of the request.</p>
<form>
<label for="ticker">Stock ticker</label>
<input type="text" id="ticker" placeholder="MSFT" maxlength="15" autocapitalize="characters" required>
<label class="approval"><input type="checkbox" required id="approve">
I authorize up to $__BUDGET__ in OpenRouter charges and agree to public posting of the research.</label>
<button type="submit" disabled>Continue to OpenRouter</button>
</form>
<p id="status" role="status"></p>
<a id="memo" hidden>View the archived research on GitHub</a>
<details id="costs" hidden><summary id="cost-total"></summary><ul id="cost-stages"></ul></details>
<script>
const form=document.querySelector('form'),button=form.querySelector('button'),status=document.querySelector('#status');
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
  button.disabled=!['ready','pending'].includes(data.status);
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
  if(data.status==='pending'||data.status==='running')setTimeout(refresh,3000);
}
function refresh(){poll().catch(()=>{status.textContent='Waiting for the worker. Reload to check again.';});}
form.addEventListener('submit',async event=>{
  event.preventDefault();button.disabled=true;
  try{
    const data=await fetch('/start',{method:'POST',headers,body:JSON.stringify({
      ticker:ticker.value,approved:document.querySelector('#approve').checked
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


def _research(ticker, key, budget, directory):
    return pipeline.run(ticker, key, budget=budget, directory=directory, profile='balanced', memo=True)


def create_server(*, address, origin, invitation, budget, directory, sec_contact, app_token,
                  exchange=_exchange, key_check=preflight.check_key, research=_research,
                  publish=publish_completed_memo):
    """Keep the authorization and provider key in memory. One invitation starts one job."""
    parsed = urlsplit(origin)
    if parsed.scheme != 'https' or not parsed.netloc or origin != 'https://' + parsed.netloc or parsed.username:
        raise ValueError('Set the worker origin to its HTTPS origin.')
    if not re.fullmatch(r'[A-Za-z0-9_-]{32,}', invitation):
        raise ValueError('Use a randomly generated private invitation.')
    if not math.isfinite(budget) or not 1 <= budget <= 100 or budget != round(budget, 2):
        raise ValueError('Set a budget from $1 to $100 in dollars and cents.')
    if not sec_contact or not re.fullmatch(r'ghs_[A-Za-z0-9_]+', app_token):
        raise ValueError('Set the service SEC contact and repository archive credential.')
    preflight.check_contact(sec_contact, {})
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = Lock()
    state = {'status': 'ready', 'message': 'Enter a stock ticker to get started.'}
    pending = {}

    def finish(status, message, **values):
        with lock:
            state.update(status=status, message=message, **values)

    def remember_costs(folder):
        if folder is None:
            return
        try:
            path = Path(folder) / 'usage.json'
            with path.open('rb') as stream:
                ledger = json.loads(stream.read(5_000_000))
            summary = cost_summary(ledger)
        except (OSError, TypeError, ValueError):
            return
        with lock:
            state['costs'] = {'totals': summary['totals'], 'by_stage': summary['by_stage'],
                              'by_model': summary['by_model']}

    def work(ticker, code, verifier):
        try:
            key = exchange(code, verifier)
            remaining = key_check(key).get('limit_remaining')
            if remaining is None or not 0 < remaining <= budget:
                finish('stopped', 'OpenRouter did not confirm a spending limit for this request.')
                return
            with sec_contact_scope(sec_contact):
                folder = research(ticker, key, remaining, mkdtemp(prefix='memo-', dir=directory))
            remember_costs(folder)
            try:
                path = publish(folder, ticker, app_token, private_values=(key, sec_contact, invitation))
            except ArchiveUnavailable:
                finish('running', 'Research generated. Retrying the GitHub archive.')
                sleep(2)
                path = publish(folder, ticker, app_token, private_values=(key, sec_contact, invitation))
            url = f'https://github.com/{REPOSITORY}/tree/{BRANCH}/{path}'
            finish('complete', 'Your research is ready and archived.', url=url)
        except ArchiveError as exc:
            finish('stopped', str(exc))
        except core.BudgetExceeded as exc:
            remember_costs(getattr(exc, 'folder', None))
            initial = re.search(r'allowance is below the \$([\d,.]+) known-context', str(exc))
            if initial:
                finish('stopped', f'This memo needs at least ${initial.group(1)} of allowance to start. Nothing was charged.')
            else:
                finish('stopped', 'The next step exceeds the approved allowance. Finished work is saved.')
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            remember_costs(getattr(exc, 'folder', None))
            finish('stopped', 'The run stopped. OpenRouter records any calls that were made.')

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
                return self.respond(200, PAGE.replace('__BUDGET__', f'{budget:.2f}'), html=True)
            if url.path == '/status' and self.authorized():
                with lock:
                    snapshot = dict(state)
                return self.respond(200, snapshot)
            if url.path.startswith('/oauth/'):
                nonce = url.path.removeprefix('/oauth/')
                try:
                    code = parse_qs(url.query, max_num_fields=8).get('code', [''])[0]
                except ValueError:
                    return self.respond(400, {'message': 'Invalid OpenRouter callback.'})
                with lock:
                    if (state['status'] != 'pending' or not pending
                            or not secrets.compare_digest(nonce.encode(), pending['nonce'].encode())
                            or monotonic() > pending['expires']):
                        return self.respond(403, {'message': 'This authorization link has expired.'})
                    ticker, verifier = pending['ticker'], pending['verifier']
                    pending.clear()
                    if not code or len(code) > 4096:
                        state.update(status='ready', message='OpenRouter authorization did not complete.')
                        return self.respond(303, location='/')
                    state.update(status='running', message='Preparing the memo. You can close this tab and return.')
                Thread(target=work, args=(ticker, code, verifier), daemon=True).start()
                return self.respond(303, location='/')
            return self.respond(403, {'message': 'Open your private invitation link.'})

        def do_POST(self):
            if (self.path != '/start' or not self.authorized()
                    or self.headers.get('Origin') != origin):
                return self.respond(403, {'message': 'Open your private invitation link.'})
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
                if state['status'] in ('running', 'complete', 'stopped'):
                    return self.respond(409, {'message': 'This invitation already started a request.'})
                nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
                pending.update(nonce=nonce, verifier=verifier, ticker=ticker, expires=monotonic() + 600)
                state.update(status='pending', message='Waiting for OpenRouter authorization.')
            digest = hashlib.sha256(verifier.encode()).digest()
            challenge = base64.urlsafe_b64encode(digest).decode().rstrip('=')
            query = urlencode({'callback_url': f'{origin}/oauth/{nonce}', 'limit': budget,
                               'code_challenge': challenge, 'code_challenge_method': 'S256'})
            return self.respond(200, {'url': 'https://openrouter.ai/auth?' + query})

    return ThreadingHTTPServer(address, Handler)


if __name__ == '__main__':
    with create_server(
        address=(os.environ.get('MEMO_BIND', '127.0.0.1'), int(os.environ.get('PORT', '3000'))),
        origin=os.environ['MEMO_ORIGIN'], invitation=os.environ['MEMO_INVITATION'],
        budget=float(os.environ.get('MEMO_BUDGET', '10')),
        directory=os.environ.get('MEMO_OUTPUT', 'research-output/public-web'),
        sec_contact=os.environ['SEC_CONTACT_EMAIL'], app_token=os.environ['MEMO_ARCHIVE_TOKEN'],
    ) as server:
        server.serve_forever()
