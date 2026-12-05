from tests.scenario_fixture import Arena, ScenarioCase


class ReopenTests(ScenarioCase):
    def test_reinitialize_keeps_user_session_clock_and_unsent_fact(self):
        user_sample = {'session_id': 'community-final', 'turns': [
            {'turn_id': 'R1', 'speaker': '宋乔', 'quota': 3},
        ]}
        with Arena(user_sample) as arena:
            registered = arena.register()
            opening = arena.open()
            before, packets = arena.step(1, hold=('host',))
            arena.clock(2, seal=False)
            pause = arena.action('host', 'pause', 'original-pause')
            arena.reopen()
            changed = {'session_id': arena.session_id, 'turns': [{'turn_id': 'R1', 'speaker': '其他', 'quota': 2}]}
            self.assertEqual(arena.post('register_session', expect=409, **changed)['error']['code'], 'rules_conflict')
            self.assertEqual(arena.register(), registered)
            self.assertEqual(arena.open(), opening)
            self.assertEqual(arena.report()['speaker'], '宋乔')
            self.assertEqual(arena.report()['timing']['beats'], before['beats'])
            self.assertEqual(arena.operation('original-pause'), pause)
            self.assertEqual(arena.clock(1, seal=True, expect=409)['error']['code'], 'clock_reversed')
            self.assertEqual(arena.clock(2, seal=False)['sealed_through'], 1)
            self.assertEqual(arena.capture('host', 1), packets['host'])
            arena.deliver(packets['host'])
            arena.clock(2, seal=True)
            arena.deliver(arena.capture('host', 2))
            result = arena.tick(2)
            self.assertEqual(result['beats'], [{'beat': 1, 'kind': 'charged'}, {'beat': 2, 'kind': 'paused'}])
            self.assertTrue(result['mic_open'])
