"""把单出行人 × 单候选入口的检索跑在指定发布版快照上。

复用 M2-M6 的既有阶段（ intake → 图召回 → 坡度/通行核验 → 门禁时段复验 →
绕行优先级），不另起一套计时或资格逻辑，保证会合单里的每条指引都与
``/api/campus/route`` 的单腿结果同口径、同行版本规则。
"""

from collections import Counter
from dataclasses import replace

from ..contracts import AccessSegmentReader, MobilityRouteNeed, Rejected
from ..waypoint_intake.service import parse_leg_query
from ..walkway_graph.service import retrieve_access_segments
from ..ramp_constraints.service import screen_access_segments, visible_access_segments
from ..gate_windows.service import context_for_access_segments
from ..safe_detours.service import order_leg_matches


def _segment_guide(segment, clocks, position, nodes):
    clock = clocks[position] if position < len(clocks) else None
    return {
        'segment_id': segment['id'],
        'segment_name': segment.get('segment_name', segment['id']),
        'from_node': nodes[position],
        'to_node': nodes[position + 1],
        'meters': segment['distance'],
        'from_at': clock[0] if clock else None,
        'to_at': clock[1] if clock else None,
        'duration_seconds': (clock[1] - clock[0]) if clock else None,
        'slope_pct': segment.get('slope_pct'),
        'slope_grade_pct': segment.get('slope_grade_pct'),
        'clear_cm': segment.get('clear_cm'),
        'surface_width_cm': segment.get('surface_width_cm'),
        'two_way': segment.get('two_way', False),
        'effective_revision': segment['_revision'],
    }


def route_to_guide(match, depart_at):
    path = match.access_segment
    clocks = match.leg_signals.get('passage_times') or ()
    segments = [_segment_guide(segment, clocks, position, path['nodes'])
                for position, segment in enumerate(path['segments'])]
    arrival = match.leg_signals['arrival']
    return {
        'route_key': path['id'],
        'route_title': path.get('segment_name', ' → '.join(path['nodes'])),
        'distance_m': match.leg_signals.get('distance', path['distance']),
        'depart_at': depart_at,
        'arrival_at': arrival,
        'solo_seconds': arrival - depart_at,
        'max_slope_pct': match.leg_signals.get('steepest_percent'),
        'min_width_cm': match.leg_signals.get('narrowest_cm'),
        'priority_score': match.leg_signals.get('navigate_priority_score'),
        'crossing_duration_seconds': match.leg_signals.get('crossing_duration_seconds'),
        'rules_revision': match.leg_signals.get('navigate_rules_release'),
        'observation_evidence': list(match.leg_signals.get('access_segment_evidence', ())),
        'safety_checks': list(match.leg_signals.get('checks', ())),
        'row_revisions': sorted({segment['_revision'] for segment in path['segments']}),
        'segments': segments,
    }


def plan_leg(edition, traveler, entrance_id, campus, actor: AccessSegmentReader, request_prefix):
    """返回一个出行人到一个候选入口的全部安全可行路线（按既有优先级排序）。"""
    leg_request = {
        'query': f'{traveler.origin} > {entrance_id}',
        'at': traveler.depart_at,
        'limit': 30,
        'options': {**traveler.options, 'campus': campus},
        'request_id': f'{request_prefix}-{traveler.id}-{entrance_id}',
    }
    try:
        need = MobilityRouteNeed.from_body(leg_request, actor)
        query = parse_leg_query(need, edition.leg_rules)
        visible, exclusions = visible_access_segments(edition, query)
        pool = retrieve_access_segments(query, edition, visible)
        screened = screen_access_segments(pool.leg_matches, query, edition.leg_rules)
        if exclusions:
            screened = replace(screened, leg_rejections=screened.leg_rejections | exclusions)
        contextual = context_for_access_segments(screened.leg_eligible, query, edition, None)
        selected = order_leg_matches(contextual, query, edition.leg_rules)
    except Rejected as error:
        return {
            'traveler_id': traveler.id,
            'entrance_id': entrance_id,
            'routes': (),
            'reasons': {f'leg-{error.code}': 1},
            'error_code': error.code,
            'error_message': str(error),
            'counts': {},
        }

    reasons = Counter()
    reasons.update(screened.leg_rejections)
    reasons.update(contextual.held)
    reasons.update(selected.holds)
    routes = tuple(route_to_guide(match, traveler.depart_at) for match in selected.found)
    counts = {
        'indexed': len(edition.access_segment_records),
        'recalled': len(pool.leg_matches),
        'eligible_paths': len(screened.leg_eligible),
        'contextualized': len(contextual.leg_matches),
        'feasible_routes': len(routes),
    }
    return {
        'traveler_id': traveler.id,
        'entrance_id': entrance_id,
        'routes': routes,
        'reasons': dict(sorted(reasons.items())),
        'error_code': None,
        'error_message': None,
        'counts': counts,
    }
