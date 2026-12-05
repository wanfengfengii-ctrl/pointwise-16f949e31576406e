from tests.scenario_fixture import ScenarioCase, checked_scenario, kinds


class DesksTests(ScenarioCase):
    def test_v3_isolated_resume_and_original_receipt(self):
        arena = self.arena
        self.open_first()
        arena.clock(1, seal=False)
        self.assertEqual(arena.action('host', 'resume', 'initial', expect=409)['error']['code'], 'no_active_pause')
        judge = arena.action('judge', 'pause', 'judge-start')
        rejected = arena.action('host', 'resume', 'invalid-resume', expect=409)
        self.assertEqual(arena.operation('invalid-resume', expect=404)['error']['code'], 'unknown_operation')
        host = arena.action('host', 'pause', 'host-start')
        self.assertEqual(judge['ordinal'], 1)
        self.assertEqual(arena.action('judge', 'pause', 'judge-repeat', expect=409)['error']['code'], 'already_paused')
        self.assertEqual(arena.action('host', 'pause', 'judge-start', expect=409)['error']['code'], 'operation_conflict')
        self.assertEqual(arena.action('judge', 'resume', 'judge-start', expect=409)['error']['code'], 'operation_conflict')
        arena.clock(1, seal=True)
        arena.deliver(arena.capture('judge', 1))
        timing = arena.tick(1)
        checked_scenario(
            'v3', input={'judge': 'paused', 'host_request': 'resume without a pause'},
            expected=['no_active_pause', 1, True],
            actual=[rejected['error']['code'], host['ordinal'], arena.operation('judge-start')['paused']],
            downstream_expected=['paused'], downstream_actual=kinds(timing),
            code_paths=['desks/resume.py', 'desks/journal.py', 'desks/receipts.py', 'timing/allowance.py'],
            oracle='裁判的首笔暂停有效，主持无恢复资格，主持随后首次合法动作应为原序1。',
        )
        arena.clock(2, seal=False)
        resumed = arena.action('host', 'resume', 'host-resume')
        self.assertEqual((resumed['ordinal'], resumed['accepted_beat'], resumed['paused']), (2, 2, False))
        self.assertEqual(arena.action('host', 'pause', 'host-start'), host)
        self.assertEqual(arena.operation('host-start'), host)
        self.assertEqual(arena.action('judge', 'pause', 'judge-start'), judge)
        self.assertEqual(arena.action('host', 'resume', 'host-resume'), resumed)

    def test_same_beat_uses_formal_order_and_cannot_reopen(self):
        arena = self.arena
        self.open_first()
        arena.clock(1, seal=False)
        pause = arena.action('judge', 'pause', 'pause-1')
        resume = arena.action('judge', 'resume', 'resume-1')
        self.assertEqual([pause['ordinal'], resume['ordinal']], [1, 2])
        self.assertEqual(arena.capture('judge', 1, expect=409)['error']['code'], 'unsealed_beat')
        arena.clock(1, seal=True)
        self.assertEqual(arena.clock(1, seal=False)['sealed_through'], 1)
        self.assertEqual(arena.action('judge', 'pause', 'too-late', expect=409)['error']['code'], 'sealed_beat')
        fact = arena.capture('judge', 1)
        self.assertFalse(fact['paused'])
        self.assertEqual(fact['operation'], resume)
        arena.deliver(fact)
        arena.deliver(arena.capture('host', 1))
        self.assertEqual(kinds(arena.tick(1)), ['charged'])
        self.assertEqual(arena.operation('too-late', expect=404)['error']['code'], 'unknown_operation')
