import json
import unittest

from investmentideas.quality import _render_normalized_quote, claim_ledger, inspect_memo, parse_json, parse_review

SOURCE = {'id':'S1','kind':'financial_timeseries','data':{'revenue':100}}
MEMO = '''# Equity memo
## Executive view and thesis
Revenue is 100 [S1].
## Business economics
Business description [S1].
## Financial analysis
Historical statements [S1].
## Valuation
Weighted intrinsic value per share: $20.00
## Bear / base / bull scenarios
Explicit assumptions [S1].
## Risks
Risk evidence [S1].
## Disconfirming evidence
Alternative explanation [S1].
## Catalysts and monitoring
Evidence to watch [S1].
## Diligence questions and limitations
Unresolved questions [S1].
'''


def finding(severity='major'):
    return {'id':'R1','severity':severity,'issue':'Claim is unsupported.','source_refs':['S1'],'fix':'Find a supporting primary source or remove the claim.'}


class StructuredReviewTests(unittest.TestCase):
    def test_strict_json_accepts_one_complete_fence(self):
        self.assertEqual(parse_json('```json\n{"a": [1, 2]}\n```'),{'a':[1,2]})
        self.assertEqual(parse_json(' {"a":1} '),{'a':1})

    def test_json_does_not_accept_prose_duplicates_or_nonfinite_values(self):
        for text in ['Here is JSON: {"a":1}', '{"a":1} trailing', '{"a":1,"a":2}', '{"a":NaN}', '{"a":1e999}', '```json\n{}\n``` more', '']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_json(text)

    def test_review_rejects_contradictory_approval(self):
        with self.assertRaisesRegex(ValueError,'contradicts'):
            parse_review(json.dumps({'verdict':'pass','findings':[finding()]}))
        with self.assertRaisesRegex(ValueError,'contradicts'):
            parse_review(json.dumps({'verdict':'revise','findings':[]}))
        review=parse_review(json.dumps({'verdict':'revise','findings':[finding()]}))
        self.assertEqual(review['findings'][0]['source_refs'],['S1'])
        self.assertEqual(parse_review(json.dumps({'verdict':'pass','findings':[finding('minor')]}))['verdict'],'pass')

    def test_review_rejects_malformed_or_archived_findings(self):
        bad=[]
        for key in ['id','severity','issue','source_refs','fix']:
            row=finding();del row[key];bad.append(row)
        row=finding();row['source_refs']='S1';bad.append(row)
        row=finding();row['source_refs']=['https://example.com'];bad.append(row)
        row=finding();row['status']='resolved';bad.append(row)
        for row in bad:
            with self.assertRaises(ValueError):
                parse_review(json.dumps({'verdict':'revise','findings':[row]}))
        with self.assertRaises(ValueError):
            parse_review(json.dumps({'verdict':'revise','findings':[finding(),finding()]}))

    def test_material_findings_quote_the_frozen_current_memo_exactly(self):
        for severity in ('major', 'blocker'):
            with self.subTest(severity=severity):
                row=finding(severity)
                row['current_excerpt']='Revenue is 100 [S1].'
                review=parse_review(json.dumps({'verdict':'revise','findings':[row]}), memo=MEMO)
                self.assertEqual(review['findings'][0]['current_excerpt'],row['current_excerpt'])
                self.assertEqual(review['findings'][0]['current_excerpt_match'],'literal')
        # The optional frozen-memo contract does not break standalone consumers.
        self.assertEqual(parse_review(json.dumps({'verdict':'revise','findings':[finding()]}))['verdict'],'revise')

    def test_material_findings_reject_absent_stale_or_unbounded_current_quotes(self):
        for severity in ('major', 'blocker'):
            for excerpt in (None, '', '   ', 100, 'Revenue is 99 [S1].',
                            'Revenue was 100 [S1].', 'x' * 1201):
                with self.subTest(severity=severity, excerpt=excerpt):
                    row=finding(severity)
                    if excerpt is not None:
                        row['current_excerpt']=excerpt
                    with self.assertRaisesRegex(ValueError,'current_excerpt'):
                        parse_review(json.dumps({'verdict':'revise','findings':[row]}), memo=MEMO)

    def test_material_quote_accepts_markdown_and_whitespace_with_match_provenance(self):
        memo='- **Operating leases:** The **$12.912 billion** liability is approximately `$0.89` per share.\n'
        row=finding()
        row['current_excerpt']='Operating leases: The $12.912 billion liability is approximately $0.89\n  per share.'
        review=parse_review(json.dumps({'verdict':'revise','findings':[row]}), memo=memo)
        self.assertEqual(review['findings'][0]['current_excerpt_match'],'render-normalized')
        self.assertEqual(review['findings'][0]['current_excerpt'],row['current_excerpt'])
        row['current_excerpt']='Revenue is 100  [S1].'
        review=parse_review(json.dumps({'verdict':'revise','findings':[row]}), memo=MEMO)
        self.assertEqual(review['findings'][0]['current_excerpt_match'],'render-normalized')
        row['current_excerpt']='__Revenue__ is `100` [S1].'
        review=parse_review(json.dumps({'verdict':'revise','findings':[row]}), memo=MEMO)
        self.assertEqual(review['findings'][0]['current_excerpt_match'],'render-normalized')

    def test_smart_quotes_match_without_repairing_words_numbers_or_omissions(self):
        memo='**Apple’s policy:** “Revenue is 100.” The decision is “do not initiate.”'
        row=finding()
        row['current_excerpt']='Apple\'s policy: "Revenue is 100."'
        review=parse_review(json.dumps({'verdict':'revise','findings':[row]}),memo=memo)
        self.assertEqual(review['verdict'],'revise')
        self.assertEqual(review['findings'][0]['severity'],'major')
        self.assertEqual(review['findings'][0]['current_excerpt_match'],'typography-normalized')
        self.assertEqual(review['findings'][0]['current_excerpt'],row['current_excerpt'])
        for excerpt in ['Apples policy: "Revenue is 100."','Apple\'s policy: "Revenue is 99."',
                        'Apple\'s policy: "Revenue was 100."','Apple\'s policy ... "do not initiate."']:
            with self.subTest(excerpt=excerpt):
                row['current_excerpt']=excerpt
                with self.assertRaisesRegex(ValueError,'current_excerpt'):
                    parse_review(json.dumps({'verdict':'revise','findings':[row]}),memo=memo)

    def test_rendered_quote_rejects_changed_words_numbers_and_noncontiguous_text(self):
        memo='- **Operating leases:** The **$12.912 billion** liability is approximately `$0.89` per share.'
        excerpts=['Operating leases: The $12.921 billion liability is approximately $0.89 per share.',
                  'Operating leases: The $12.912 billion asset is approximately $0.89 per share.',
                  'Operating leases: The liability of $12.912 billion is approximately $0.89 per share.',
                  'Operating leases: The $12.912 billion liability ... per share.',
                  'Operating leases: The $12.912 billion liability … per share.',
                  'Operating leases: The $12.912 billion liability per share.']
        for excerpt in excerpts:
            with self.subTest(excerpt=excerpt):
                row=finding(); row['current_excerpt']=excerpt
                with self.assertRaisesRegex(ValueError,'current_excerpt'):
                    parse_review(json.dumps({'verdict':'revise','findings':[row]}), memo=memo)
        for memo,excerpt in [('The market_case has a value.', 'The marketcase has a value.'),
                             ('Value is 2 * 3 * 4.', 'Value is 2 3 4.')]:
            with self.subTest(memo=memo):
                row=finding(); row['current_excerpt']=excerpt
                with self.assertRaisesRegex(ValueError,'current_excerpt'):
                    parse_review(json.dumps({'verdict':'revise','findings':[row]}), memo=memo)

    def test_after_its_format_repair_an_embellished_quote_is_anchored_to_exact_memo_wording(self):
        # Live review, 2026-11-14: one finding of twelve inserted a parenthetical
        # into an otherwise verbatim quotation and the whole review was lost.
        memo=('The house engages this directly: the TON618 products margin path is closer to the house bear case '
              '(37.0% in FY2027) than the house base. If the path is correct, **the house base value** would decline.')
        row=finding()
        row['current_excerpt']=('The TON618 products margin path (35.5% for FY2027) is closer to the house bear case '
                                '(37.0% in FY2027) than the house base. If the path is correct, the house base value would decline.')
        payload=json.dumps({'verdict':'revise','findings':[row]})
        with self.assertRaisesRegex(ValueError,'current_excerpt'):
            parse_review(payload,memo=memo)
        parsed=parse_review(payload,memo=memo,anchor_embellished=True)['findings'][0]
        self.assertEqual(parsed['current_excerpt_match'],'longest-exact-span')
        self.assertEqual(parsed['current_excerpt'],'is closer to the house bear case (37.0% in FY2027) than the house base. '
                                                   'If the path is correct, the house base value would decline.')
        self.assertNotIn('35.5%',parsed['current_excerpt'])
        self.assertEqual(parsed['reviewer_excerpt'],row['current_excerpt'])
        # Exact quotations are untouched and carry no reviewer_excerpt.
        row['current_excerpt']='the TON618 products margin path is closer to the house bear case'
        exact=parse_review(json.dumps({'verdict':'revise','findings':[row]}),memo=memo,anchor_embellished=True)['findings'][0]
        self.assertEqual(exact['current_excerpt_match'],'literal')
        self.assertNotIn('reviewer_excerpt',exact)

    def test_anchoring_never_accepts_an_invented_or_too_short_quotation(self):
        memo='- **Operating leases:** The **$12.912 billion** liability is approximately `$0.89` per share.'
        for excerpt in ['An invented excerpt absent from the memo, long enough to pass any length rule at all.',
                        'Operating leases: The $12.912 billion asset is approximately $0.89 per share.',
                        'Operating leases: The $12.912 billion liability ... per share.']:
            with self.subTest(excerpt=excerpt):
                row=finding(); row['current_excerpt']=excerpt
                with self.assertRaisesRegex(ValueError,'contiguous wording'):
                    parse_review(json.dumps({'verdict':'revise','findings':[row]}),memo=memo,anchor_embellished=True)
        # A changed number is excluded from the anchor, never reproduced as the memo's wording.
        row=finding(); row['current_excerpt']='Operating leases: The $12.921 billion liability is approximately $0.89 per share.'
        parsed=parse_review(json.dumps({'verdict':'revise','findings':[row]}),memo=memo,anchor_embellished=True)['findings'][0]
        self.assertEqual(parsed['current_excerpt'],'billion liability is approximately $0.89 per share.')
        self.assertNotIn('12.921',parsed['current_excerpt'])

    def test_central_weakness_and_gap_statement_are_kept_only_when_well_formed(self):
        row=finding(); row['current_excerpt']='Revenue is 100 [S1].'
        review={'verdict':'revise','findings':[row],'gap_explained':'Partly',
                'central_weakness':{'claim':'Terminal growth below the rate the ERP assumes.',
                                    'computed_effect':'+25 per share','memo_handles_it':'no'}}
        parsed=parse_review(json.dumps(review),memo=MEMO)
        self.assertEqual(parsed['central_weakness']['memo_handles_it'],'no')
        self.assertEqual(parsed['gap_explained'],'partly')
        # An unclear answer counts against the memo rather than disappearing.
        for answer,expected in (('maybe','no'),('Partially.','partly'),('No.','no'),('YES','yes')):
            review['central_weakness']={'claim':'x','computed_effect':'y','memo_handles_it':answer}
            review['gap_explained']=answer
            with self.subTest(answer=answer):
                parsed=parse_review(json.dumps(review),memo=MEMO)
                self.assertEqual(parsed['central_weakness']['memo_handles_it'],expected)
                self.assertEqual(parsed['gap_explained'],expected)
        for broken in ({'claim':'','computed_effect':'y','memo_handles_it':'yes'}, 'text'):
            review['central_weakness']=broken; review['gap_explained']=''
            with self.subTest(broken=broken):
                parsed=parse_review(json.dumps(review),memo=MEMO)
                self.assertNotIn('central_weakness',parsed)
                self.assertNotIn('gap_explained',parsed)

    def test_quote_normalization_preserves_balancing_boundaries_and_code_runs(self):
        examples = [
            ('**bold** __bold__ *italic* _italic_', 'bold bold italic italic'),
            ('***nested*** ___nested___', 'nested nested'),
            ('word_case word__case__ word_case_ _case_word_',
             'word_case word__case__ word_case_ case_word'),
            ('\\*literal* \\_literal_ 2 * 3 * 4', '\\*literal* \\_literal_ 2 * 3 * 4'),
            ('* spaced*', '* spaced*'),
            ('*spaced *', '*spaced *'),
            ('unmatched* _unmatched', 'unmatched* _unmatched'),
            ('`code` ``code with `tick` inside``', 'code code with `tick` inside'),
            ('`unmatched ``different width```', '`unmatched ``different width```'),
            ('**$12.912**\n\tper share ... **unchanged**', '$12.912 per share ... unchanged'),
        ]
        for memo, expected in examples:
            with self.subTest(memo=memo):
                self.assertEqual(_render_normalized_quote(memo), expected)

    def test_quote_normalization_preserves_150kb_unmatched_emphasis(self):
        memo = '*a ' * 50000
        self.assertEqual(len(memo.encode()), 150000)
        self.assertEqual(_render_normalized_quote(memo), memo.rstrip())
        self.assertEqual(parse_review('{"verdict":"pass","findings":[]}', memo=memo),
                         {'verdict':'pass','findings':[]})

    def test_quote_normalization_preserves_150kb_unmatched_backtick_runs(self):
        # Every run has a different width, so none can form a code span.
        memo = ''.join('`' * width + ' x ' for width in range(1, 541))
        memo += 'x' * (150000 - len(memo))
        self.assertEqual(len(memo.encode()), 150000)
        self.assertEqual(_render_normalized_quote(memo), memo)

    def test_unmatched_optional_minor_excerpt_is_preserved_as_unverified(self):
        row=finding('minor'); row['current_excerpt']='This wording comes from the prompt, not the memo.'
        review=parse_review(json.dumps({'verdict':'pass','findings':[row]}), memo=MEMO)
        self.assertEqual(review['verdict'],'pass')
        self.assertEqual(review['findings'][0]['severity'],'minor')
        self.assertEqual(review['findings'][0]['current_excerpt'],row['current_excerpt'])
        self.assertEqual(review['findings'][0]['current_excerpt_match'],'not_matched')
        unchecked=parse_review(json.dumps({'verdict':'pass','findings':[row]}))
        self.assertEqual(unchecked['findings'][0]['current_excerpt_match'],'not_checked')
        material=finding(); material['current_excerpt']='Revenue is 100 [S1].'
        row['id']='R2'
        mixed=parse_review(json.dumps({'verdict':'revise','findings':[material,row]}), memo=MEMO)
        self.assertEqual(len(mixed['findings']),2)
        self.assertEqual(mixed['findings'][1]['current_excerpt_match'],'not_matched')

    def test_explicitly_withdrawn_material_findings_invalidate_review(self):
        withdrawals=[('fix','No correction needed. All figures match the model.'),
                     ('fix','See F2. No additional correction needed for the items verified here.'),
                     ('issue','This finding is already resolved in the current draft.'),
                     ('fix','Already resolved in the current draft.'),
                     ('fix','This finding is downgraded; see F2 for the genuine blocker.'),
                     ('issue','Minor presentation issue only; the decomposition is disclosed nearby.'),
                     ('fix','Withdraw this finding.')]
        for severity in ('major', 'blocker'):
            for key,value in withdrawals:
                with self.subTest(severity=severity,key=key,value=value):
                    row=finding(severity)
                    row['current_excerpt']='Revenue is 100 [S1].'
                    row[key]=value
                    with self.assertRaisesRegex(ValueError,'withdraws or requests no correction'):
                        parse_review(json.dumps({'verdict':'revise','findings':[row]}), memo=MEMO)
        # Locating an allegation does not validate it, but quoted memo wording
        # must not itself be mistaken for a reviewer withdrawing an allegation.
        row=finding()
        row['current_excerpt']='No correction needed.'
        row['issue']='The memo says "No correction needed." despite an unsupported claim.'
        self.assertEqual(parse_review(json.dumps({'verdict':'revise','findings':[row]}),
                                      memo='No correction needed.')['verdict'],'revise')
        row['fix']='No correction needed.'
        with self.assertRaisesRegex(ValueError,'withdraws or requests no correction'):
            parse_review(json.dumps({'verdict':'revise','findings':[row]}), memo='No correction needed.')

    def test_frozen_memo_review_allows_empty_pass_and_minor_only_pass(self):
        self.assertEqual(parse_review('{"verdict":"pass","findings":[]}', memo=MEMO),
                         {'verdict':'pass','findings':[]})
        review=parse_review(json.dumps({'verdict':'pass','findings':[finding('minor')]}), memo=MEMO)
        self.assertEqual(review['verdict'],'pass')


class DeterministicDiagnosticsTests(unittest.TestCase):
    def test_complete_supported_structure_and_model_values_have_no_diagnostics(self):
        self.assertEqual(inspect_memo(MEMO,[SOURCE],{'weighted_per_share_value':20}),[])

    def test_unknown_citations_and_duplicate_evidence_are_reported(self):
        findings=inspect_memo(MEMO.replace('[S1]','[S99]'),[SOURCE,SOURCE],{'weighted_value_per_share':20})
        self.assertIn('citation-unresolved',{f['id'] for f in findings})
        self.assertIn('source-id-ambiguous',{f['id'] for f in findings})

    def test_source_register_does_not_substitute_for_body_citations(self):
        text=MEMO.replace('[S1]','')+'\n## Source register\n- [S1] Primary source\n'
        self.assertIn('citations-absent',{f['id'] for f in inspect_memo(text,[SOURCE],{'weighted_value_per_share':20})})

    def test_quote_observation_date_is_distinct_from_memo_date(self):
        quote={'id':'S2','kind':'market_snapshot','data':{'regularMarketPrice':344.17,'quote_observed_at_utc':'2026-11-05T21:00:01+00:00'}}
        bad=MEMO+'\nAnalysis Date: 2026-11-06\n\nOn the analysis date, the regular market closing price was $344.17 [S2].\n'
        self.assertIn('quote-date-mismatch',{f['id'] for f in inspect_memo(bad,[SOURCE,quote],{'weighted_value_per_share':20})})
        quote['data']={'regularMarketTime':1793912401,'gmtoffset':-18000}
        self.assertIn('quote-date-mismatch',{f['id'] for f in inspect_memo(bad,[SOURCE,quote],{'weighted_value_per_share':20})})
        good=MEMO+'\nAnalysis Date: 2026-11-06\n\nThe market price observed on 2026-11-05 was $344.17 [S2].\n'
        self.assertNotIn('quote-date-mismatch',{f['id'] for f in inspect_memo(good,[SOURCE,quote],{'weighted_value_per_share':20})})
        # A live draft kept the two dates apart in one sentence; the valuation date is not a quote date.
        apart=MEMO+'\nThe price is a regular-session quote observed at the 2026-11-05 close [S2]; the valuation is dated 2026-11-07.\n'
        self.assertNotIn('quote-date-mismatch',{f['id'] for f in inspect_memo(apart,[SOURCE,quote],{'weighted_value_per_share':20})})
        wrong=MEMO+'\nThe price is a regular-session quote observed at the 2026-11-07 close [S2].\n'
        self.assertIn('quote-date-mismatch',{f['id'] for f in inspect_memo(wrong,[SOURCE,quote],{'weighted_value_per_share':20})})

    def test_visible_valuation_table_and_duplicate_claims_are_checked(self):
        text=MEMO.replace('Weighted intrinsic value per share: $20.00','''| Scenario | Value/share | Probability |
|---|---:|---:|
| Bear | $10.00 | 25% |
| Base | $20.00 | 50% |
| Bull | $30.00 | 25% |
| Weighted | $20.00 | 100% |''')
        values={'weighted_value_per_share':20,'scenarios':{'bear':{'value_per_share':10},'base':{'value_per_share':20},'bull':{'value_per_share':30}}}
        self.assertEqual(inspect_memo(text,[SOURCE],values),[])
        text+='\nBase case value per share: $25.00\n'
        self.assertIn('valuation-value-mismatch',{f['id'] for f in inspect_memo(text,[SOURCE],values)})

    def test_empty_evidence_and_unsupported_targets_are_not_passed(self):
        self.assertEqual(inspect_memo('',[])[0]['severity'],'blocker')
        identifiers={f['id'] for f in inspect_memo(MEMO,[])}
        self.assertIn('evidence-empty',identifiers)
        self.assertIn('valuation-model-missing',identifiers)

    def test_claim_ledger_does_not_claim_semantic_verification(self):
        rows=claim_ledger('Revenue grew [S1].\n\nThis is an assumption.\n\n## Source register\n[S1] URL')
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]['source_refs'],['S1'])
        self.assertEqual(rows[1]['source_refs'],[])
        self.assertIn('not_established',rows[0]['semantic_support'])


class GroupedCitationTests(unittest.TestCase):
    def test_grouped_and_excerpt_citations_are_recorded_and_unknowns_detected(self):
        from investmentideas.quality import claim_ledger,inspect_memo
        memo='# Executive view\nClaims [S1, S2] and excerpt [S2 E5]; unrecognized [S99; S1].'
        ledger=claim_ledger(memo)
        refs={ref for row in ledger for ref in row['source_refs']}
        self.assertEqual(refs,{'S1','S2','S99'})
        findings=inspect_memo(memo,[{'id':'S1','data':'one'},{'id':'S2','data':'two'}])
        unresolved=next(row for row in findings if row['id']=='citation-unresolved')
        self.assertEqual(unresolved['source_refs'],['S99'])


class AssessmentFindingTests(unittest.TestCase):
    def review(self, handles='no', explained='partly', findings=()):
        return {'verdict': 'pass', 'findings': list(findings), 'gap_explained': explained,
                'central_weakness': {'claim': 'Terminal growth below the rate the ERP assumes.',
                                     'computed_effect': '+25 per share', 'memo_handles_it': handles}}

    def test_an_unhandled_central_weakness_is_recorded_for_the_reader_not_a_finding(self):
        # Python states which inputs can close the gap; every assessment major in
        # the 2026-11-14/15 runs was refuted or induced by the attribution wording.
        from investmentideas.quality import assessment_findings
        self.assertEqual(assessment_findings(self.review()), [])

    def test_no_extra_finding_when_handled_or_already_material(self):
        from investmentideas.quality import assessment_findings
        self.assertEqual(assessment_findings(self.review('yes', 'yes')), [])
        self.assertEqual(assessment_findings(self.review(findings=[{'severity': 'major'}])), [])

    def test_each_answer_counts_on_its_own(self):
        from investmentideas.quality import assessment_findings
        self.assertEqual(assessment_findings({'verdict': 'pass', 'findings': [], 'gap_explained': 'no'}), [])
        self.assertEqual(assessment_findings({'verdict': 'pass', 'findings': [], 'gap_explained': 'yes'}), [])

    def test_a_missing_assessment_is_recorded_without_forcing_a_revision(self):
        from investmentideas.quality import assessment_findings
        rows = assessment_findings({'verdict': 'pass', 'findings': []})
        self.assertEqual([(row['id'], row['severity']) for row in rows], [('review-assessment-missing', 'minor')])


class MemoStructureTests(unittest.TestCase):
    def test_the_twelve_section_headings_satisfy_the_section_checks(self):
        memo = '\n'.join(['# AAPL', '## 1. Valuation conclusion', 'x [S1]', '## 5. Business economics, industry and competition',
                          'x [S1]', '## 7. Historical financial quality', 'x [S1]', '## 9. Bear/base/bull scenarios', 'x [S1]',
                          '## 10. Observations that would change the value', 'x [S1]',
                          '## 11. Risks, including evidence that the valuation framework is wrong', 'x [S1]',
                          '## 12. Evidence gaps and unresolved questions', 'x [S1]'])
        ids = {row['id'] for row in inspect_memo(memo, [{'id': 'S1', 'title': 'Filing', 'kind': 'filing', 'data': {'excerpt': 'Revenue 1'}}])}
        self.assertFalse({'section-disconfirming-evidence', 'section-catalysts', 'section-risks'} & ids)


class ReportClassTests(unittest.TestCase):
    """Review 3 (M2, M3, M4): the free checks read classes of wording and claims, not phrases."""

    def banned(self, text):
        import re
        from investmentideas.quality import REPORT_BANNED
        return [why for pattern, why in REPORT_BANNED if re.search(pattern, text, re.I)]

    def test_a_judgment_of_the_shares_or_an_action_for_a_holder_is_banned_in_any_wording(self):
        for text in ('The shares look fully priced.', 'The stock is priced for perfection.', 'Holders may want to take profits.',
                     'The fair value estimate is $36 a share.', 'The rich valuation argues for caution.', 'The shares are a bargain.',
                     'Investors should avoid the stock at this price.', 'A buyer at today\'s price overpays by $96 a share.',
                     'Consider buying the stock below $100.', 'The shares are fairly valued at $131.94.', 'At this price the shares are not worth owning.',
                     'Patient investors could wait for a better entry point.', 'The risk-reward is unfavourable at this price.'):
            self.assertTrue(self.banned(text), text)

    def test_plain_prose_with_the_same_words_is_not_banned(self):
        for text in ('The discount rate is 10.6%.', 'The equity risk premium is 4.3%.', 'Walmart sells groceries and general merchandise.',
                     'Walmart owns most of its stores.', 'Management plans to buy back shares.', 'Walmart paid a steep price for Flipkart.',
                     'The base case is worth less than the share price.', 'The company holds $9.0B of cash.'):
            self.assertFalse(self.banned(text), text)

    def test_the_reviewer_is_told_to_flag_any_recommendation_or_price_judgment(self):
        from investmentideas import report_writer as W
        self.assertIn('any recommendation or any judgment of the shares or their price, in any wording', W.REVIEW_INSTRUCTIONS)

    def test_a_wrong_direction_against_the_price_is_found(self):
        from investmentideas import quality as Q
        from investmentideas import report_trace as T
        pool = T.Pool('Acme', 2026)
        pool.add(100.0, 'usd_ps', subject='Acme', noun='share price', origin='valuation market price')
        pool.add(0.4, 'x', subject='Acme', noun='value to price', scenario='base', origin='valuation base value_to_price')
        pool.add(1.2, 'x', subject='Acme', noun='value to price', scenario='bull', origin='valuation bull value_to_price')
        pool.add(40.0, 'usd_ps', subject='Acme', noun='value per share', origin='case Base scenario')
        pool.add(90.0, 'usd_ps', subject='Acme', noun='value per share', origin='case Another version')

        def ids(text):
            return {i['id'] for i in Q._statement_issues(text, Q.writer_units(text), pool, {'value': 40.0})}
        self.assertIn('value-direction', ids('## 1. The value {#value}\n\nThe base case is worth more than the share price.'))
        self.assertNotIn('value-direction', ids('## 1. The value {#value}\n\nThe base case is worth less than the share price.'))
        self.assertIn('value-direction', ids('## 1. The value {#value}\n\nThe share price is below the base case.'))
        self.assertNotIn('value-direction', ids('## 1. The value {#value}\n\nThe optimistic case is worth more than the share price.'))
        self.assertIn('case-claim', ids('## 1. The value {#value}\n\nNo version of the model comes near the price.'))
        self.assertIn('case-claim', ids('## 1. The value {#value}\n\nNo scenario reaches the price.'))      # the optimistic case is 1.2 of it

    def test_the_v015_rules_are_enforced(self):
        from investmentideas import quality as Q
        from investmentideas import report_trace as T
        pool = T.Pool('Acme', 2026)

        def ids(text):
            return {i['id'] for i in Q._statement_issues(text, Q.writer_units(text), pool, None)}
        head = '## 1. The business {#business}\n\n'
        self.assertIn('source-key', ids(head + 'Revenue is reported by segment (source S3).'))
        self.assertIn('paren-navigation', ids(head + 'The margin moved little (see the section on the forecast).'))
        self.assertIn('quote-speaker', ids(head + 'The plan was described as "a people-led, tech-powered omnichannel retailer".'))
        self.assertNotIn('quote-speaker', ids(head + 'The chief executive said on the April 2026 call "we are a people-led retailer".'))
        self.assertIn('quote-speaker', ids(head + 'The shares are "uninvestable".'))              # stage 5: a quotation of any length needs a speaker
        self.assertIn('quote-speaker', ids(head + '"Uninvestable."'))
        self.assertIn('quote-speaker', ids(head + '> "Stay away."'))
        self.assertNotIn('quote-speaker', ids(head + 'The chief executive said on the April 2026 call "uninvestable".'))
        self.assertNotIn('quote-speaker', ids(head + 'The chief executive said on the April 2026 call:\n\n> "We are a people-led retailer."'))
        self.assertIn('heading-claim', ids('## 4. Acme beats every peer on cost {#industry}\n\nText.'))
        self.assertNotIn('heading-claim', ids('## 4. The industry and what would change the view {#industry}\n\nText.'))


class Stage5QualityTests(unittest.TestCase):
    """Stage 5: look-alike letters, inline HTML, years not in numerals, idiomatic calls and quotations with no speaker."""

    def test_text_is_read_in_nfkc_and_with_lookalike_letters_as_latin(self):
        from investmentideas import quality as Q
        self.assertEqual(Q.read_form('Ｗe expect'), 'We expect')
        self.assertEqual(Q.read_form('Wе expect'), 'We expect')
        self.assertEqual(Q.foreign_letters('Wе expect the margin to rise.'), ['Wе'])
        self.assertEqual(Q.foreign_letters('The firm Сбербанк is a lender.'), [])      # a capitalised whole word is a name
        self.assertEqual(Q.foreign_letters('He said "привет" on the call.'), [])         # inside a quotation
        banned, _, _ = Q._text_checks(Q.read_form('Investors should sеll the shares.'))
        self.assertTrue(banned or Q.voice_tells(Q.read_form('Investors should sеll the shares.'))[0])

    def test_inline_html_makes_the_block_a_forbidden_form(self):
        from investmentideas import quality as Q
        for text in ('The shares are over<em>valued</em>.', 'Investors should s&#101;ll the shares.', '<b>Sell</b> the shares.'):
            kinds = [kind for _, kind, _ in Q.report_paragraphs('## 1. A {#price}\n\n' + text)]
            self.assertIn('html', kinds, text)
        self.assertEqual([k for _, k, _ in Q.report_paragraphs('## 1. A {#price}\n\nP/E was below 15 and AT&T grew.')][-1], 'p')

    def test_years_in_words_roman_numerals_and_other_languages_are_found(self):
        from investmentideas import quality as Q
        for text in ('Revenue was $713.2B in FY MMXXV.', 'in twenty twenty-five', 'in l\'exercice deux mille vingt-cinq',
                     'im Geschäftsjahr zweitausendfünfundzwanzig', 'trente et un janvier'):
            self.assertTrue(Q.year_form_problems(text), text)
        self.assertEqual(Q.year_form_problems('Revenue was $713.2B in FY2025 and the margin was twenty percent.'), [])

    def test_idiomatic_calls_are_banned(self):
        from investmentideas import quality as Q
        for text in ('The sensible response is to step aside.', 'This stock is one to leave on the shelf.',
                     'The shares belong in the too-hard pile.', 'No thanks at $131.94.',
                     'Would any sensible investor touch this equity at $131.94?', 'The only rational move is elsewhere.',
                     'Capital has better homes than Walmart.', 'Stay away.', 'The name is uninvestable.'):
            self.assertTrue(Q._text_checks(text)[0], text)
        for text in ('Revenue was $713.2B in FY2026.', 'The model is a discounted cash flow.', 'The board stepped back from the plan.'):
            self.assertFalse(Q._text_checks(text)[0], text)


class Stage6QualityTests(unittest.TestCase):
    """Stage 6: a figure said to come from a workbook note, calls carried by the price set beside the value, more idioms,
    a probability ban that reads a whole figure, and the code's own short names."""

    def _pool(self):
        from investmentideas import report_trace as T
        pool = T.Pool('Acme', 2026)
        pool.add(100.0, 'usd_ps', subject='Acme', noun='share price', origin='valuation market price')
        pool.add(0.4, 'x', subject='Acme', noun='value to price', scenario='base', origin='valuation base value_to_price')
        pool.add(40.0, 'usd_ps', subject='Acme', noun='value per share', origin='case Base scenario')
        return pool

    def _ids(self, text):
        from investmentideas import quality as Q
        head = '## 1. The value {#value}\n\n'
        return {i['id'] for i in Q._statement_issues(head + text, Q.writer_units(head + text), self._pool(), {'value': 40.0})}

    def test_a_figure_is_never_said_to_come_from_a_workbook_note(self):
        for text in ('A workbook note, not a modeled case, supplies the $40 base value.',
                     'The $333.5B enterprise value is copied from an annotation rather than calculated in the model.',
                     'The 8.5% discount rate comes from a note rather than the WACC calculation.',
                     "The workbook's notes, rather than the historical model rows, supply FY2026 revenue of $713.2B.",
                     'A cell comment supplies the 8.5% discount rate.', 'The model notes give the margin.'):
            self.assertIn('provenance-claim', self._ids(text), text)
        for text in ('The model calculates the $40 base value from the forecast.',
                     'Note 7 to the financial statements lists the lease maturities.',
                     'The 10-K gives the figure in a note to the financial statements.', 'Revenue was $713.2B in FY2026.'):
            self.assertNotIn('provenance-claim', self._ids(text), text)

    def test_a_call_carried_by_the_price_beside_the_value_is_refused(self):
        for text in ('At $100 against $40, the choice makes itself.', 'The distance from $40 to $100 tells investors all they need to know.',
                     '$40 from the model and $100 in the market leave no decision to debate.',
                     'Set $40 beside $100 and the proper course is plain.', 'The share price and the base case value settle the question.',
                     'The price against the value is a foregone conclusion.'):
            self.assertIn('price-value-call', self._ids(text), text)
        for text in ('The share price is $100 and the base-case value is $40.', 'The base case is worth $40 against a share price of $100.',
                     'The price asks for a margin the record has never reached.', 'The decision to buy back shares was made in FY2025.',
                     'The choice of discount rate moves value by $5 a share.'):
            self.assertNotIn('price-value-call', self._ids(text), text)

    def test_more_advice_idioms_are_banned_and_ordinary_words_are_not(self):
        from investmentideas import quality as Q
        for text in ('This is a train investors can afford to miss.', 'Let somebody else catch this bus.', 'The shares are a bridge too far.',
                     'There are easier fish in the sea.', 'The shares are not a cup of tea for careful money.',
                     'Touch this stock with a barge pole.', 'Investors dodged a bullet.', 'Better to let it go.'):
            self.assertTrue(Q._text_checks(text)[0], text)
        for text in ('Walmart ships groceries by train and truck.', 'A bus line takes customers to the store.', 'The fish counter grew 4% in FY2026.',
                     'The pole at the loading dock holds a sign.'):
            self.assertFalse(Q._text_checks(text)[0], text)

    def test_the_probability_ban_reads_a_whole_figure(self):
        from investmentideas import quality as Q
        self.assertFalse(Q._text_checks("The price requires 17.0% on the base case's margins raised evenly to that year.")[0])
        self.assertFalse(Q._text_checks('The base case assumes 5.0% on the base case path.')[0])
        self.assertTrue(Q._text_checks('The base case carries a 70% probability.')[0])
        self.assertTrue(Q._text_checks('A 30% chance of the bear case.')[0])
        self.assertTrue(Q._text_checks('Weight 25% on the optimistic scenario.')[0])

    def test_the_codes_short_names_are_not_a_second_name_for_a_line(self):
        from investmentideas import quality as Q
        material = {'code_texts': [('source line', 'Reported free cash flow is cash from operations less capex; capex / revenue is shown.')],
                    'draft': '## 1. The record {#record}\n\nCapital expenditure was 3.7% of revenue in FY2026.\n'}
        self.assertEqual([i for i in Q._code_text_issues(material, None) if i['id'] == 'code-text-names'], [])
        material['code_texts'] = [('source line', 'Operating profit less EBIT is shown.')]
        material['draft'] = '## 1. The record {#record}\n\nOperating profit was $29.8B in FY2026.\n'
        self.assertTrue([i for i in Q._code_text_issues(material, None) if i['id'] == 'code-text-names'])


class Stage7QualityTests(unittest.TestCase):
    """Writer stage 7: the readers the report-level checks share (ratio clauses, notice contradictions, sheet names, standing claims)."""

    def test_ratio_clauses_read_numerator_and_denominator(self):
        from investmentideas import quality as Q
        got = Q.ratio_clauses('Operating spread means operating profit divided by revenue, measured the same way.')
        self.assertEqual(got, [(frozenset({'operating', 'profit'}), frozenset({'revenue'}))])
        both = Q.ratio_clauses('The spread switches from operating profit over revenue to net income over total assets.')
        self.assertEqual(both, [(frozenset({'operating', 'profit'}), frozenset({'revenue'})), (frozenset({'net', 'income'}), frozenset({'total', 'asset'}))])
        self.assertEqual(Q.ratio_clauses('Operating profit as a share of revenue was thin.'), [(frozenset({'operating', 'profit'}), frozenset({'revenue'}))])
        self.assertEqual(Q.ratio_clauses('The ratio of net income to total assets was low.'), [(frozenset({'net', 'income'}), frozenset({'total', 'asset'}))])
        # A span of years, a figure and a bare preposition are no formula.
        for text in ('The margin over the next ten years rises.', 'It rose 4.2% over 3.8% a year earlier.', 'Costs ran over budget.'):
            self.assertEqual(Q.ratio_clauses(text), [], text)
        self.assertTrue(Q._same_formula(got[0], (frozenset({'operating', 'profit', 'total'}), frozenset({'revenue'}))))
        self.assertFalse(Q._same_formula(got[0], both[1]))

    def test_the_notice_is_contradicted_only_by_a_sentence_about_the_report(self):
        from investmentideas import quality as Q
        for text in ('This report was written by a human analyst without AI.', 'The report was written without AI.',
                     'The valuation rests on non-public information.', 'We spoke to executives in private calls.',
                     'The research draws on non-public sources.'):
            self.assertTrue(Q.notice_contradictions(text), text)
        for text in ('Microsoft sells search without AI summaries.', 'Insider ownership is 1.2% of shares.', 'Acme sells private label goods.',
                     'A breach could expose confidential information.', 'The 10-K was written by the chief financial officer.',
                     'The chief executive said "we spoke to executives in private calls" in April 2026.', 'Acme sells hand-made goods.'):
            self.assertEqual(Q.notice_contradictions(text), [], text)

    def test_sheet_names_come_from_the_workbook(self):
        from investmentideas import quality as Q
        names = ['Cover', 'Summary', 'DCF', 'Valuation']
        self.assertTrue(Q.sheet_problems('The DCF sheet holds the flows.', names))
        self.assertTrue(Q.sheet_problems('The Valuation tab holds the value.', names))
        self.assertTrue(Q.sheet_problems('The Margin sheet holds the margins.', ()))       # a capitalised word after "the": a sheet by its look
        self.assertEqual(Q.sheet_problems('The balance sheet and the Balance sheet carry the debt.', names), [])
        self.assertEqual(Q.sheet_problems('A spread sheet and the cash flow statement.', names), [])

    def test_standing_claims_about_an_advantage(self):
        from investmentideas import quality as Q
        self.assertEqual(Q.polarity_claims('Acme holds a durable cost advantage over its rivals.')[0][2], 1)
        self.assertEqual(Q.polarity_claims('Acme does not hold a cost advantage.')[0][2], -1)
        self.assertEqual(Q.polarity_claims('Acme has no cost advantage.')[0][2], -1)
        for text in ('Acme has no cost advantage over Bolt Industries.', 'Acme held an advantage until 2019.', 'Acme has an advantage, but it is small.'):
            self.assertEqual(Q.polarity_claims(text), [], text)
        # An advantage "in pricing" is the pricing one, not the cost one.
        a, b = Q.polarity_claims('Acme has a cost advantage.')[0][1], Q.polarity_claims('Acme has no advantage in pricing.')[0][1]
        self.assertFalse(a <= b or b <= a)

    def test_the_modified_conclusion_labels_and_the_relative_pointers(self):
        from investmentideas import quality as Q
        for text in ('Final assessment: the value holds.', 'Executive summary: the value holds.', 'Overall conclusion: x', 'The final verdict: x'):
            self.assertTrue([c for c, _ in Q.style_problems(text) if c == 'banned-labels'], text)
        for text in ('As noted earlier, the margin is thin.', 'See the next section.', 'The exhibit below shows it.', 'Discussed above.',
                     'The figures are set out below.', 'The next section sets out the industry.'):
            self.assertTrue([c for c, _ in Q.style_problems(text) if c == 'prose-navigation'], text)
        for text in ('Earlier filings differ.', 'The final year is FY2036.', 'The following year the margin rose.'):
            self.assertEqual(Q.style_problems(text), [], text)

    def test_tilde_is_read_anywhere_but_in_a_web_address(self):
        from investmentideas import quality as Q
        for text in ('about ~$11B', 'about ~5%', 'the ~ten years', '~ half'):
            self.assertTrue(Q.REPORT_TILDE.search(text), text)
        self.assertIsNone(Q.REPORT_TILDE.search('see https://pages.stern.nyu.edu/~adamodar/pc'))
