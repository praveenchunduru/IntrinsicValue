"""Entirely fictional companies, disclosures and markets on one neutral operating model."""
import unittest

from investmentideas import competition, competition_sources, valuation
from tests.public_runner.test_valuation import plan


def layer(role, market, structure, leverage, **shares):
    return dict(role=role, market=market, structure=structure, leverage=leverage, **shares)


def move(actor, stage, quote, roles, action, constraint):
    event = dict(actor=actor, stage=stage, quote=quote, date='2026-05-20',
                 title=actor + ' operating update', url='https://example.org/' + actor.lower())
    return event, dict(roles=roles, action=action, constraint=constraint)


class CompetitionTransfer(unittest.TestCase):
    def evaluate(self, issuer, actions, case):
        model = plan()
        model.update(valuation_date='2026-06-01', market_price=25,
                     input_dates=dict(market_price=dict(observed_at='2026-05-29')))
        subject = dict(id='S1', source_tier='issuer_primary', title='Operating review',
                       url='https://issuer.example.org/review',
                       data=dict(published_on='2026-05-18', passage=issuer))
        rows = competition_sources.records([event for event, _ in actions], model['valuation_date'])
        sources = competition_sources.attach([subject], rows)
        moves = [dict(item, source=source['id']) for (_, item), source in zip(actions, sources[1:])]
        return competition.review(model, valuation.evaluate(model), sources,
                                  dict(case, moves=moves), issued_on='2026-06-02')

    def check_loss(self, report, first_year_ebit):
        self.assertEqual(report['issues'], [])
        stress = report['computed']['stress']
        self.assertAlmostEqual(stress['years'][0]['ebit_loss'], first_year_ebit)
        # One year only, 25% tax, 10% discount rate and 100m diluted shares.
        self.assertAlmostEqual(stress['loss_per_share'], first_year_ebit * .75 / 1.10 / 100_000_000)
        return report['markdown']

    def test_waste_collection_large_buyer_has_no_second_permitted_outlet(self):
        issuer = ('One hospital network supplies 60% of sales. Local rules require treatment within '
                  'one day. A second outlet takes two days by road. Our permit lists no new applicants.')
        actions = [
            move('NorthKiln', 'observed', 'NorthKiln processed 45% and AshYard 30% of county tons in 2025.',
                 ['direct'], 'The nearest rival processes waste across the pass.',
                 'Trucks cannot cross the pass and return before the deadline.'),
            move('WardGroup', 'shipped', 'Our AI sorter now separates recyclable material at six hospitals.',
                 ['adjacent', 'ai'], 'The buyer reduces the tonnage it sends for treatment.',
                 'Sorting cannot eliminate regulated waste.'),
            move('SteamBox', 'withdrawn', 'We withdrew our on-site sterilization application.',
                 ['substitute'], 'The on-site option lost its permit bid.',
                 'The filing gives no alternative treatment date.')]
        case = dict(
            job='Hospitals must dispose of waste daily or arrange treatment at the hospital [S1].',
            layers=[
                layer('input', 'County permits in 2025', 'No further permit application is on file [S1].',
                      'Existing operators can sell capacity while entrants wait for permission [S4].'),
                layer('offer', 'County tons treated in 2025', 'Two plants processed three quarters [S2].',
                      'The county includes sites beyond the hospital delivery limit [S1].',
                      market_shares_pct={'NorthKiln':45, 'AshYard':30},
                      share_basis='Share of county tons actually treated during 2025 [S2].'),
                layer('buyer', 'Hospital network contracts in 2025',
                      'A single account supplies 60% of sales. Total county purchasing is unknown [S1].',
                      'The network can sort at source but cannot switch the remaining tons within a day [S1][S3].')],
            gaps={'startup':'No new permit applicants appear. Check the next register for a local applicant [S1].'},
            ai_loss='Better sorting could remove billable tons at six hospitals [S3].',
            ai_offset='Sorting could free capacity to treat higher priced waste at the licensed plant [S1][S3].',
            next_move='A fresh on-site permit application would reopen the disposal choice [S4].',
            stress=dict(source='S3', driver='diversion', exposure=.60, penetration=.10, loss_rate=.30,
                        start_year=1, years=1, review_by='2027-03-01',
                        basis='Stress one year of the anchor account losing a tenth of tons at 30% contribution [S1].',
                        overlap='Exclude lost tonnage from the separate capacity scenario.',
                        indicator='County filings show a 10% decline in regulated hospital tons.',
                        decision='Reduce expected treatment volume at the next contract renewal.'))
        report = self.evaluate(issuer, actions, case)
        text = self.check_loss(report, 18_900_000)
        self.assertIn('cannot switch the remaining tons', text)
        self.assertIn('Withdrawn', text)
        shares = report['computed']['concentration']
        self.assertEqual(shares['County tons treated in 2025'], dict(coverage=75, lower=2925, upper=3550))
        self.assertIsNone(shares['Hospital network contracts in 2025'])
        case['layers'][1]['market_shares_pct']['AshYard'] = 54
        self.assertTrue(self.evaluate(issuer, actions, case)['issues'])
        case['layers'][1]['market_shares_pct']['AshYard'] = 45
        self.assertTrue(self.evaluate(issuer, actions, case)['issues'])
        case['layers'][1]['market_shares_pct']['AshYard'] = 30
        case['stress']['source'] = 'S4'
        self.assertTrue(self.evaluate(issuer, actions, case)['issues'])
        case['stress']['source'] = 'S3'
        case['gaps']['startup'] = 'There are no startups and there never will be.'
        self.assertTrue(self.evaluate(issuer, actions, case)['issues'])

    def test_independent_music_new_intermediary_can_charge_without_taking_a_license(self):
        issuer = ('Half of royalties come from short video placements. Rights checks delay clearance. '
                  'Exclusive writers cannot license their masters directly for two years.')
        actions = [
            move('CueDesk', 'shipped', 'Our editor charges a 4% placement fee on each license it clears.',
                 ['adjacent'], 'An editor now takes a fee before forwarding the royalty.',
                 'Rights owners can refuse the terms and lose access to the editor.'),
            move('TrackSeed', 'pilot', 'We are testing AI music generation with two video producers.',
                 ['startup', 'ai'], 'Small producers can generate a temporary score.',
                 'The trial gives no evidence of paid final placements.'),
            move('ScoreRoom', 'observed', 'Studios booked our composers for bespoke replacement tracks.',
                 ['direct', 'substitute'], 'A commissioned work replaces a catalog license.',
                 'Custom recording takes longer than clearing a catalog track.')]
        case = dict(
            job='Video producers license a track or commission music within the production budget [S1][S4].',
            layers=[
                layer('input', 'UK writers contracted in 2025', 'The number of available writers is unknown [S1].',
                      'Exclusive contracts keep writers from bypassing the catalog for two years [S1].'),
                layer('offer', 'UK video placements in 2025', 'No comparable commissioned track count exists [S4].',
                      'Studios can hire composers if launch dates allow custom recording [S4].'),
                layer('channel', 'UK editor placements in 2025', 'The editor discloses fees and omits its share [S2].',
                      'The editor can redirect demand until a producer insists on a specific song [S2].'),
                layer('buyer', 'UK production contracts in 2025', 'Two trials tell us little about total demand [S3].',
                      'Studios can commission music but forgo exclusive masters [S1][S4].')],
            next_move='A published commercial license would make generated tracks a stronger substitute [S3].',
            ai_loss='Generated background tracks could replace anonymous catalog cuts [S3].',
            ai_offset='Automated rights checks could let the catalog clear placements before filming ends [S1].',
            stress=dict(source='S2', driver='fee', exposure=.5, penetration=.25, loss_rate=.04,
                        start_year=1, years=1, review_by='2027-03-01',
                        basis='Assume a quarter of video royalties incur the published fee for one season [S1][S2].',
                        overlap='Hold placements constant and exclude losses to commissioned tracks.',
                        indicator='The published royalty statement shows a 4% drop in net receipts per placement.',
                        decision='Reduce expected net royalties per placement until the fee is renegotiated.'))
        report = self.evaluate(issuer, actions, case)
        text = self.check_loss(report, 5_250_000)
        self.assertIn('Fee sensitivity', text)
        self.assertIn('Limited test', text)
        self.assertTrue(all(v is None for v in report['computed']['concentration'].values()))
        case['stress']['source'] = 'S3'
        self.assertTrue(self.evaluate(issuer, actions, case)['issues'])

    def test_compressor_maintenance_in_house_option_can_lower_price_without_losing_orders(self):
        issuer = ('Field maintenance is 40% of sales. Warranty work requires an approved technician. '
                  'Our dispatch staff use diagnostic alerts to combine service visits.')
        actions = [
            move('BayPlant', 'observed', 'Our staff now perform routine checks on ten compressors.',
                 ['substitute', 'adjacent'], 'A plant has trained its own maintenance crew.',
                 'The crew cannot sign warranty certificates.'),
            move('PulseFoundry', 'shipped', 'Our new AI monitor sends fault alerts to equipment service teams.',
                 ['startup', 'ai'], 'The monitor gives technicians a list of likely faults.',
                 'A technician must still verify the repair.'),
            move('RotorFix', 'observed', 'We renewed annual service contracts with a 2% price reduction.',
                 ['direct'], 'The competing service network discounted renewals.',
                 'The announcement omits the number of machines per contract.')]
        case = dict(
            job='Plant managers can renew field service or assign inspections to their own crews [S1][S2].',
            layers=[
                layer('input', 'Gulf maintenance credentials in 2025', 'Worker counts by credential are unknown [S1].',
                      'An approved technician can move between employers while plants wait for certification [S1].'),
                layer('offer', 'Gulf service visits in 2025', 'Contract counts cannot establish visit shares [S4].',
                      'Independent crews can inspect but cannot certify a warranty repair [S1][S2].'),
                layer('buyer', 'Gulf compressor fleets in 2025', 'One plant discloses only ten machines [S2].',
                      'The plant can insource routine visits and negotiate a lower annual price [S2][S4].')],
            next_move='Crew certification could move warranty work in house. Watch the approved roster [S1][S2].',
            ai_loss='Faster diagnosis may reduce paid callouts for minor faults [S3].',
            ai_offset='Bundling trips lets the incumbent cut fuel use while retaining warranty fees [S1][S3].',
            stress=dict(source='S4', driver='discount', exposure=.4, penetration=.5, loss_rate=.02,
                        start_year=1, years=1, review_by='2027-03-01',
                        basis='Assume half of field contracts renew this year at the competing discount [S1][S4].',
                        overlap='Do not add a lost callout on the discounted machines.',
                        indicator='The annual report shows service revenue per contract down 2%.',
                        decision='Lower renewal prices and keep the forecast customer count unchanged.'))
        text = self.check_loss(self.evaluate(issuer, actions, case), 4_200_000)
        self.assertIn('Discount sensitivity', text)
        self.assertIn('Bundling trips', text)
        self.assertIn('in house', text)
        case['ai_offset'] = case['ai_loss']
        self.assertTrue(self.evaluate(issuer, actions, case)['issues'])
