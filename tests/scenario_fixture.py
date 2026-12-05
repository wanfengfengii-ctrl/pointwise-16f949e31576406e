import argparse
import json
import tempfile
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode

from rounds.http_service import serve


SAMPLE_PATH = Path(__file__).resolve().parents[1] / 'examples' / 'session.json'
TIMING_PATHS = [
    'desks/evidence.py', 'timing/coverage.py', 'timing/allowance.py',
    'timing/deadline.py', 'timing/reconcile.py', 'floor/cutoff.py',
]
RECORD_PATHS = ['records/provenance.py', 'records/round_report.py', 'records/session.py']


def load_sample(path=SAMPLE_PATH):
    return json.loads(Path(path).read_text(encoding='utf-8'))


class Arena:
    def __init__(self, sample=None):
        self.sample = load_sample() if sample is None else sample
        self.session_id = self.sample['session_id']
        self.directory = tempfile.TemporaryDirectory(prefix='debate-timing-')
        self.database = Path(self.directory.name) / 'debate.sqlite3'
        self.server = None
        self.thread = None
        try:
            self.start()
        except BaseException:
            self.close()
            raise

    def start(self):
        self.server = serve(self.database)
        try:
            self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.02})
            self.thread.start()
        except BaseException:
            self.server.server_close()
            self.server = self.thread = None
            raise

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join()
            self.server = self.thread = None

    def close(self):
        try:
            self.stop()
        finally:
            self.directory.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def reopen(self):
        self.stop()
        self.start()

    def request(self, method, target, *, body=None, expect=200):
        headers = {} if body is None else {'Content-Type': 'application/json'}
        with closing(HTTPConnection('127.0.0.1', self.server.server_port, timeout=6)) as client:
            client.request(method, target, body=body, headers=headers)
            response = client.getresponse()
            data = response.read()
            if response.status != expect:
                raise AssertionError(f'{method} {target}: expected HTTP {expect}, got {response.status}: {data!r}')
            if response.getheader('Content-Type') != 'application/json; charset=utf-8':
                raise AssertionError('service did not return JSON')
            return json.loads(data)

    def post(self, path, *, expect=200, **fields):
        return self.request('POST', '/' + path, body=json.dumps(fields).encode(), expect=expect)

    def get(self, path, *, expect=200, **fields):
        return self.request('GET', '/' + path + '?' + urlencode(fields), expect=expect)

    def register(self, *, expect=200):
        return self.post('register_session', expect=expect, **self.sample)

    def open(self, turn='R1', request='open-1', *, expect=200):
        return self.post('open_round', session_id=self.session_id, turn_id=turn, request_id=request, expect=expect)

    def clock(self, beat, *, seal, expect=200):
        return self.post('clock', session_id=self.session_id, beat=beat, seal=seal, expect=expect)

    def action(self, seat, action, operation_id, *, turn='R1', expect=200):
        return self.post('pause_action', session_id=self.session_id, turn_id=turn,
                         seat=seat, action=action, operation_id=operation_id, expect=expect)

    def operation(self, operation_id, turn='R1', *, expect=200):
        return self.get('desk_operation', session_id=self.session_id, turn_id=turn,
                        operation_id=operation_id, expect=expect)

    def capture(self, seat, beat, turn='R1', *, expect=200):
        return self.post('hand_back_facts', session_id=self.session_id, turn_id=turn,
                         seat=seat, beat=beat, expect=expect)

    def deliver(self, package, *, expect=200):
        return self.post('receive_evidence', expect=expect, **package['delivery'])

    def tick(self, beat, turn='R1', *, expect=200):
        return self.post('tick', session_id=self.session_id, turn_id=turn, beat=beat, expect=expect)

    def step(self, beat, *, turn='R1', actions=(), hold=(), reconcile=True):
        self.clock(beat, seal=False)
        for seat, action, operation_id in actions:
            self.action(seat, action, operation_id, turn=turn)
        self.clock(beat, seal=True)
        packages = {}
        for seat in ('judge', 'host'):
            package = self.capture(seat, beat, turn)
            packages[seat] = package
            if seat not in hold:
                self.deliver(package)
        return self.tick(beat, turn) if reconcile else None, packages

    def history(self, turn='R1'):
        return self.get('floor_history', session_id=self.session_id, turn_id=turn)['actions']

    def floor(self, action_id, turn='R1', *, expect=200):
        return self.get('floor_event', session_id=self.session_id, turn_id=turn, action_id=action_id, expect=expect)

    def report(self, turn='R1', *, expect=200):
        return self.get('round_report', session_id=self.session_id, turn_id=turn, expect=expect)

    def book(self, *, expect=200):
        return self.post('close_session', session_id=self.session_id, expect=expect)


class ScenarioCase(unittest.TestCase):
    def setUp(self):
        self.arena = Arena()
        self.addCleanup(self.arena.close)

    def open_first(self):
        self.arena.register()
        return self.arena.open()


def checked_scenario(case_id, *, input, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    if expected != actual or downstream_expected != downstream_actual:
        raise AssertionError(
            f'{case_id}: {actual!r} != {expected!r} or downstream '
            f'{downstream_actual!r} != {downstream_expected!r}'
        )
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id, 'input': input, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': code_paths, 'oracle': oracle,
    }, ensure_ascii=False, separators=(',', ':')))


def kinds(timing):
    return [item['kind'] for item in timing['beats']]


def late_schedule(arena, *, overlap):
    arena.step(1)
    during, _ = arena.step(2, actions=(('judge', 'pause', 'judge-pause'),), hold=('host',))
    actions = (('host', 'pause', 'host-pause'),) if overlap else ()
    _, third = arena.step(3, actions=actions, hold=('host',))
    before, fourth = arena.step(4, actions=(('judge', 'resume', 'judge-resume'),), hold=('host',))
    return during, before, third['host'], fourth['host']


def show_late(before, waiting, final, history):
    checked_scenario(
        'v6', input={'quota': 2, 'judge_pause': [2, 3], 'host_pause': [], 'delivered_at': 6},
        expected=['pending', 1, 'pending', 4, ['charged', 'paused', 'paused', 'charged']],
        actual=[before['status'], before['charged'], waiting['status'], final['business_end_beat'], kinds(final)],
        downstream_expected=[True, True, False, 6, ['open', 'cut']],
        downstream_actual=[before['mic_open'], waiting['mic_open'], final['mic_open'], final['cutoff']['beat'],
                           [action['kind'] for action in history]],
        code_paths=TIMING_PATHS,
        oracle='第1拍为第一扣，裁判豁免第2、3拍。第4拍两席均未暂停的事实第6拍才到。',
    )


def show_book(book, first_cut, second_cut, reopened):
    checked_scenario(
        'v8', input={'lineup': ['R1', 'R2'], 'quota': [2, 2]},
        expected=['closed', ['R1', 'R2']],
        actual=[book['status'], [report['turn_id'] for report in book['rounds']]],
        downstream_expected=[first_cut, second_cut, True],
        downstream_actual=[book['rounds'][0]['cutoff'], book['rounds'][1]['cutoff'], reopened == book],
        code_paths=RECORD_PATHS + ['floor/receipts.py'],
        oracle='逐轮比对现场按原动作号读取的首执，再按已登记轮序在重开后比对同册。',
    )


def demo(sample):
    with Arena(sample) as arena:
        arena.register()
        opening = arena.open()
        if arena.open() != opening:
            raise AssertionError('first opening receipt changed')
        rejected = arena.open('R2', 'open-2', expect=409)
        if rejected['error']['code'] != 'previous_mic_open' or arena.history('R2'):
            raise AssertionError('second turn could open before the first cutoff')
        _, before, _, fourth = late_schedule(arena, overlap=False)
        waiting = arena.tick(6)
        arena.deliver(fourth)
        first = arena.tick(6)
        show_late(before, waiting, first, arena.history())
        fixed = arena.report()
        if arena.book(expect=409)['error']['code'] != 'unfinished_turn':
            raise AssertionError('unfinished lineup received a book')
        second_open = arena.open('R2', 'open-2')
        if second_open['opening']['beat'] != 6:
            raise AssertionError('second turn did not start on the current clock')
        arena.step(7, turn='R2')
        second, _ = arena.step(8, turn='R2')
        if [second['business_end_beat'], second['cutoff']['beat']] != [8, 8]:
            raise AssertionError('second turn did not exhaust and cut at beat 8')
        first_cut = arena.floor(first['cutoff']['action_id'])
        second_cut = arena.floor(second['cutoff']['action_id'], 'R2')
        book = arena.book()
        arena.reopen()
        if arena.report() != fixed or arena.floor(first_cut['action_id']) != first_cut:
            raise AssertionError('historical report or cutoff receipt changed after reopening')
        show_book(book, first_cut, second_cut, arena.book())


def main():
    parser = argparse.ArgumentParser(description='Replay the two-turn timing demonstration over HTTP')
    parser.add_argument('sample', type=Path)
    args = parser.parse_args()
    demo(load_sample(args.sample))


if __name__ == '__main__':
    main()
