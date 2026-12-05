from concurrent.futures import ThreadPoolExecutor

from tests.scenario_fixture import ScenarioCase


class HTTPFlowTests(ScenarioCase):
    def test_malformed_inputs_and_delivery_identity(self):
        arena = self.arena
        self.open_first()
        invalid = arena.request('POST', '/tick', body=b'{"beat": 1, "beat": 2}', expect=400)
        self.assertEqual(invalid['error']['code'], 'invalid_json')
        self.assertEqual(arena.request('GET', '/round_report?turn_id=R1&turn_id=R2', expect=400)['error']['code'], 'invalid_query')
        self.assertEqual(arena.report('R9', expect=404)['error']['code'], 'unknown_turn')
        self.assertEqual(arena.floor('mic-missing', expect=404)['error']['code'], 'unknown_mic_action')
        self.assertEqual(arena.action('other', 'pause', 'invalid-seat', expect=422)['error']['code'], 'invalid_seat')
        arena.clock(1, seal=True)
        fact = arena.capture('host', 1)
        wrong = dict(fact['delivery'], seat='judge')
        self.assertEqual(arena.post('receive_evidence', expect=404, **wrong)['error']['code'], 'unknown_fact')
        wrong = dict(fact['delivery'], fact_id=True)
        self.assertEqual(arena.post('receive_evidence', expect=422, **wrong)['error']['code'], 'invalid_integer')
        arena.deliver(arena.capture('judge', 1))
        unresolved = arena.tick(1)
        self.assertEqual(unresolved['charged'], 0)
        self.assertEqual(unresolved['beats'], [{'beat': 1, 'kind': 'unknown'}])
        self.assertEqual(arena.capture('host', 1), fact)
        arena.deliver(fact)
        self.assertEqual(arena.tick(1)['charged'], 1)

    def test_duplicate_opening_over_real_http(self):
        arena = self.arena
        arena.register()
        with ThreadPoolExecutor(max_workers=2) as executor:
            calls = [executor.submit(arena.open) for _ in range(2)]
            receipts = [call.result(timeout=8) for call in calls]
        self.assertEqual(receipts[0], receipts[1])
        self.assertEqual(arena.history(), [receipts[0]['opening']])
