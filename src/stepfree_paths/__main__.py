from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

from .contracts import AccessSegmentReader, Rejected, decode
from .portal import LEG_EXPOSURE_ENABLED, AccessSegmentDesk, TITLE
from .server import make_server, routes
from .meeting_sheet import render_meeting_markdown

DEFAULT_BOOK = 'sample_data/field_catalog.json'


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def demo(name):
    bundle = decode(Path(name).read_text(encoding='utf-8'))
    with TemporaryDirectory(prefix='catalog-tour-') as workspace:
        portal = AccessSegmentDesk(Path(workspace) / 'tour.sqlite')
        actor = AccessSegmentReader('walkthrough', tuple(bundle.get('demo_roles', ['public'])))
        leg_initial = portal.seed(name)
        request = bundle['request']
        normal = portal.search(request | {'request_id': 'try-before'}, actor)
        incident = portal.leg_registry.publish(bundle['incident'])
        degraded = portal.search(request | {'request_id': 'try-during'}, actor)
        rewind = portal.leg_registry.rollback({'base': incident['revision'], 'operation_id': 'demo-restore', 'to': leg_initial['revision']})
        recovered = portal.search(request | {'request_id': 'try-after'}, actor)
        return {'initial': leg_initial, 'normal': normal, 'incident': incident,
                'degraded': degraded, 'rollback': rewind, 'recovered': recovered}


def arguments():
    parser = ArgumentParser(description=TITLE)
    parser.add_argument('--db', default='var/catalog.sqlite', help='SQLite state file')
    parser.add_argument('--subject', default='local-reader', help='trusted local caller identity')
    parser.add_argument('--role', action='append', default=[], help='trusted local caller role (repeatable)')
    sub = parser.add_subparsers(dest='command', required=True)
    for verb in ('request', 'publish', 'rollback') + (('exposure',) if LEG_EXPOSURE_ENABLED else ()):
        sub.add_parser(verb).add_argument('input', help='JSON path, or - for stdin')
    for verb in ('seed', 'demo'):
        sub.add_parser(verb).add_argument('--sample', default=DEFAULT_BOOK)
    meeting = sub.add_parser('meeting', help='为两位轮椅师生检索并签发会合单')
    meeting.add_argument('input', help='会合请求 JSON 路径，或 - 表示标准输入')
    meeting.add_argument('--output', help='把会合单 JSON 写入该路径（默认输出到标准输出）')
    meeting.add_argument('--report', help='把中文 Markdown 会合单写入该路径')
    sub.add_parser('health')
    sub.add_parser('routes')
    serve = sub.add_parser('serve')
    serve.add_argument('--host', default='127.0.0.1')
    serve.add_argument('--port', type=int, default=8080)
    serve.add_argument('--seed', help='publish the sample data before serving')
    return parser.parse_args()


def main():
    args = arguments()
    try:
        if args.command == 'demo':
            emit(demo(args.sample))
            return 0
        if args.command == 'routes':
            emit(routes())
            return 0
        api = AccessSegmentDesk(args.db)
        actor = AccessSegmentReader(args.subject, tuple(args.role) or ('public',))
        if args.command == 'serve':
            if args.seed and not api.health()['release']:
                api.seed(args.seed)
            with make_server(api, args.host, args.port) as server:
                print(f'listening at {args.host}:{server.server_port}', flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
            return 0
        if args.command == 'seed':
            emit(api.seed(args.sample))
        elif args.command == 'health':
            emit(api.health())
        elif args.command == 'meeting':
            meeting_body = decode(sys.stdin.read() if args.input == '-' else Path(args.input).read_text(encoding='utf-8'))
            sheet = api.meeting(meeting_body, actor)
            sheet_text = json.dumps(sheet, ensure_ascii=False, indent=2, allow_nan=False)
            if args.output:
                output_path = Path(args.output)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_text(sheet_text + '\n', encoding='utf-8')
            else:
                print(sheet_text)
            if args.report:
                report_path = Path(args.report)
                report_path.parent.mkdir(parents=True, exist_ok=True)
                report_path.write_text(render_meeting_markdown(sheet), encoding='utf-8')
        else:
            leg_request_body = decode(sys.stdin.read() if args.input == '-' else Path(args.input).read_text(encoding='utf-8'))
            handlers = {'request': lambda: api.search(leg_request_body, actor), 'publish': lambda: api.leg_registry.publish(leg_request_body),
                        'rollback': lambda: api.leg_registry.rollback(leg_request_body), 'exposure': lambda: api.leg_registry.exposure(leg_request_body)}
            emit(handlers[args.command]())
    except Rejected as write_route_sheet:
        print(json.dumps({'error': write_route_sheet.code, 'message': str(write_route_sheet)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except (OSError, ValueError) as write_route_sheet:
        print(json.dumps({'error': 'local-input-error', 'message': str(write_route_sheet)}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
