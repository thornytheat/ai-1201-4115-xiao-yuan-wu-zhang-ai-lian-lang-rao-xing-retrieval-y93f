from dataclasses import dataclass, field
from uuid import uuid4

from ..contracts import Rejected, identifier, integer, object_value

POLICY_DISTANCE_FIRST = 'distance-first'
POLICY_BALANCED = 'balanced'
POLICY_WAIT_FIRST = 'wait-first'
MEETING_POLICIES = (POLICY_DISTANCE_FIRST, POLICY_BALANCED, POLICY_WAIT_FIRST)

STATE_SIGNED = 'meeting-signed'
STATE_FALLBACK = 'contact-campus-access'

REJECT_PARTY_UNREACHABLE = 'party-unreachable'
REJECT_WAIT_WINDOW = 'wait-outside-stay-window'
REJECT_UNKNOWN_ENTRANCE = 'unknown-candidate-entrance'


@dataclass(frozen=True)
class MeetingTraveler:
    id: str
    name: str
    role: str
    origin: str
    depart_at: int
    options: dict = field(default_factory=dict)


@dataclass(frozen=True)
class MeetingSheetRequest:
    sheet_id: str
    request_id: str
    issued_at: int
    campus: str
    requested_by: str
    policy: str | None
    travelers: tuple[MeetingTraveler, ...]
    entrances: tuple[str, ...]
    revision: int | None

    @classmethod
    def from_body(cls, body):
        data = object_value(body, 'meeting request')
        allowed = {
            'sheet_id', 'request_id', 'at', 'campus', 'requested_by',
            'policy', 'travelers', 'candidate_entrances', 'revision',
        }
        unknown = data.keys() - allowed
        if unknown:
            raise Rejected('unknown-fields', 'unsupported meeting fields: ' + ', '.join(sorted(unknown)))

        sheet_id = identifier(data.get('sheet_id', 'meeting-' + uuid4().hex), 'sheet_id')
        request_id = identifier(data.get('request_id', sheet_id + '-decision'), 'request_id')
        issued_at = integer(data.get('at'), 'at')
        campus = data.get('campus', 'main')
        if not isinstance(campus, str) or not campus.strip() or len(campus.strip()) > 64:
            raise Rejected('invalid-area', 'campus must be a short nonempty string')
        campus = campus.strip().casefold()
        requested_by = data.get('requested_by', 'local-duty-desk')
        if not isinstance(requested_by, str) or not requested_by.strip() or len(requested_by) > 80:
            raise Rejected('invalid-requested-by', 'requested_by must be a short operator label')

        policy_value = data.get('policy')
        if policy_value is None:
            policy = None
        elif isinstance(policy_value, str):
            policy = policy_value.strip()
        elif isinstance(policy_value, dict):
            policy = policy_value.get('selection')
            if policy is not None and not isinstance(policy, str):
                raise Rejected('invalid-meeting-policy', 'policy.selection must be a policy name')
        else:
            raise Rejected('invalid-meeting-policy', 'policy must be an object or a policy name')
        if policy is not None and policy not in MEETING_POLICIES:
            raise Rejected('invalid-meeting-policy',
                           'selection must be one of: ' + ', '.join(MEETING_POLICIES))

        raw_travelers = data.get('travelers')
        if not isinstance(raw_travelers, list) or not 1 <= len(raw_travelers) <= 8:
            raise Rejected('invalid-travelers', 'travelers must contain between 1 and 8 people')
        travelers = []
        seen_travelers = set()
        for position, raw in enumerate(raw_travelers):
            person = object_value(raw, f'travelers[{position}]')
            person_id = identifier(person.get('id'), f'travelers[{position}].id')
            if person_id in seen_travelers:
                raise Rejected('duplicate-traveler', f'traveler id {person_id} is repeated')
            seen_travelers.add(person_id)
            name = person.get('name', person_id)
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 40:
                raise Rejected('invalid-traveler-name', 'traveler name must be 1-40 characters')
            role = person.get('role', '')
            if not isinstance(role, str) or len(role) > 40:
                raise Rejected('invalid-traveler-role', 'traveler role must be a short string')
            origin = identifier(person.get('origin'), f'travelers[{position}].origin')
            depart_at = integer(person.get('depart_at'), f'travelers[{position}].depart_at')
            options = person.get('options', {})
            if not isinstance(options, dict):
                raise Rejected('invalid-traveler-options', 'traveler options must be an object')
            travelers.append(MeetingTraveler(person_id, name.strip(), role.strip(), origin, depart_at, dict(options)))

        raw_entrances = data.get('candidate_entrances')
        if not isinstance(raw_entrances, list) or not 1 <= len(raw_entrances) <= 20:
            raise Rejected('invalid-entrances', 'candidate_entrances must contain between 1 and 20 ids')
        entrances = tuple(identifier(value, 'candidate_entrances') for value in raw_entrances)
        if len(set(entrances)) != len(entrances):
            raise Rejected('duplicate-entrance', 'candidate entrances must be distinct')

        revision = integer(data['revision'], 'revision', 1) if 'revision' in data and data['revision'] is not None else None
        return cls(sheet_id, request_id, issued_at, campus, requested_by.strip(), policy,
                   tuple(travelers), entrances, revision)
