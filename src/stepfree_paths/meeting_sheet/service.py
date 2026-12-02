"""会合单检索服务：锁定一个发布版快照，整单评估两位师生与全部候选入口。"""

from hashlib import sha256
from collections import Counter

from ..contracts import AccessSegmentReader, Rejected, encode
from ..waypoint_intake.service import review_navigate_dictionary
from ..waypoint_intake.contracts import review_areas
from .contracts import (
    MEETING_POLICIES, STATE_FALLBACK, STATE_SIGNED, MeetingSheetRequest,
)
from .planner import plan_leg
from .selection import evaluate_entrance, policy_comparison, select_winner


def _receipt(body):
    return sha256(encode(body).encode('utf-8')).hexdigest()[:24]


def issue_meeting_sheet(registry, request_body, actor: AccessSegmentReader):
    request = MeetingSheetRequest.from_body(request_body)

    # 发布簿校验在发布时已执行；这里再确认目录规则可被本版本读取。
    edition = registry.leg_snapshot(request.revision)
    rules = edition.leg_rules
    review_navigate_dictionary(rules)
    areas = review_areas(rules)
    if request.campus not in areas:
        raise Rejected('unknown-area', f'{request.campus} is outside published coverage')

    directory = rules.get('meeting_entrance_directory')
    if not isinstance(directory, dict) or not directory:
        raise Rejected('invalid-meeting-directory',
                       'published rules must register meeting_entrance_directory')
    unknown_entrances = [entrance for entrance in request.entrances if entrance not in directory]
    if unknown_entrances:
        raise Rejected('unknown-candidate-entrance',
                       'candidate entrances not in the published meeting directory: '
                       + ', '.join(unknown_entrances))

    policy = request.policy or rules.get('meeting_default_policy', MEETING_POLICIES[0])
    if policy not in MEETING_POLICIES:
        raise Rejected('invalid-meeting-policy', f'unknown selection policy {policy}')

    # 关键一致性：所有出行人 × 候选入口的腿都在同一个 edition 快照上计算，
    # 两条指引共用同一套记录行版本、倒排与规则，绝不混用新旧目录。
    plans = {}
    for traveler in request.travelers:
        for entrance in request.entrances:
            plans[(traveler.id, entrance)] = plan_leg(
                edition, traveler, entrance, request.campus, actor, request.request_id)

    verdicts = [
        evaluate_entrance(entrance, directory[entrance], request.travelers, plans)
        for entrance in request.entrances
    ]
    comparison = policy_comparison(verdicts)
    chosen_id = select_winner(verdicts, policy)
    chosen = next((verdict for verdict in verdicts if verdict['entrance_id'] == chosen_id), None)

    reason_counter = Counter()
    for verdict in verdicts:
        reason_counter.update(verdict.get('reasons', {}))
        for blocker in verdict.get('blocking_travelers', []):
            reason_counter.update(blocker.get('reasons', {}))

    if chosen is None:
        sheet = {
            'state': STATE_FALLBACK,
            'sheet_id': request.sheet_id,
            'request_id': request.request_id,
            'issued_at': request.issued_at,
            'campus': request.campus,
            'requested_by': request.requested_by,
            'policy': {'selection': policy, 'policies': list(MEETING_POLICIES)},
            'catalog': {
                'release': edition.leg_edition_id,
                'live_release': edition.leg_head_version,
                'pinned_revision': request.revision,
                'snapshot_scope': 'single-edition-for-every-traveler-leg',
                'guides_share_release': True,
                'mixed_old_new_directory': False,
            },
            'travelers': [_traveler_view(person) for person in request.travelers],
            'candidates': verdicts,
            'selected_entrance': None,
            'selected': None,
            'policy_comparison': comparison,
            'reasons': dict(sorted(reason_counter.items())),
            'notes': ['没有候选入口同时满足安全可达与全程停留时段约束，转人工值班联系'],
        }
    else:
        pair = chosen['best_pair']
        guides = []
        for person in request.travelers:
            guide = pair['routes_by_traveler'][person.id]
            guides.append({
                'traveler_id': person.id,
                'traveler_name': person.name,
                'role': person.role,
                'origin': person.origin,
                **guide,
            })
        wait = pair['metrics']
        sheet = {
            'state': STATE_SIGNED,
            'sheet_id': request.sheet_id,
            'request_id': request.request_id,
            'issued_at': request.issued_at,
            'campus': request.campus,
            'requested_by': request.requested_by,
            'policy': {'selection': policy, 'policies': list(MEETING_POLICIES)},
            'catalog': {
                'release': edition.leg_edition_id,
                'live_release': edition.leg_head_version,
                'pinned_revision': request.revision,
                'snapshot_scope': 'single-edition-for-every-traveler-leg',
                'guides_share_release': True,
                'mixed_old_new_directory': False,
            },
            'travelers': [_traveler_view(person) for person in request.travelers],
            'candidates': verdicts,
            'selected_entrance': chosen_id,
            'selected': {
                'entrance_id': chosen_id,
                'entrance_name': chosen['entrance_name'],
                'stay_windows': chosen['stay_windows'],
                'wait': {
                    'first_traveler_id': wait['first_traveler_id'],
                    'first_arrival_at': wait['first_arrival_at'],
                    'last_traveler_id': wait['last_traveler_id'],
                    'last_arrival_at': wait['last_arrival_at'],
                    'wait_seconds': wait['wait_seconds'],
                    'covered_window': pair['wait_window'],
                    'covered': True,
                    'enter_together_at': wait['last_arrival_at'],
                },
                'metrics': chosen['rank_metrics'],
                'guides': guides,
            },
            'policy_comparison': comparison,
            'reasons': dict(sorted(reason_counter.items())),
            'notes': [
                '入口经安全可达与等候停留时段双重复验后由检索选定',
                '两条指引取自同一发布版快照，路段行版本逐条列出',
            ],
        }

    sheet['receipt'] = _receipt({key: value for key, value in sheet.items() if key != 'receipt'})
    return sheet


def _traveler_view(person):
    return {
        'id': person.id,
        'name': person.name,
        'role': person.role,
        'origin': person.origin,
        'depart_at': person.depart_at,
    }
