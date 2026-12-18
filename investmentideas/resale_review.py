"""How much must the next buyer pay for a dollar of operating profit?"""
from __future__ import annotations

from datetime import date, timedelta
import math

from . import resale


def _anchor(plan, sources):
    """Use four consecutive reported quarters tied to the plan, else a labelled fiscal year."""
    annual = plan['reported_inputs']['operating_reference']
    end = annual['period']['end_date']
    cutoff = date.fromisoformat(plan['valuation_date'])
    if annual['currency'] != plan['currency'] or end != plan['net_debt_bridge']['as_of']:
        raise ValueError('Reconcile currency and fiscal year')
    cost = plan.get('cost_path_reference') or {}
    latest = cost.get('latest_run_rate', {})
    if 'latest_run_rate' in cost and latest.get('basis') not in ('trailing_twelve_months', 'year_to_date'):
        raise ValueError('Unknown basis for latest results')
    if latest.get('basis') == 'year_to_date':
        period = latest['period']
        if not (date.fromisoformat(period['start_date']) == date.fromisoformat(end) + timedelta(days=1)
                and date.fromisoformat(period['start_date']) < date.fromisoformat(period['end_date']) <= cutoff
                and period == annual['year_to_date']['period']):
            raise ValueError('Check the partial year before relying on the annual report')
    if latest.get('basis') == 'trailing_twelve_months':
        labels = latest['source_refs']
        if (not isinstance(labels, list) or len(labels) != 1 or not isinstance(labels[0], str) or not labels[0]
                or sum(src.get('id') == labels[0] for src in sources) != 1):
            raise ValueError('Missing or ambiguous trailing accounts')
        for src in sources:
            if src.get('id') not in latest['source_refs']:
                continue
            data = src.get('data') or {}
            direct = (src.get('historical_baseline') or {}).get('quarterly')
            nested = (data.get('historical_baseline') or {}).get('quarterly')
            if direct is not None and nested is not None and direct != nested:
                raise ValueError('Conflicting copies of the quarterly accounts')
            q = direct or nested or {}
            t = q.get('trailing_twelve_months') or {}
            if not t:
                continue
            selection = (data.get('selection') or {}).get('as_of')
            if (src.get('kind') not in ('sec_facts','regulatory_primary') or
                    not selection or date.fromisoformat(selection) > cutoff):
                raise ValueError('Check the source and selection date of the trailing results')
            rows = q['rows'][-4:]
            period = latest['period']
            start = date.fromisoformat(period['start_date'])
            last = date.fromisoformat(period['end_date'])
            if (q['currency'] != plan['currency'] or t['period'] != period or len(rows) != 4
                    or t['quarters'] != 4 or not 350 <= (last-start).days+1 <= 380
                    or not date.fromisoformat(end) < last <= date.fromisoformat(selection)):
                raise ValueError('Incomplete or incompatible trailing year')
            for row in rows:
                stop = date.fromisoformat(row['period_end'])
                if date.fromisoformat(row['period_start']) != start or not 70 <= (stop-start).days <= 110:
                    raise ValueError('Check quarter continuity')
                if row.get('filing_date') and not stop <= date.fromisoformat(row['filing_date']) <= date.fromisoformat(selection):
                    raise ValueError('Quarter filing is outside the available window')
                start = stop + timedelta(days=1)
            profit = math.fsum(resale._amount(r['operating_income']) for r in rows)
            sales = math.fsum(resale._positive(r['revenue']) for r in rows)
            resale._same(profit, t['operating_income'])
            resale._same(sales, t['revenue'])
            resale._same(profit/sales, t['operating_margin'])
            resale._same(profit/sales, latest['operating_margin'])
            ytd = annual.get('year_to_date') or {}
            bounds = ytd.get('period') or {}
            if bounds.get('end_date') == last.isoformat():
                span = [r for r in rows if r['period_start'] >= bounds['start_date']]
                if not span or span[0]['period_start'] != bounds['start_date']:
                    raise ValueError('Inconsistent year-to-date window')
                for key in ('revenue', 'operating_income'):
                    resale._same(math.fsum(r[key] for r in span), ytd[key])
            if stop != last:
                raise ValueError('Check trailing year end')
            return 'four quarters', last.isoformat(), profit, [src['id']]
        raise ValueError('A missing trailing year cannot be replaced by an older annual report')
    if (date.fromisoformat(end) > cutoff or (cutoff-date.fromisoformat(end)).days > 460):
        raise ValueError('Annual earnings no longer describe the latest fiscal year')
    line = annual['lines']['operating_income']
    days = (date.fromisoformat(end)-date.fromisoformat(annual['period']['start_date'])).days+1
    if (not 350 <= days <= 380
            or line['basis'] != 'reported' or not line['source_refs']):
        raise ValueError('No comparable annual income')
    resale._same(resale._amount(line['value'])/resale._positive(plan['actuals']['revenue']),
                 annual['operating_margin'])
    # A fiscal fallback must itself be supported. A margin alone cannot
    # detect a proportional error in both reported dollars and sales.
    refs = line['source_refs']
    if not isinstance(refs, list) or len(set(refs)) != len(refs):
        raise ValueError('Check annual source references')
    primary = []
    for label in refs:
        matches = [src for src in sources if src.get('id') == label]
        if not isinstance(label, str) or not label or len(matches) != 1:
            raise ValueError('Missing or repeated annual source')
        src = matches[0]
        if src.get('kind') not in ('sec_facts', 'regulatory_primary'):
            continue
        data = src.get('data') or {}
        selection = date.fromisoformat(data['selection']['as_of'])
        if not date.fromisoformat(end) <= selection <= cutoff:
            raise ValueError('Check annual selection date')
        history = (src.get('historical_baseline'), data.get('historical_baseline'))
        for baseline in history:
            if baseline is None:
                continue
            annual_rows = [r for r in baseline['rows'] if r['fiscal_year_end'] == end]
            if len(annual_rows) != 1 or annual_rows[0]['currency'] != plan['currency']:
                raise ValueError('Check reported annual accounts')
            account = annual_rows[0]
            if account.get('fiscal_year_start', annual['period']['start_date']) != annual['period']['start_date']:
                raise ValueError('Fiscal year starts do not match')
            if account.get('filing_date') and not date.fromisoformat(end) <= date.fromisoformat(account['filing_date']) <= selection:
                raise ValueError('Annual filing is outside the available window')
            resale._same(account['operating_income'], line['value'])
            resale._same(account['revenue'], plan['actuals']['revenue'])
        if any(history):
            primary.append(label)
    if not primary:
        raise ValueError('No dated annual history')
    return 'fiscal year', end, resale._amount(line['value']), primary


def profit_test(row):
    """Annual growth from the reported anchor at two conditional sale multiples.

    Solve only for the last year's profit. Cash rights and the balance sheet
    stay fixed. This is not a funded alternative forecast.
    """
    factor, n = row['profit_factor'], row['years']
    def required(multiple):
        final = resale._amount(factor * (row['needed'] / multiple))
        return final ** (1 / n) - 1 if final > 0 else None
    return dict(forecast=resale._positive(factor)**(1 / n) - 1,
                reference=required(row['reference']['multiple']),
                unchanged=required(row['opening']))


def review(plan, result, record, sources=()):
    """Reprice a fixed number of shares. Keep the DCF and owner decision untouched."""
    try:
        basis, end, profit, refs = _anchor(plan, sources)
        tax = resale._amount(plan['scenarios']['base']['tax_rate'])
        if not 0 <= tax < 1:
            raise ValueError('Invalid tax normalization')
        nopat = resale._positive(profit*(1-tax))
        link = record['economic_link']
        carry = link['bridge']['interest'] - link['bridge']['investment_income']
        owner = record['owner']
        quote = result['market_price']
        resale._same(quote, plan['market_price'])
    except (ValueError, ArithmeticError, TypeError, KeyError, IndexError, AttributeError):
        return None
    rows = []
    for n in (5, 10):
        try:
            path = link['years']
            case = result['scenarios']['base']
            if n == len(case['cashflows']) and case.get('terminal_rnd_net_investment'):
                # The final anniversary may include a fraction of the terminal
                # year. Expense its R&D on both sides to preserve distributable
                # cash and compare profit on the reported accounting basis.
                addback = link['bridge']['stub'] * case['terminal_rnd_net_investment']
                last = path[n-1]
                path = path[:n-1] + [dict(last, income=last['income']-addback,
                                            investment=last['investment']-addback)]
            row = resale.compare(quote=quote, opening_nopat=nopat, adjustment=link['sale_adjustment'],
                                 carrying_cost=carry, years=path, horizon=n,
                                 hurdle=owner['hurdle'], margin_of_safety=owner['margin_of_safety'])
            resale._same(row['reference']['irr'], link['horizons'][str(n)]['irr'])
            row['profit_test'] = profit_test(row)
            rows.append(row)
        except (ValueError, ArithmeticError, TypeError, KeyError, IndexError):
            continue
    return dict(basis=basis, end=end, source_refs=refs, tax=tax, profit=profit, rows=rows,
                hurdle=owner['hurdle'], discount=owner['margin_of_safety'])


def switches(report):
    return [r for r in (report or {}).get('rows', []) if r['changes_test']]


def exhibit(report, currency):
    if not report:
        return ['The operating multiple test needs a reconciled year of positive reported profit.']
    lines = []
    if report['rows']:
        refs = ' '.join(f'[{s}]' for s in report['source_refs'])
        lines.append(f"**The resale assumption.** At the quote, enterprise value is "
                     f"{report['rows'][0]['opening']:.2f}× operating profit after tax for the "
                     f"{report['basis']} ended {report['end']} {refs}. The model applies a "
                     f"{report['tax']:.1%} tax rate to reported profit and holds the equity bridge fixed. "
                     "Both columns use the same cash distributions and share count. A constant multiple "
                     "tests what today's price requires. It cannot establish fair value.")
        rows = ['| Years | DCF exit | Required exit | DCF return | Flat multiple return | Profit effect | Multiple effect |',
                '|---:|---:|---:|---:|---:|---:|---:|']
        for r in report['rows']:
            d, u = r['reference'], r['unchanged']
            rows.append(f"| {r['years']} | {d['multiple']:.2f}× | {r['needed']:.2f}× | {d['irr']:.2%} | "
                        f"{u['irr']:.2%} | {r['growth_per_share']:+,.2f} | {r['repricing_per_share']:+,.2f} |")
        lines.extend(['\n'.join(rows),
                      f"Required exit includes the {report['hurdle']:.1%} hurdle and {report['discount']:.1%} "
                      f"price discount. Returns are annual. The last two columns explain the change from the "
                      f"quote to the DCF sale in {currency} per share before distributions. Profit changes first."])
        profits = ['| Years | Forecast profit growth | Needed at DCF exit | Needed at flat multiple |',
                   '|---:|---:|---:|---:|']
        for row in report['rows']:
            rates = row['profit_test']
            cells = ['Covered' if rates[key] is None else f"{rates[key]:.2%}"
                     for key in ('forecast', 'reference', 'unchanged')]
            profits.append('| ' + str(row['years']) + ' | ' + ' | '.join(cells) + ' |')
        lines.extend(['**The profit growth needed to justify the price**', '\n'.join(profits),
                      'The starting rate at purchase is the last reported year of operating profit after tax. '
                      'Growth compounds over the holding period, ignoring the reporting lag. Each test changes only '
                      'profit at sale, keeping the exit multiple, interim payouts and net assets fixed. '
                      'Covered means the assumed payouts and net assets suffice. A higher profit target '
                      'needs a separate check on the sales, margins and capital it would take to reach it.'])
    for n in (5, 10):
        if not any(r['years'] == n for r in report['rows']):
            lines.append(f"The {n}-year comparison needs positive operating values, reconciled cash flows "
                         "and no outside financing.")
    return lines


def warning(row):
    effect = 'clears' if row['reference']['clears'] else 'misses'
    other = 'falls short' if row['reference']['clears'] else 'clears it'
    return (f"At {row['years']} years the DCF sale {effect} the safety test. "
            f"A sale at today's operating multiple {other}. "
            f"The case turns on a move from {row['opening']:.2f}× to {row['reference']['multiple']:.2f}×.")
