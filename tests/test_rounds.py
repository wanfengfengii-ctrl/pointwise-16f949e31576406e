from tests.scenario_fixture import ScenarioCase, checked_scenario


class RoundsTests(ScenarioCase):
    def test_v1_first_opening_and_registration_replay(self):
        arena = self.arena
        rules = arena.register()
        first = arena.open()
        retry = arena.open()
        self.assertEqual(arena.register(), rules)
        self.assertEqual(retry, first)
        self.assertEqual(first['opening'], arena.floor(first['opening']['action_id']))
        checked_scenario(
            'v1', input={'turn': 'R1', 'quota': 2, 'repeated_request': 'open-1'},
            expected=[2, 0, True], actual=[first['quota'], first['opening']['beat'], first == retry],
            downstream_expected=['open'], downstream_actual=[item['kind'] for item in arena.history()],
            code_paths=['rounds/registration.py', 'rounds/opening.py', 'floor/opening.py'],
            oracle='第一轮只开一次，场钟初始为0，重投应原样领取首执。',
        )

    def test_v1_quota_and_rule_validation(self):
        arena = self.arena
        for index, value in enumerate((None, True, 0, -1, '2', 2.0)):
            with self.subTest(value=value):
                session = f'bad-{index}'
                invalid = arena.post('register_session', session_id=session, expect=422,
                                     turns=[{'turn_id': 'R1', 'speaker': '林岚', 'quota': value}])
                self.assertEqual(invalid['error']['code'], 'invalid_integer')
                absent = arena.post('open_round', session_id=session, turn_id='R1', request_id='x', expect=404)
                self.assertEqual(absent['error']['code'], 'unknown_session')
        for turns in ([], [{'turn_id': 'R1', 'speaker': '林岚'}], [arena.sample['turns'][0]] * 2):
            with self.subTest(turns=turns):
                arena.post('register_session', session_id='bad-rules', turns=turns, expect=422)
        initial = arena.register()
        changed = [dict(item) for item in arena.sample['turns']]
        changed[0]['quota'] = 3
        conflict = arena.post('register_session', session_id=arena.session_id, turns=changed, expect=409)
        self.assertEqual(conflict['error']['code'], 'rules_conflict')
        self.assertEqual(arena.register(), initial)

    def test_v2_only_next_turn_after_actual_cutoff(self):
        arena = self.arena
        arena.register()
        self.assertEqual(arena.open('R2', 'open-2', expect=409)['error']['code'], 'wrong_turn')
        first = arena.open()
        rejected = arena.open('R2', 'open-2', expect=409)
        self.assertTrue(arena.report()['mic_open'])
        self.assertEqual(arena.floor(first['opening']['action_id'], 'R2', expect=404)['error']['code'], 'unknown_mic_action')
        checked_scenario(
            'v2', input={'open': 'R1', 'requested': 'R2'},
            expected='previous_mic_open', actual=rejected['error']['code'],
            downstream_expected=[['open'], []],
            downstream_actual=[[item['kind'] for item in arena.history()], arena.history('R2')],
            code_paths=['rounds/advance.py', 'rounds/lineup.py', 'floor/history.py'],
            oracle='第二轮的前序轮还只有开麦，没有切麦。',
        )
        arena.step(1)
        stopped, _ = arena.step(2)
        self.assertFalse(stopped['mic_open'])
        second = arena.open('R2', 'open-2')
        self.assertEqual(second['opening']['beat'], 2)
        self.assertEqual(arena.open(), first)
        self.assertEqual(arena.open('R2', 'open-1', expect=409)['error']['code'], 'opening_conflict')
        self.assertEqual(arena.open('R2', 'new-id', expect=409)['error']['code'], 'already_opened')
        self.assertEqual([item['kind'] for item in arena.history()], ['open', 'cut'])
        self.assertEqual(arena.history('R2'), [second['opening']])
