from tests.scenario_fixture import RECORD_PATHS, ScenarioCase, checked_scenario, show_book


class RecordsTests(ScenarioCase):
    def test_v7_no_book_until_all_lineup_reports_are_final(self):
        arena = self.arena
        self.open_first()
        arena.step(1)
        arena.step(2)
        first = arena.report()
        self.assertEqual(first['status'], 'final')
        missing = arena.book(expect=409)
        checked_scenario(
            'v7', input={'first_turn': 'final', 'second_turn': 'not opened'},
            expected='unfinished_turn', actual=missing['error']['code'],
            downstream_expected=[first, None, []],
            downstream_actual=[arena.report(), arena.report('R2')['timing'], arena.history('R2')],
            code_paths=RECORD_PATHS + ['rounds/lineup.py'],
            oracle='固定第一轮之外，赛制还有未开麦的第二轮，拒签后第一轮原报告仍可查。',
        )
        arena.open('R2', 'open-2')
        _, held = arena.step(3, turn='R2', hold=('host',))
        arena.step(4, turn='R2')
        cut, _ = arena.step(5, turn='R2')
        self.assertEqual(cut['status'], 'exhausted_pending')
        self.assertEqual(arena.report('R2')['status'], 'in_progress')
        self.assertEqual(arena.book(expect=409)['error']['code'], 'unfinished_turn')
        self.assertEqual(arena.report(), first)
        arena.deliver(held['host'])
        final = arena.tick(5, 'R2')
        self.assertEqual((final['business_end_beat'], final['cutoff']['beat']), (4, 5))
        self.assertEqual([r['turn_id'] for r in arena.book()['rounds']], ['R1', 'R2'])

    def test_v8_book_uses_each_turns_action_identity_and_reopens(self):
        arena = self.arena
        first_open = self.open_first()['opening']
        arena.step(1, actions=(('judge', 'pause', 'pause-r1'),))
        arena.step(2, actions=(('judge', 'resume', 'resume-r1'),))
        first, _ = arena.step(3)
        second_open = arena.open('R2', 'open-2')['opening']
        arena.step(4, turn='R2')
        second, _ = arena.step(5, turn='R2')
        first_cut = arena.floor(first['cutoff']['action_id'])
        second_cut = arena.floor(second['cutoff']['action_id'], 'R2')
        # The first assembly of both reports happens after both rounds have finished.
        book = arena.book()
        self.assertEqual([r['opening'] for r in book['rounds']], [first_open, second_open])
        self.assertEqual([r['business_end_beat'] for r in book['rounds']], [3, 5])
        self.assertEqual([r['actual_cut_beat'] for r in book['rounds']], [3, 5])
        self.assertEqual([a['ordinal'] for a in (first_open, first_cut, second_open, second_cut)], [1, 2, 3, 4])
        self.assertEqual(arena.floor(second_cut['action_id'], expect=404)['error']['code'], 'unknown_mic_action')
        arena.reopen()
        for turn, original_open, original_cut in (('R1', first_open, first_cut), ('R2', second_open, second_cut)):
            with self.subTest(turn=turn):
                self.assertEqual(arena.floor(original_open['action_id'], turn), original_open)
                self.assertEqual(arena.floor(original_cut['action_id'], turn), original_cut)
        self.assertEqual(arena.report(), book['rounds'][0])
        self.assertEqual(arena.report('R2'), book['rounds'][1])
        show_book(book, first_cut, second_cut, arena.book())
