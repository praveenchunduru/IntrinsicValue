"""Conditional shareholder paths for a dated operating-company valuation.

Use the quote and scenario weights from the model. Only analyst-supplied
per-share distributions and ex-dividend exits enter the shareholder account.
A missing exit can still leave a calculable sale price required at the hurdle.
"""
from __future__ import annotations

from calendar import monthrange
from copy import deepcopy
from datetime import date
import json
import math
import re

from . import memo_style as ms, owner_scenarios
from .owner_returns import expected_owner_return, owner_return


SCHEMA = """{"hurdle":<fraction>,"margin_of_safety":<fraction>,"alternative":"<competing use and basis>",
"probability_basis":"<explain the model weights>","paths":{"bear":{"dividends":[<ten annual amounts>],
"eps":{"5":<number>,"10":<number>},"exit_pe":{"5":<number>,"10":<number>},
"basis":"<payout and sale assumptions with evidence [S#]>"},"base":{<same fields>},"bull":{<same fields>}}}"""

WRITING = """Use only supported owner assumptions. State the competing investment behind the nominal
pre-tax hurdle and the reason for the safety margin. Retain the model weights, including zero-weight
stresses. Cite primary evidence [S#] in each basis. Explain sustainable dividends, dilution, earnings
and sale multiples for one share in the quote currency, five and ten years from the quote. A scalar
dividend means a flat annual payment, including an explicit zero for no dividend. A scalar exit_pe
applies to both horizons. For a directly supported ex-dividend sale use exit_price keyed by "5" and
"10" instead of eps and exit_pe. Never treat enterprise flows, buybacks or operating profit as owner
cash or EPS. Omit unsupported inputs. Python computes returns, alternative wealth and entry ceilings."""


class _Gap(ValueError):
    """A reader-facing reason for withholding an owner calculation."""


def _amount(x):
    return type(x) in (int, float) and math.isfinite(x) and x >= 0


def _context(plan, result):
    for record in (plan, result):
        if record.get('family', 'operating') != 'operating':
            raise _Gap('Owner paths here cover operating companies only.')
    if 'model' in result and not str(result['model']).startswith('unlevered-fcff-'):
        raise _Gap('The valuation does not use the operating-company model.')
    price = plan.get('market_price')
    if (not _amount(price) or price == 0 or not _amount(result.get('market_price'))
            or result['market_price'] != price):
        raise _Gap('The plan and valuation need the same positive quoted share price.')
    currency = plan.get('currency')
    if not isinstance(currency, str) or not re.fullmatch('[A-Z]{3}', currency) or result.get('currency') != currency:
        raise _Gap('The plan and valuation need the same quote currency.')
    try:
        quoted = date.fromisoformat(plan['input_dates']['market_price']['observed_at'][:10])
        valued = date.fromisoformat(plan['valuation_date'])
        if quoted > valued or valued != date.fromisoformat(result['valuation_date']):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise _Gap('A dated quote on or before the matching model date is required.') from None
    scenarios = plan.get('scenarios')
    if (not isinstance(scenarios, dict) or len(scenarios) < 2
            or not isinstance(result.get('scenarios'), dict) or scenarios.keys() != result['scenarios'].keys()):
        raise _Gap('The plan and valuation must have the same operating scenarios.')
    weights = {}
    for name, case in scenarios.items():
        p = case.get('probability')
        saved = result['scenarios'][name].get('probability')
        if (not re.fullmatch('[a-zA-Z0-9_.-]+', name) or not _amount(p) or p > 1
                or not _amount(saved) or p != saved):
            raise _Gap('Each operating scenario needs the same valid weight in both files.')
        weights[name] = p
    if not math.isclose(math.fsum(weights.values()), 1, abs_tol=1e-12, rel_tol=0):
        raise _Gap('Model weights must total one before computing shareholder returns.')
    return price, currency, quoted, valued, weights


def _passage(value, field, source_ids, require_source=False):
    if (not isinstance(value, str) or len(value.strip()) < 12 or len(value) > 1000
            or re.search(r'[\r\n<>]|\]\s*\(', value)):
        raise _Gap(f'Provide a short, single-line explanation for {field}.')
    refs = set(re.findall(r'\[(S\d+)\]', value))
    if source_ids is not None and ((require_source and not refs) or not refs.issubset(source_ids)):
        raise _Gap(f'Use registered evidence for {field}.')
    return value.strip()


def _dividends(path, name):
    values = path.get('dividends')
    if _amount(values):
        values = [values] * 10
    if not isinstance(values, list) or len(values) != 10 or not all(map(_amount, values)):
        raise _Gap(f'{name.title()} needs ten annual dividends or an explicit flat amount, including zero.')
    return values


def _exit(path, name, horizon):
    def pair(key):
        value = path.get(key)
        if key == 'exit_pe' and _amount(value):
            return value
        if isinstance(value, dict) and set(value) == {'5', '10'}:
            return value[horizon]
        return None

    fields = set(path) - {'basis', 'dividends'}
    if fields == {'exit_price'} and _amount(pair('exit_price')):
        return dict(exit_price=pair('exit_price'))
    eps, pe = pair('eps'), pair('exit_pe')
    if fields == {'eps', 'exit_pe'} and _amount(eps) and eps > 0 and _amount(pe) and pe > 0 and _amount(eps * pe):
        return dict(exit_price=eps * pe, eps=eps, exit_pe=pe)
    raise _Gap(f'{name.title()} needs supported sale prices or positive EPS and exit P/E for both horizons.')


def _required(price, dividends, hurdle):
    # Roll the purchase cost forward, crediting each payout on its anniversary.
    balance = price
    for payout in dividends:
        balance = balance * (1 + hurdle) - payout
    if not math.isfinite(balance):
        raise _Gap('The assumed payouts or hurdle exceed the supported numerical range.')
    return max(0., balance)


def _reprice(row, policy):
    def irr_at(price):
        if price > 0:
            return owner_return(price, row['dividends'], row['exit_price'], **policy)['irr']

    return dict(ceiling_irr=irr_at(row['entry_ceiling']), buffered_irr=irr_at(row['buffered_entry']))


def _render(owner, computed, repricing, intro, weights):
    money = ms.Style(owner['currency']).price
    pct = ms.stated
    hurdle, margin = pct(owner['hurdle']), pct(owner['margin_of_safety'])
    active = [name for name, weight in weights.items() if weight > 0]
    aggregate = 'Expected cash flows' if len(active) > 1 else active[0].title() + ' cash flows'
    lines = [intro, '', owner['alternative'], '', owner['probability_basis'], '',
             f'The entry ceiling discounts dividends and the ex-dividend sale at {hurdle}. '
             f'The buffered entry deducts {margin} once. The required sale is the minimum exit at the hurdle.',
             '', '| Years | Case | Weight | Total dividends | EPS × P/E | Sale | Required sale | IRR | Ceiling | Buffered entry |',
             '|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for horizon, mix in computed.items():
        total = mix['expected_cashflow_return']
        for name, row in mix['cases'].items():
            test = repricing[horizon][name]
            formula = (f"{ms.fixed(test['eps'], 2)} × {ms.fixed(test['exit_pe'], 2)}"
                       if 'eps' in test else 'Direct')
            lines.append(f"| {horizon} | {name.title()} | {pct(row['probability'])} | "
                         f"{money(math.fsum(row['dividends']))} | {formula} | {money(row['exit_price'])} | "
                         f"{money(test['required_exit'])} | {pct(row['irr'])} | {money(row['entry_ceiling'])} | "
                         f"{money(row['buffered_entry'])} |")
        has_dividends = any(any(mix['cases'][name]['dividends']) for name in active)
        proceeds = (f"Reinvesting dividends at {hurdle} produces " if has_dividends
                    else "With no dividends, the sale alone produces ")
        owner[horizon]['excerpt'] = (
            f"{aggregate} over {horizon} years to {owner[horizon]['sale_date']} yield an annual IRR of "
            f"{pct(total['irr'])} and a buffered entry of {money(total['buffered_entry'])}. "
            f"{proceeds}{money(total['reinvested_wealth'])} "
            f"against {money(total['alternative_wealth'])} in the alternative.")
    if len(active) == 1:
        lines += ['', 'Zero-weight paths are stress tests. Only the weighted case enters the calculation.']
    else:
        lines += ['', 'The aggregate IRR uses the weighted cash receipts.']
    for horizon in computed:
        lines += ['', owner[horizon]['excerpt']]
    if len(weights) > 1:
        lines += ['', 'These two-outcome tests mix the lowest and highest present values of receipts. '
                  'They include interim dividends and leave model probabilities unchanged.']
        for horizon, mix in computed.items():
            limits = owner_scenarios.hurdle_bounds(mix['cases'])
            def requirement(value):
                if value is None:
                    return 'is unreachable even with the higher payoff alone'
                if value == 0:
                    return 'is met even with the lower payoff alone'
                weight = pct(value)
                if 0 < value < .0001:
                    weight = 'under 0.01%'
                elif .9999 < value < 1:
                    weight = 'over 99.99%'
                elif value < .001 or .999 < value < 1:
                    weight = f'{value:.2%}'
                return f"requires {weight} in the higher payoff"
            lines += ['', f"Over {horizon} years ({limits['low']} to {limits['high']}), "
                      f"the return hurdle {requirement(limits['raw'])} and the buffered test "
                      f"{requirement(limits['buffered'])}."]
    for name, text in owner['path_basis'].items():
        lines += ['', f'**{name.title()}.** {text}']
    return '\n'.join(lines)


def build_owner_evidence(plan, result, inputs=None, *, source_ids=None):
    """Return a memo_standard owner record, calculations and the exact manuscript excerpts.

    Missing or contradictory inputs withhold the record. A complete payout
    schedule and hurdle permit a conditional break-even test even without EPS.
    No analyst inputs can replace the operating model's weights or quote.
    """
    intro, required = '', {}
    try:
        price, currency, quoted, valued, weights = _context(plan, result)
        money = ms.Style(currency).price
        intro = (f'One share cost {money(price)} on {quoted}. The model is dated {valued}. '
                 f'All amounts are nominal, pre-tax {currency} per share. Payments fall on quote anniversaries.')
        if not isinstance(inputs, dict) or not _amount(inputs.get('hurdle')):
            raise _Gap('An explicit owner hurdle, safety margin, dividend policy and sale assumptions are required.')
        paths, hurdle = inputs.get('paths'), inputs['hurdle']
        if not isinstance(paths, dict) or paths.keys() != weights.keys():
            raise _Gap('Provide a shareholder path for every operating scenario.')
        payouts = {name: _dividends(paths[name], name) for name in weights}
        basis = {name: _passage(paths[name].get('basis'), name + ' assumptions', source_ids, True)
                 for name in weights}
        alternative = _passage(inputs.get('alternative'), 'the competing investment', source_ids)
        targets = {str(n): {name: _required(price, values[:n], hurdle) for name, values in payouts.items()}
                   for n in (5, 10)}
        # Only expose a partial sensitivity if all values can be shown safely.
        threshold = [f'With the supplied dividends, these minimum sale prices would earn at least {ms.stated(hurdle)}.',
                     '', '| Case | Year 5 | Year 10 |', '|---|---:|---:|']
        for name in weights:
            threshold.append(f"| {name.title()} | {money(targets['5'][name])} | {money(targets['10'][name])} |")
        required = targets
        margin = inputs.get('margin_of_safety')
        if not _amount(margin) or margin >= 1:
            raise _Gap('Specify a safety margin from zero up to but excluding one.')
        policy = dict(hurdle=hurdle, margin_of_safety=margin)
        owner = dict(policy, currency=currency, market_price=price, quote_date=str(quoted), valuation_date=str(valued),
                     alternative=alternative, path_basis=basis, paths=deepcopy(paths),
                     probability_basis=_passage(inputs.get('probability_basis'), 'scenario weights', source_ids))
        computed, repricing = {}, {}
        for horizon, target in required.items():
            n = int(horizon)
            year = quoted.year + n
            sale = quoted.replace(year=year, day=min(quoted.day, monthrange(year, quoted.month)[1]))
            tests = {name: _exit(paths[name], name, horizon) for name in weights}
            scenarios = [dict(name=name, probability=p, dividends=payouts[name][:n], exit_price=tests[name]['exit_price'])
                         for name, p in weights.items()]
            mix = expected_owner_return(price, scenarios, **policy)
            for name, test in tests.items():
                test.update(required_exit=target[name], **_reprice(mix['cases'][name], policy))
                if 'eps' in test:
                    test['break_even_pe'] = target[name] / test['eps']
            total = mix['expected_cashflow_return']
            owner[horizon] = dict(scenarios=scenarios, sale_date=str(sale), irr=total['irr'],
                                  entry_ceiling=total['entry_ceiling'], buffered_entry=total['buffered_entry'],
                                  **_reprice(total, policy))
            computed[horizon], repricing[horizon] = mix, tests
        json.dumps((owner, computed, repricing), allow_nan=False)
        markdown = _render(owner, computed, repricing, intro, weights)
        return dict(status='computed', owner=owner, computed=computed, repricing=repricing, gaps=[], markdown=markdown)
    except (KeyError, AttributeError, ValueError, TypeError, ArithmeticError) as exc:
        reason = str(exc) if isinstance(exc, _Gap) else 'The owner inputs are malformed or outside the numerical range.'
        lines = [intro, '', f'Owner returns are unavailable. {reason}']
        if required:
            lines += ['', *threshold]
        return dict(status='incomplete', owner=None, computed={}, repricing={}, required_exit=required,
                    gaps=[reason], markdown='\n'.join(lines).strip())


_OBSERVATION = re.compile(r'(?:"([^"\r\n]+)"|“([^“”\r\n]+)”)\s*\[(S[1-9]\d*)\]')
_ECONOMICS = re.compile(
    r'\b(?:revenues?|sales|growth|volume|earnings|eps|income|profits?|margins?|cash|capital|'
    r'investments?|equity|roe|roic|shares?|repurchases?|buybacks?|dividends?|payouts?)\b', re.I)


def _verified_observation(match, catalog):
    """A measured fact must come from the specific primary document beside the quote."""
    from . import pipeline, risk_review
    quote = ' '.join((match[1] or match[2]).split())
    source = catalog.get(match[3], {})
    data = source.get('data')
    if (len(quote) < 30 or not _ECONOMICS.search(quote) or not risk_review._measured(quote)
            or not isinstance(data, dict) or not isinstance(data.get('excerpts'), list)
            or source.get('evidence_sha256') != pipeline._digest(data)):
        return False
    for item in data['excerpts']:
        text = item.get('text') if isinstance(item, dict) else item
        if isinstance(text, str) and quote in ' '.join(text.split()):
            return True
    return False


def basis_issues(record, primary, sources):
    """Keep unsupported illustrations calculable, with separate holds for fact and inference."""
    from .inputs import issuer_primary_ids
    primary = issuer_primary_ids(sources, primary, record.get('ticker'))
    catalog = {s['id']: s for s in sources if s.get('id') in primary}
    owner = record.get('owner')
    paths = owner.get('path_basis') if isinstance(owner, dict) else None
    items = list(paths.items()) if isinstance(paths, dict) else []
    model = record.get('owner_model')
    if isinstance(model, dict):
        items.append((None, model.get('basis')))
    for name, basis in items:
        label = 'buyer' if name is None else 'path/' + name
        basis = basis if isinstance(basis, str) else ''
        quotes = list(_OBSERVATION.finditer(basis))
        if not quotes or not all(_verified_observation(q, catalog) for q in quotes):
            yield label + ' evidence', (
                'Quote a measured financial observation of at least 30 characters in double quotes '
                'followed by [S#]. Match the cited primary excerpt and its checksum.')
        reason = re.sub(r'\[S\d+\]', '', _OBSERVATION.sub(' ', basis)).casefold()
        if name is None:
            # The source observation cannot supply the assumed buyer rates.
            rates = [float(n)/100 for n in re.findall(r'(?<![\d.-])(\d+(?:\.\d+)?)\s*(?:%|percent\b)', reason)]
            inputs = (model.get('buyer_growth'), model.get('buyer_roe'),
                      owner.get('hurdle') if isinstance(owner, dict) else None)
            linked = (re.search(r'\b(?:growth|grow\w*|extend\w*|expan\w*)\b', reason)
                      and re.search(r'\b(?:roe|equity)\b', reason)
                      and re.search(r'\b(?:hurdle|requir\w*|discount\w*)\b', reason)
                      and all(_amount(x) and any(math.isclose(x, rate, abs_tol=.00005) for rate in rates)
                              for x in inputs))
            request = 'Explain equity growth, incremental ROE and the required hurdle, including all three rates.'
        else:
            linked = (re.search(r'\b(?:payouts?|dividends?|cash|distributions?)\b', reason)
                      and re.search(r'\b(?:eps|earnings|multiple|exit|resale|sale|recovery|p/e)\b', reason))
            request = 'Explain the assumed dividends and sale proceeds for this owner path.'
        if not linked or len(set(re.findall(r'[^\W\d_]+', reason))) < 7:
            yield label + ' rationale', request + ' Use at least seven distinct words outside the quotation.'


def hold_prices(text):
    """Keep the cash and resale evidence. Withhold buy thresholds in ungraded copies."""
    lines, columns = [], []
    for line in text.split('\n'):
        if not line.startswith('|'):
            columns = []
        else:
            cells = line.split('|')
            if not columns:
                columns = [i for i, cell in enumerate(cells)
                           if re.fullmatch(r'ceiling|buffered (?:price|entry)|hurdle price|entry(?: after .+)?'
                                           r'|(?:entry|buy|purchase|reopen|review|revisit|reconsider|reconsideration) (?:price|ceiling|threshold|level|trigger)'
                                           r'|(?:buy|sell|purchase|enter|reopen|review|revisit|reconsider|accumulate) (?:at(?: or below)?|below|under|near|around|above|up to)',
                                           cell.strip(' *_'), re.I)]
            elif not line.startswith('|---'):
                for i in columns:
                    if i < len(cells):
                        cells[i] = ' Withheld '
                line = '|'.join(cells)
        line = re.sub(r' and a buffered (?:entry|price) of [^\n]+?\.(?= |$)', '.', line)
        line = re.sub(r' The buffered price is [^\n]+?\.(?= |$)', '', line)
        lines.append(line)
    return '\n'.join(lines)


def verify_table(body, record, primary, plan=None, result=None, timely=None, legacy=None):
    """Reprice and render the full shareholder exhibit, including every zero-weight path."""
    try:
        owner = record['owner']
        if owner.get('ticker', record['ticker']) != record['ticker']:
            return False
        for basis in owner['path_basis'].values():
            if not primary.intersection(re.findall(r'\[(S\d+)\]', basis)):
                return False
        if plan is None and result is None:
            plan = result = dict(market_price=owner['market_price'], currency=owner['currency'],
                                 valuation_date=owner['valuation_date'],
                                 input_dates=dict(market_price=dict(observed_at=owner['quote_date'])),
                                 scenarios={s['name']: dict(probability=s['probability'])
                                            for s in owner['5']['scenarios']})
        paths = owner['paths'] if 'paths' in owner else legacy['owner']['paths']
        inputs = {k:owner[k] for k in ('hurdle','margin_of_safety','alternative','probability_basis')}
        rebuilt = build_owner_evidence(plan, result, dict(inputs, paths=paths), source_ids=timely)
        if rebuilt['status'] != 'computed':
            return False
        if 'paths' not in owner:
            del rebuilt['owner']['paths']
        expected = {k:v for k,v in owner.items() if k != 'ticker'}
        header = '| Years | Case | Weight | Total dividends | EPS × P/E | Sale | Required sale | IRR | Ceiling | Buffered entry |'
        printed = hold_prices(rebuilt['markdown']) if 'open_at_build' in record else rebuilt['markdown']
        return (json.dumps(rebuilt['owner'], sort_keys=True) == json.dumps(expected, sort_keys=True)
                and body.count(header) == 1 and body.count(printed) == 1)
    except (AttributeError,KeyError,ValueError,TypeError,IndexError,ArithmeticError):
        return False

def decision_table(owner):
    """Separate the locked mix from any later sensitivity. Preserve precision in evidence."""
    style = ms.Style(owner['currency'])
    active = [case['name'] for case in owner['5']['scenarios'] if case['probability'] > 0]
    label = active[0].title() if len(active) == 1 else 'Weighted'
    lines = [f'| {label} cash flows | Annual return | Entry after {ms.stated(owner["margin_of_safety"])} discount |',
             '|---|---:|---:|']
    for horizon in ('5', '10'):
        row = owner[horizon]
        price = row['buffered_entry']
        value = style.symbol + ms.fixed(price, commas=True) if abs(price) >= 10 else style.price(price)
        basis = ''
        if len(active)==1:
            multiples=owner['paths'][active[0]].get('exit_pe',{})
            if isinstance(multiples,dict) and horizon in multiples:
                basis=f" at {multiples[horizon]:g}× earnings"
        lines.append(f"| {horizon} years{basis} | {ms.stated(row['irr'])} | {value} |")
    return '\n'.join(lines)


def range_line(result):
    cases=result['scenarios']
    prices=[v['per_share_value'] for v in cases.values()]
    unit=result['currency']
    amounts=(min(prices),max(prices),cases['base']['per_share_value'])
    places=0 if min(abs(p) for p in amounts)>=10 else 2
    low,high,base=[ms.fixed(v,places,commas=True) for v in amounts]
    return f"Operating scenarios range from {unit} {low} to {high} per share. Base value is {unit} {base}."


def study_returns(owner, path):
    """Use one explicitly identified later estimate. Retain the initial distribution separately."""
    if (not isinstance(path,dict) or set(path)-{'eps'}!={'study','dividends','exit_price','exit_pe'}
            or not isinstance(path['study'],str) or not re.fullmatch('[a-z][a-z0-9_-]{1,59}',path['study'])
            or not isinstance(path['dividends'],list) or len(path['dividends'])!=10
            or any(not isinstance(path[k],dict) or set(path[k])!={'5','10'} for k in ('exit_price','exit_pe'))):
        raise ValueError('Give the supporting study, payouts and both sale assumptions')
    style=ms.Style(owner['currency'])
    rows=[f'| My forecast | Sale price | Annual return | Entry after {ms.stated(owner["margin_of_safety"])} discount |',
          '|---|---:|---:|---:|']
    for h in ('5','10'):
        pe=path['exit_pe'][h]
        if type(pe) not in (int,float) or not math.isfinite(pe) or pe<=0:
            raise ValueError('Use a positive resale multiple')
        sale=path['exit_price'][h]
        result=owner_return(owner['market_price'],path['dividends'][:int(h)],sale,
                            hurdle=owner['hurdle'],margin_of_safety=owner['margin_of_safety'])
        rows.append(f"| {h} years at {pe:g}× earnings | {style.price(sale)} | {ms.stated(result['irr'])} | "
                    f"{style.price(result['buffered_entry'])} |")
    return '\n'.join(rows)


def verify_opening(body, record, result):
    try:
        lead=body.split('\n## ',1)[0]
        display = hold_prices if 'open_at_build' in record else str
        block=range_line(result)+'\n\n'+display(decision_table(record['owner']))
        if 'economic_link' in record:
            comparison=body.split('\n## Evidence\n',1)[1]
            if (range_line(result) not in lead or comparison.count(display(decision_table(record['owner'])))!=1
                    or lead.count(range_line(result))!=1):
                return False
            if record.get('presentation')!=3:
                return 'decision_path' not in record
        if record.get('presentation')==3:
            path=record['decision_path']
            chapter,=[r for r in record['studies']['studies'] if r['id']==path['study']]
            text=body.split('\n### '+chapter['title']+'\n',1)[1].split('\n### ',1)[0]
            original=body.split('\n## Evidence\n',1)[1].split('\n## Supporting studies\n',1)[0]
            from .report_eval import reviewer_id
            # Compare visible tokens. Neither a source URL nor markup inserted
            # between digits can supply the missing part of an exit multiple.
            text=re.sub(r'\[([^\]\n]+)\]\(https?://[^)\n]+\)',r'\1',text)
            text=reviewer_id(re.sub(r'https?://\S+|[*_~`]', '', text))
            def printed_number(token):
                return re.search(r'(?:^|[\s|(\[])'+re.escape(reviewer_id(token))
                                 +r'(?=$|[\s|)\]]|[.!?,](?!\d))',text) is not None
            table=display(study_returns(record['owner'],path))
            style=ms.Style(record['owner']['currency'])
            # The return arithmetic is checked here. Whether the study justifies
            # the earnings and multiple remains a separate reader judgement.
            placement=(original.count(table)==1 and original.count(block)==1 and body.count(block)==1
                       if 'economic_link' in record else lead.rstrip().endswith(table)
                       and lead.count('| Annual return |')==1 and original.count(block)==1 and body.count(block)==1)
            return (placement
                    and all(printed_number(style.price(x)) for x in path['exit_price'].values())
                    and all(printed_number(f'{pe:g}×') for pe in path['exit_pe'].values())
                    and '### Cash received by one shareholder' in original)
        return 'decision_path' not in record and lead.count(block)==1 and lead.rstrip().endswith(block) and lead.count('| Annual return |')==1
    except (AttributeError,IndexError,KeyError,ValueError,TypeError,ArithmeticError):
        return False
