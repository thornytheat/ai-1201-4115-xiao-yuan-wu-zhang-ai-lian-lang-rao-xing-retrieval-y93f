"""两位轮椅师生会合单（M8 meeting_sheet）回归测试。

场景数据：sample_data/meeting_catalog.json
- 陈老师（dorm）13:20 出发，林同学（teach）13:30 出发；
- east 东门（近门，停留时段 13:28-13:50）、west 西门（林同学唯一通道是台阶段）、
  south 南门（远门，停留时段 13:25-13:50）；
- meeting_amendment.json 是值班期间同时提交的外环连廊更新（rev 2）。
"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest import TestCase

from stepfree_paths.contracts import AccessSegmentReader, Rejected
from stepfree_paths.portal import AccessSegmentDesk
from stepfree_paths.server import Credentials, make_server
from stepfree_paths.meeting_sheet import render_meeting_markdown
from stepfree_paths.meeting_sheet.selection import cover_window

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / 'sample_data' / 'meeting_catalog.json'
REQUEST = ROOT / 'sample_data' / 'meeting_request.json'
AMENDMENT = ROOT / 'sample_data' / 'meeting_amendment.json'

CHEN_DEPART = 1796102400      # 13:20:00
LIN_DEPART = 1796103000      # 13:30:00
EAST_STAY_START = 1796102880  # 13:28:00
EAST_STAY_END = 1796104200    # 13:50:00
CHEN_NEAR_ARRIVAL = 1796102520   # 13:22:00
CHEN_LOOP_ARRIVAL = 1796102880   # 13:28:00
LIN_EAST_ARRIVAL = 1796103150    # 13:32:30


class MeetingScenarioCase(TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = Path(self._tmp.name) / 'meeting.sqlite'
        self.desk = AccessSegmentDesk(self.db_path)
        self.desk.seed(CATALOG)
        self.body = json.loads(REQUEST.read_text(encoding='utf-8'))
        self.amendment = json.loads(AMENDMENT.read_text(encoding='utf-8'))
        self.actor = AccessSegmentReader('campus-duty-01', ('duty-officer',))

    def issue(self, **changes):
        body = json.loads(json.dumps(self.body))
        body.update(changes)
        return self.desk.meeting(body, self.actor)

    def publish_update(self):
        return self.desk.leg_registry.publish(self.amendment)

    def verdict(self, sheet, entrance_id):
        return next(item for item in sheet['candidates'] if item['entrance_id'] == entrance_id)

    def guide(self, sheet, traveler_id):
        return next(guide for guide in sheet['selected']['guides']
                    if guide['traveler_id'] == traveler_id)


class TestMeetingSelection(MeetingScenarioCase):
    def test_search_selects_east_and_writes_each_persons_route(self):
        sheet = self.issue()
        self.assertEqual(sheet['state'], 'meeting-signed')
        self.assertEqual(sheet['selected_entrance'], 'east')
        self.assertEqual(sheet['catalog']['release'], 1)
        self.assertEqual(sheet['catalog']['live_release'], 1)
        self.assertTrue(sheet['catalog']['guides_share_release'])
        self.assertFalse(sheet['catalog']['mixed_old_new_directory'])
        self.assertRegex(sheet['receipt'], r'^[0-9a-f]{24}$')

        wait = sheet['selected']['wait']
        self.assertEqual(wait['first_traveler_id'], 'teacher-chen')
        self.assertEqual(wait['first_arrival_at'], CHEN_LOOP_ARRIVAL)  # 准点等于停留时段起点
        self.assertEqual(wait['last_traveler_id'], 'student-lin')
        self.assertEqual(wait['last_arrival_at'], LIN_EAST_ARRIVAL)
        self.assertEqual(wait['wait_seconds'], 270)
        self.assertEqual(wait['covered_window'], [EAST_STAY_START, EAST_STAY_END])
        self.assertTrue(wait['covered'])

        chen = self.guide(sheet, 'teacher-chen')
        self.assertEqual(chen['route_key'], 'm-dorm-east-loop')
        self.assertEqual(chen['depart_at'], CHEN_DEPART)
        self.assertEqual(chen['arrival_at'], CHEN_LOOP_ARRIVAL)
        self.assertEqual(chen['solo_seconds'], 480)
        self.assertEqual(chen['distance_m'], 480.0)
        self.assertEqual([seg['segment_id'] for seg in chen['segments']], ['m-dorm-east-loop'])
        self.assertEqual((chen['segments'][0]['from_at'], chen['segments'][0]['to_at']),
                         (CHEN_DEPART, CHEN_LOOP_ARRIVAL))

        lin = self.guide(sheet, 'student-lin')
        self.assertEqual(lin['route_key'], 'm-teach-east-near')
        self.assertEqual(lin['arrival_at'], LIN_EAST_ARRIVAL)
        self.assertEqual(lin['solo_seconds'], 150)

        metrics = sheet['selected']['metrics']
        self.assertEqual((metrics['total_distance_m'], metrics['max_solo_seconds']), (630.0, 480))

        markdown = render_meeting_markdown(sheet)
        for expected in ('会合单', '陈老师', '林同学', '图书馆东门', 'm-dorm-east-loop',
                         'm-teach-east-near', '13:28:00', '13:32:30', 'rev 1'):
            self.assertIn(expected, markdown)

    def test_near_fast_pair_arrives_too_early_but_loop_pair_fits_wait_window(self):
        east = self.verdict(self.issue(), 'east')
        self.assertEqual(east['status'], 'eligible')
        self.assertEqual(east['pairing_count'], 2)
        self.assertEqual(east['compliant_pairing_count'], 1)

        fastest = east['fastest_pair']
        self.assertEqual(fastest['pair_key'], 'm-dorm-east-near|m-teach-east-near')
        self.assertFalse(fastest['wait_covered'])
        self.assertEqual(fastest['failure_code'], 'wait-before-stay-window')
        self.assertEqual(fastest['metrics']['first_arrival_at'], CHEN_NEAR_ARRIVAL)

        best = east['best_pair']
        self.assertTrue(best['wait_covered'])
        self.assertEqual(best['pair_key'], 'm-dorm-east-loop|m-teach-east-near')

    def test_west_is_not_signed_when_one_party_cannot_safely_reach_it(self):
        west = self.verdict(self.issue(), 'west')
        self.assertEqual(west['status'], 'rejected')
        self.assertEqual(west['rejection_code'], 'party-unreachable')
        blocking_ids = [item['traveler_id'] for item in west['blocking_travelers']]
        self.assertIn('student-lin', blocking_ids)
        blocker = next(item for item in west['blocking_travelers'] if item['traveler_id'] == 'student-lin')
        self.assertIn('non-step-free-segment', blocker['reasons'])
        # 台阶直达段在记录级无障碍核验中即被掩码，林同学到西门没有任何安全路线。
        self.assertEqual(west['pairing_count'], 0)

    def test_far_south_gate_meets_smoothly_but_is_longer(self):
        sheet = self.issue()
        south = self.verdict(sheet, 'south')
        self.assertEqual(south['status'], 'eligible')
        self.assertEqual(south['best_pair']['pair_key'], 'm-dorm-south-far|m-teach-south-far')
        metrics = south['rank_metrics']
        self.assertEqual(metrics['total_distance_m'], 780.0)
        self.assertEqual(metrics['wait_seconds'], 660)
        self.assertEqual(metrics['max_solo_seconds'], 420)

        # 默认总路程优先 → 东门（630m）；均衡策略 → 南门（最长独行 420<480）。
        self.assertEqual(sheet['policy_comparison'],
                         {'distance-first': 'east', 'balanced': 'south', 'wait-first': 'east'})
        balanced = self.issue(policy={'selection': 'balanced'})
        self.assertEqual(balanced['selected_entrance'], 'south')
        wait_first = self.issue(policy={'selection': 'wait-first'})
        self.assertEqual(wait_first['selected_entrance'], 'east')

    def test_wait_window_is_left_closed_right_open(self):
        windows = [(100, 200)]
        self.assertIsNotNone(cover_window(windows, 100, 200))   # [100,200) 包含 [100,200)
        self.assertIsNone(cover_window(windows, 99, 150))      # 早于起点
        self.assertIsNone(cover_window(windows, 100, 201))     # 越过右端
        self.assertIsNotNone(cover_window([(100, 150), (160, 200)], 100, 150))
        self.assertIsNone(cover_window([(100, 150), (160, 200)], 140, 160))  # 跨空档


class TestRevisionConsistency(MeetingScenarioCase):
    def test_concurrent_update_never_mixes_old_and_new_directories(self):
        receipt = self.publish_update()
        self.assertEqual(receipt['revision'], 2)

        head = self.issue()  # 不指定 revision：整单快照当前生效版 rev 2
        self.assertEqual(head['state'], 'meeting-signed')
        self.assertEqual(head['catalog']['release'], 2)
        self.assertEqual(head['catalog']['live_release'], 2)
        self.assertTrue(head['catalog']['guides_share_release'])
        self.assertFalse(head['catalog']['mixed_old_new_directory'])

        chen = self.guide(head, 'teacher-chen')
        self.assertEqual(chen['route_key'], 'm-dorm-east-loop')
        self.assertEqual(chen['row_revisions'], [2])          # 更新后的外环连廊行
        self.assertEqual(chen['rules_revision'], 2)
        self.assertEqual(chen['observation_evidence'][0]['batch'], 'readings-m9')
        lin = self.guide(head, 'student-lin')
        self.assertEqual(lin['row_revisions'], [1])            # 未更新路段仍指 rev 1 行
        self.assertEqual(lin['rules_revision'], 2)
        for guide in head['selected']['guides']:
            self.assertEqual(guide['rules_revision'], head['catalog']['release'])
            for segment in guide['segments']:
                self.assertLessEqual(segment['effective_revision'], head['catalog']['release'])

        # 显式锁定更新前 rev 1：两条指引与全部行版本都回到旧目录，结果入口/时刻不变。
        pinned = self.issue(revision=1)
        self.assertEqual(pinned['catalog']['release'], 1)
        self.assertEqual(pinned['catalog']['live_release'], 2)
        self.assertTrue(pinned['catalog']['guides_share_release'])
        self.assertFalse(pinned['catalog']['mixed_old_new_directory'])
        pinned_chen = self.guide(pinned, 'teacher-chen')
        self.assertEqual(pinned_chen['row_revisions'], [1])
        self.assertEqual(pinned_chen['observation_evidence'][0]['batch'], 'readings-m1')
        self.assertEqual(pinned['selected_entrance'], 'east')
        self.assertEqual(pinned['selected']['wait']['first_arrival_at'], CHEN_LOOP_ARRIVAL)

    def test_sheet_with_only_unsafe_entrance_falls_back_to_handoff(self):
        sheet = self.issue(candidate_entrances=['west'], sheet_id='meeting-west-only')
        self.assertEqual(sheet['state'], 'contact-campus-access')
        self.assertIsNone(sheet['selected_entrance'])
        self.assertIsNone(sheet['selected'])
        self.assertIn('non-step-free-segment', sheet['reasons'])
        markdown = render_meeting_markdown(sheet)
        self.assertIn('contact-campus-access', markdown)
        self.assertIn('不签', markdown)


class TestMeetingRequestValidation(MeetingScenarioCase):
    def test_unknown_entrance_is_rejected(self):
        with self.assertRaises(Rejected) as fault:
            self.issue(candidate_entrances=['east', 'north-gate'])
        self.assertEqual(fault.exception.code, 'unknown-candidate-entrance')

    def test_unknown_fields_and_bad_policy_are_rejected(self):
        with self.assertRaises(Rejected) as fault:
            self.issue(extra_surprise=True)
        self.assertEqual(fault.exception.code, 'unknown-fields')
        with self.assertRaises(Rejected) as fault:
            self.issue(policy={'selection': 'random-walk'})
        self.assertEqual(fault.exception.code, 'invalid-meeting-policy')

    def test_missing_departure_time_is_rejected(self):
        body = json.loads(json.dumps(self.body))
        del body['travelers'][0]['depart_at']
        with self.assertRaises(Rejected) as fault:
            self.desk.meeting(body, self.actor)
        self.assertEqual(fault.exception.code, 'invalid-integer')

    def test_duplicate_traveler_ids_are_rejected(self):
        body = json.loads(json.dumps(self.body))
        body['travelers'][1]['id'] = body['travelers'][0]['id']
        with self.assertRaises(Rejected) as fault:
            self.desk.meeting(body, self.actor)
        self.assertEqual(fault.exception.code, 'duplicate-traveler')


class TestMeetingHttp(MeetingScenarioCase):
    def setUp(self):
        super().setUp()
        self.http = make_server(self.desk, credentials=Credentials('meeting-proof-key', ()))
        thread = Thread(target=self.http.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1)
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.origin = f'http://127.0.0.1:{self.http.server_port}'

    def call(self, path, payload):
        request = Request(self.origin + path, data=json.dumps(payload).encode(),
                         headers={'Content-Type': 'application/json'})
        try:
            response = urlopen(request, timeout=3)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)

    def get(self, path):
        with urlopen(self.origin + path, timeout=3) as response:
            return response.status, json.load(response)

    def test_routes_list_meeting_endpoint(self):
        status, inventory = self.get('/routes')
        self.assertEqual(status, 200)
        self.assertIn('/api/campus/meeting', inventory['routes']['POST'])

    def test_http_meeting_returns_signed_sheet(self):
        status, sheet = self.call('/api/campus/meeting', self.body)
        self.assertEqual(status, 200)
        self.assertEqual(sheet['state'], 'meeting-signed')
        self.assertEqual(sheet['selected_entrance'], 'east')
        self.assertEqual([g['traveler_id'] for g in sheet['selected']['guides']],
                         ['teacher-chen', 'student-lin'])
