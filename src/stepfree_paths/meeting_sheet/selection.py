"""会合约束与入口选择。

硬约束（不满足即不签该入口）：
1. 每位出行人都至少有一条经 M1-M6 核验的安全路线到达该入口；
2. 选定路线组合下，先到者的整段等候区间 ``[早到时刻, 晚到时刻)``
   必须完整落在入口登记的许可停留时段（左闭右开）之内。

合规组合与入口之间再按值班策略做确定性排序：
- ``distance-first``（默认）：总路程最短 → 最长单人独行时间最短 → 等候最短 → 入口 id；
- ``balanced``：最长单人独行时间最短（兼顾两位师生的体力负担）→ 总路程 → 等候；
- ``wait-first``：等候最短 → 总路程 → 最长独行。
"""

from itertools import product

from ..gate_windows.observations import intervals
from .contracts import (
    POLICY_BALANCED, POLICY_DISTANCE_FIRST, POLICY_WAIT_FIRST,
    REJECT_PARTY_UNREACHABLE, REJECT_WAIT_WINDOW,
)


def parse_stay_windows(directory_entry, entrance_id):
    raw = directory_entry.get('stay_windows')
    if not isinstance(raw, list) or not raw:
        raise ValueError(f'meeting_entrance_directory.{entrance_id}.stay_windows 缺少许可停留时段')
    return intervals(raw, f'meeting_entrance_directory.{entrance_id}.stay_windows')


def cover_window(windows, early, late):
    """整段 [early, late) 是否被某个左闭右开停留时段包含。"""
    for start, end in windows:
        if start <= early and late <= end:
            return [start, end]
    return None


def wait_failure_code(windows, early, late):
    first_start = windows[0][0]
    last_end = windows[-1][1]
    if early < first_start:
        return 'wait-before-stay-window'
    if late > last_end:
        return 'wait-after-stay-window'
    return 'wait-spans-uncovered-gap'


def _pair_metrics(pair_routes, traveler_ids):
    arrivals = [route['arrival_at'] for route in pair_routes]
    early_position = min(range(len(arrivals)), key=lambda index: (arrivals[index], traveler_ids[index]))
    late_position = max(range(len(arrivals)), key=lambda index: (arrivals[index], -index))
    early = arrivals[early_position]
    late = arrivals[late_position]
    solo_seconds = [route['solo_seconds'] for route in pair_routes]
    return {
        'arrivals_by_traveler': {tid: route['arrival_at'] for tid, route in zip(traveler_ids, pair_routes)},
        'first_traveler_id': traveler_ids[early_position],
        'first_arrival_at': early,
        'last_traveler_id': traveler_ids[late_position],
        'last_arrival_at': late,
        'wait_seconds': max(0, late - early),
        'total_distance_m': round(sum(route['distance_m'] for route in pair_routes), 3),
        'total_solo_seconds': sum(solo_seconds),
        'max_solo_seconds': max(solo_seconds),
        'pair_key': '|'.join(route['route_key'] for route in pair_routes),
    }


def _pair_record(traveler_ids, pair_routes, windows):
    metrics = _pair_metrics(pair_routes, traveler_ids)
    covered = cover_window(windows, metrics['first_arrival_at'], metrics['last_arrival_at'])
    record = {
        'pair_key': metrics['pair_key'],
        'routes_by_traveler': {tid: route for tid, route in zip(traveler_ids, pair_routes)},
        'metrics': metrics,
        'wait_window': covered,
        'wait_covered': covered is not None,
    }
    if covered is None:
        record['failure_code'] = wait_failure_code(
            windows, metrics['first_arrival_at'], metrics['last_arrival_at'])
    return record


def _pair_rank(record):
    metrics = record['metrics']
    return (metrics['total_distance_m'], metrics['max_solo_seconds'],
            metrics['wait_seconds'], metrics['pair_key'])


def evaluate_entrance(entrance_id, directory_entry, travelers, plans):
    """评估一个候选入口，返回可序列化的裁决字典。"""
    traveler_ids = tuple(person.id for person in travelers)
    windows = parse_stay_windows(directory_entry, entrance_id)
    name = directory_entry.get('name', entrance_id)
    base = {
        'entrance_id': entrance_id,
        'entrance_name': name,
        'stay_windows': [[start, end] for start, end in windows],
        'stay_note': directory_entry.get('stay_note', ''),
    }

    missing = [tid for tid in traveler_ids if not plans[(tid, entrance_id)]['routes']]
    if missing:
        reasons = {}
        for tid in traveler_ids:
            plan = plans[(tid, entrance_id)]
            for code, count in plan['reasons'].items():
                reasons[code] = reasons.get(code, 0) + count
        blocking = []
        for tid in missing:
            plan = plans[(tid, entrance_id)]
            blocking.append({
                'traveler_id': tid,
                'error_code': plan['error_code'] or 'no-safe-route',
                'reasons': plan['reasons'],
            })
        return base | {
            'status': 'rejected',
            'rejection_code': REJECT_PARTY_UNREACHABLE,
            'rejection_detail': '至少一位师生没有任何通过无障碍与时段核验的路线，该入口不签',
            'blocking_travelers': blocking,
            'reasons': dict(sorted(reasons.items())),
            'pairing_count': 0,
            'compliant_pairing_count': 0,
            'best_pair': None,
        }

    route_lists = [plans[(tid, entrance_id)]['routes'] for tid in traveler_ids]
    pair_records = [_pair_record(traveler_ids, combo, windows)
                    for combo in product(*route_lists)]
    compliant = [record for record in pair_records if record['wait_covered']]
    fastest = min(pair_records, key=_pair_rank) if pair_records else None

    if not compliant:
        return base | {
            'status': 'rejected',
            'rejection_code': REJECT_WAIT_WINDOW,
            'rejection_detail': '所有路线组合的等候区间都不能完整落入许可停留时段',
            'blocking_travelers': [],
            'reasons': {fastest['failure_code'] if fastest else 'no-pairing': 1},
            'pairing_count': len(pair_records),
            'compliant_pairing_count': 0,
            'fastest_pair': _public_pair(fastest),
            'best_pair': None,
        }

    best = min(compliant, key=_pair_rank)
    return base | {
        'status': 'eligible',
        'rejection_code': None,
        'rejection_detail': None,
        'blocking_travelers': [],
        'reasons': {},
        'pairing_count': len(pair_records),
        'compliant_pairing_count': len(compliant),
        'fastest_pair': _public_pair(fastest),
        'best_pair': _public_pair(best),
        'rank_metrics': best['metrics'],
    }


def _public_pair(record):
    """精简组合记录：路线全文保留在 best_pair，其余组合只给指标。"""
    if record is None:
        return None
    return {
        'pair_key': record['pair_key'],
        'metrics': record['metrics'],
        'wait_window': record['wait_window'],
        'wait_covered': record['wait_covered'],
        'failure_code': record.get('failure_code'),
        'routes_by_traveler': record['routes_by_traveler'],
    }


def entrance_rank_key(verdict, policy):
    metrics = verdict['rank_metrics']
    entrance_id = verdict['entrance_id']
    if policy == POLICY_BALANCED:
        return (metrics['max_solo_seconds'], metrics['total_distance_m'],
                metrics['wait_seconds'], entrance_id)
    if policy == POLICY_WAIT_FIRST:
        return (metrics['wait_seconds'], metrics['total_distance_m'],
                metrics['max_solo_seconds'], entrance_id)
    return (metrics['total_distance_m'], metrics['max_solo_seconds'],
            metrics['wait_seconds'], entrance_id)


def select_winner(verdicts, policy):
    eligible = [verdict for verdict in verdicts if verdict['status'] == 'eligible']
    if not eligible:
        return None
    return min(eligible, key=lambda verdict: entrance_rank_key(verdict, policy))['entrance_id']


def policy_comparison(verdicts):
    return {policy: select_winner(verdicts, policy)
            for policy in (POLICY_DISTANCE_FIRST, POLICY_BALANCED, POLICY_WAIT_FIRST)}
