from tests.scenario_fixture import (
    TIMING_PATHS, ScenarioCase, checked_scenario, kinds, late_schedule, show_late,
)


class TimingTests(ScenarioCase):
    def test_v4_two_chargeable_beats_and_clock_rejections(self):
        arena = self.arena
        self.open_first()
        opening = arena.tick(0)
        self.assertEqual((opening['through_beat'], opening['charged'], kinds(opening)), (0, 0, []))
        self.assertEqual(arena.capture('judge', 0, expect=409)['error']['code'], 'outside_turn')
        first, _ = arena.step(1)
        self.assertEqual(first['status'], 'running')
        self.assertEqual(first['charged'], 1)
        self.assertTrue(first['mic_open'])
        for value in (True, 1.5, -1, '2'):
            with self.subTest(value=value):
                self.assertEqual(arena.tick(value, expect=422)['error']['code'], 'invalid_integer')
        self.assertEqual(arena.tick(0, expect=409)['error']['code'], 'clock_reversed')
        self.assertEqual(arena.tick(20, 'unknown', expect=404)['error']['code'], 'unknown_turn')
        self.assertEqual(arena.report()['timing']['beats'], first['beats'])
        self.assertEqual([action['kind'] for action in arena.history()], ['open'])
        final, _ = arena.step(2)
        self.assertEqual(final, arena.tick(2))
        self.assertEqual(arena.floor(final['cutoff']['action_id']), final['cutoff'])
        checked_scenario(
            'v4', input={'opening_beat': 0, 'quota': 2, 'no_pauses': [1, 2]},
            expected=['final', ['charged', 'charged'], 2, 2],
            actual=[final['status'], kinds(final), final['charged'], final['business_end_beat']],
            downstream_expected=[False, 2, ['open', 'cut']],
            downstream_actual=[final['mic_open'], final['cutoff']['beat'], [a['kind'] for a in arena.history()]],
            code_paths=TIMING_PATHS,
            oracle='开麦拍不计费，第1与第2拍各扣1，因此第2拍达额并实际切麦。',
        )

    def test_v5_complete_overlap(self):
        arena = self.arena
        self.open_first()
        arena.step(1)
        arena.step(2, actions=(('judge', 'pause', 'j-start'),))
        overlap, facts = arena.step(3, actions=(('host', 'pause', 'h-start'),))
        self.assertTrue(facts['judge']['paused'] and facts['host']['paused'])
        self.assertEqual([item for item in overlap['beats'] if item['beat'] == 3], [{'beat': 3, 'kind': 'paused'}])
        fourth, _ = arena.step(4, actions=(('judge', 'resume', 'j-resume'),))
        self.assertEqual((fourth['charged'], fourth['possible_charged'], fourth['status']), (1, 1, 'running'))
        result, recovered = arena.step(5, actions=(('host', 'resume', 'h-resume'),))
        self.assertEqual(recovered['host']['operation']['accepted_beat'], 5)
        self.assertFalse(recovered['host']['paused'])
        self.assertEqual(arena.deliver(facts['host']), arena.deliver(facts['host']))
        self.assertEqual(arena.tick(5), result)
        checked_scenario(
            'v5', input={'quota': 2, 'judge_paused_beats': [2, 3], 'host_paused_beats': [3, 4]},
            expected=[['charged', 'paused', 'paused', 'paused', 'charged'], 2, 5],
            actual=[kinds(result), result['charged'], result['business_end_beat']],
            downstream_expected=[5, ['open', 'cut']],
            downstream_actual=[result['cutoff']['beat'], [item['kind'] for item in arena.history()]],
            code_paths=TIMING_PATHS,
            oracle='手算两个暂停区间的并集为2、3、4，第二个可发言拍为第5拍。',
        )

    def test_v6_overlap_late_and_reverse(self):
        arena = self.arena
        self.open_first()
        during, before, third, fourth = late_schedule(arena, overlap=True)
        self.assertEqual(before['status'], 'pending', 'EARLY_CUTOFF_BEAT_4')
        self.assertTrue(before['mic_open'], 'EARLY_CUTOFF_BEAT_4')
        self.assertEqual(arena.report()['cutoff'], None, 'EARLY_CUTOFF_BEAT_4')
        self.assertEqual([a['kind'] for a in arena.history()], ['open'], 'EARLY_CUTOFF_BEAT_4')
        self.assertEqual(kinds(during), ['charged', 'paused'])
        self.assertEqual(kinds(before), ['charged', 'paused', 'paused', 'unknown'])
        _, fifth = arena.step(5, actions=(('host', 'resume', 'host-resume'),), hold=('host',), reconcile=False)
        waiting = arena.tick(6)
        self.assertEqual(waiting['status'], 'pending')
        received = arena.deliver(fifth['host'])
        self.assertEqual((received['accepted_beat'], received['operation_ordinal'], received['paused']), (5, 2, False))
        self.assertEqual(arena.report()['timing']['business_end_beat'], None)
        older = arena.deliver(fourth)
        self.assertEqual((older['beat'], older['accepted_beat'], older['operation_ordinal'], older['paused']), (4, 3, 1, True))
        arena.deliver(third)
        final = arena.tick(6)
        self.assertEqual(kinds(final), ['charged', 'paused', 'paused', 'paused', 'charged'])
        self.assertEqual((final['business_end_beat'], final['cutoff']['beat']), (5, 6))
        self.assertEqual(arena.report()['actual_cut_beat'], 6)
        self.assertEqual([a['kind'] for a in arena.history()], ['open', 'cut'])

    def test_v6_empty_fact_same_clock(self):
        arena = self.arena
        self.open_first()
        during, before, _, fourth = late_schedule(arena, overlap=False)
        self.assertEqual(kinds(during), ['charged', 'paused'])
        self.assertEqual(kinds(before), ['charged', 'paused', 'paused', 'unknown'])
        self.assertEqual(before['status'], 'pending')
        self.assertTrue(before['mic_open'])
        self.assertEqual(arena.report()['timing']['business_end_beat'], None)
        waiting = arena.tick(6)
        self.assertEqual(waiting['status'], 'pending')
        self.assertIsNone(fourth['operation'])
        self.assertFalse(fourth['paused'])
        received = arena.deliver(fourth)
        self.assertEqual((received['beat'], received['paused'], received['accepted_beat']), (4, False, None))
        final = arena.tick(6)
        self.assertEqual(received, arena.deliver(fourth))
        self.assertEqual(final, arena.tick(6))
        self.assertEqual(arena.floor(final['cutoff']['action_id']), final['cutoff'])
        show_late(before, waiting, final, arena.history())
        arena.reopen()
        report = arena.report()
        self.assertEqual((report['business_end_beat'], report['actual_cut_beat']), (4, 6))
        self.assertEqual(arena.deliver(fourth), received)
        self.assertEqual(arena.tick(6), final)
        self.assertEqual(arena.floor(final['cutoff']['action_id']), final['cutoff'])
        self.assertEqual(arena.history(), [final['opening'], final['cutoff']])

    def test_v6_decisive_before_exact_and_history_only(self):
        arena = self.arena
        self.open_first()
        first, held = arena.step(1, hold=('host',))
        self.assertEqual(first['status'], 'running')
        second, _ = arena.step(2)
        self.assertEqual((second['status'], second['possible_end_beat'], second['proven_end_beat']), ('pending', 2, None))
        stopped, _ = arena.step(3)
        self.assertEqual(stopped['status'], 'exhausted_pending')
        self.assertEqual([stopped['possible_end_beat'], stopped['proven_end_beat']], [2, 3])
        self.assertFalse(stopped['mic_open'])
        self.assertIsNone(stopped['business_end_beat'])
        self.assertEqual(stopped['cutoff']['beat'], 3)
        self.assertEqual(arena.report()['status'], 'in_progress')
        self.assertEqual(arena.report()['cutoff'], stopped['cutoff'])
        self.assertEqual(arena.open('R2', 'open-2')['opening']['beat'], 3)
        second_turn, _ = arena.step(4, turn='R2')
        self.assertEqual(arena.capture('host', 4, expect=409)['error']['code'], 'outside_turn')
        arena.deliver(held['host'])
        final = arena.tick(4)
        self.assertEqual(kinds(final), ['charged', 'charged'])
        self.assertEqual((final['through_beat'], final['business_end_beat']), (2, 2))
        self.assertEqual(final['cutoff'], stopped['cutoff'])
        self.assertEqual(arena.history(), [stopped['opening'], stopped['cutoff']])
        self.assertEqual(arena.tick(4, 'R2'), second_turn)
