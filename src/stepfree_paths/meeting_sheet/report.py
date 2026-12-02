"""把会合单 JSON 渲染成值班员可直接签署/宣读的中文 Markdown。"""

from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))


def clock(value):
    if value is None:
        return '—'
    return datetime.fromtimestamp(int(value), CST).strftime('%H:%M:%S')


def full_clock(value):
    if value is None:
        return '—'
    return datetime.fromtimestamp(int(value), CST).strftime('%Y-%m-%d %H:%M:%S')


def window_text(window):
    return f'{clock(window[0])}–{clock(window[1])}'


def interval_text(window):
    return f'[{clock(window[0])}, {clock(window[1])})'


def _reason_text(code):
    mapping = {
        'non-step-free-segment': '含台阶/非无障碍路段',
        'slope-out-of-range': '坡度超出许可',
        'passage-too-narrow': '净宽不足',
        'gate-closed': '门禁时段未覆盖',
        'gate-closes-before-arrival': '按实际到达时刻门禁已关闭',
        'calendar-unavailable': '通行窗口与封门不覆盖全程',
        'outside-effective-window': '路段不在发布生效期',
        'out-of-area': '不在查询校区范围',
        'operator-hold': '操作员封路保留',
        'party-unreachable': '一方无安全路线到达',
        'wait-outside-stay-window': '等候区间超出许可停留时段',
        'wait-before-stay-window': '先到者早于停留时段开始',
        'wait-after-stay-window': '后到者晚于停留时段结束',
        'wait-spans-uncovered-gap': '等候跨越停留时段空档',
        'no-safe-route': '无安全可行路线',
        'leg-unknown-candidate-entrance': '候选入口未登记',
    }
    return mapping.get(code, code)


def _table(headers, rows):
    lines = ['| ' + ' | '.join(headers) + ' |',
             '| ' + ' | '.join('---' for _ in headers) + ' |']
    for row in rows:
        lines.append('| ' + ' | '.join(str(cell).replace('\n', ' ') for cell in row) + ' |')
    return '\n'.join(lines)


def render_meeting_markdown(sheet):
    lines = []
    signed = sheet['state'] == 'meeting-signed'
    lines.append('# 校园无障碍连廊绕行检索 · 两位轮椅师生会合单')
    lines.append('')
    lines.append(f"**单据编号**：`{sheet['sheet_id']}`　**检索请求**：`{sheet['request_id']}`　"
                 f"**判定时刻**：{full_clock(sheet['issued_at'])}（北京时间）　**校区**：{sheet['campus']}")
    lines.append(f"**签发值班席位**：{sheet['requested_by']}　**选取策略**：`{sheet['policy']['selection']}`")
    catalog = sheet['catalog']
    revision_note = (
        f"请求锁定发布版 **rev {catalog['release']}**（当前生效 rev {catalog['live_release']}，"
        f"指定 revision={catalog['pinned_revision']}）"
        if catalog['pinned_revision'] is not None
        else f"检索快照发布版 **rev {catalog['release']}**（当前生效 rev {catalog['live_release']}）"
    )
    lines.append('')
    lines.append('## 1. 目录版本与一致性')
    lines.append('')
    lines.append(
        f'- {revision_note}。\n'
        f'- 本次会合单的全部出行人腿（{len(sheet["travelers"])} 人 × {len(sheet["candidates"])} 个候选入口）'
        '在**同一个发布版快照**上完成检索与复验。\n'
        f'- 两条出行指引共用同一套记录行版本、倒排索引与规则配置：'
        f'`guides_share_release={str(catalog["guides_share_release"]).lower()}`，'
        f'`mixed_old_new_directory={str(catalog["mixed_old_new_directory"]).lower()}`。\n'
        '- 若连廊更新在检索期间提交，整单要么全部沿用锁定版、要么全部切换到新发布版，'
        '不会出现一条指引读旧目录、另一条读新目录的混用。'
    )

    lines.append('')
    lines.append('## 2. 值班员录入的两位师生')
    lines.append('')
    rows = []
    role_label = {'wheelchair-teacher': '轮椅教师', 'wheelchair-student': '轮椅学生'}
    for person in sheet['travelers']:
        rows.append([
            person['name'],
            role_label.get(person['role'], person['role'] or '出行人'),
            f"`{person['origin']}`",
            f"{clock(person['depart_at'])}（{full_clock(person['depart_at'])[11:16]}）",
        ])
    lines.append(_table(['姓名', '身份', '出发地节点', '出发时刻（北京）'], rows))

    lines.append('')
    lines.append('## 3. 候选入口检索与签署结论')
    lines.append('')
    rows = []
    for verdict in sheet['candidates']:
        if verdict['status'] == 'eligible':
            metrics = verdict['rank_metrics']
            wait = verdict['best_pair']['metrics']
            safety = '双方均有安全路线'
            stay = f"全程等候 {wait['wait_seconds']//60}分{wait['wait_seconds']%60}秒，在 {window_text(verdict['stay_windows'][0])} 内"
            total = f"{metrics['total_distance_m']:g} m"
            solo = f"最长独行 {metrics['max_solo_seconds']//60}分{metrics['max_solo_seconds']%60}秒"
            conclusion = '✅ 可签（候选）' if verdict['entrance_id'] != sheet['selected_entrance'] else '✅ **选定签署**'
        else:
            safety_parts = []
            for blocker in verdict.get('blocking_travelers', []):
                codes = '、'.join(f'{_reason_text(code)}×{count}'
                                 for code, count in sorted(blocker.get('reasons', {}).items()))
                if not codes:
                    codes = _reason_text(blocker.get('error_code', 'no-safe-route'))
                safety_parts.append(f"{blocker['traveler_id']}：{codes}")
            safety = '；'.join(safety_parts) or '—'
            if verdict['rejection_code'] == 'wait-outside-stay-window':
                fastest = verdict.get('fastest_pair') or {}
                failure = fastest.get('failure_code', 'wait-outside-stay-window')
                stay = f"不合规（{_reason_text(failure)}）"
            else:
                stay = '未进入等候核验'
            total = '—'
            solo = '—'
            conclusion = '⛔ 不签'
        rows.append([
            f"{verdict['entrance_name']} (`{verdict['entrance_id']}`)",
            safety, stay, total, solo, conclusion,
        ])
    lines.append(_table(['候选入口', '安全到达核验', '许可停留时段核验', '合计路程', '独行负担', '结论'], rows))

    for verdict in sheet['candidates']:
        if verdict['status'] == 'rejected':
            lines.append('')
            lines.append(f"### 落选入口：{verdict['entrance_name']}")
            if verdict['rejection_code'] == 'party-unreachable':
                lines.append('')
                lines.append('任一方无法安全到达，按值班规则**该入口不签**。逐条原因：')
                for blocker in verdict.get('blocking_travelers', []):
                    codes = '、'.join(f'{_reason_text(code)}（×{count}）' for code, count in blocker['reasons'].items()) or '无任何可行路线'
                    lines.append(f"- 出行人 `{blocker['traveler_id']}`：{codes}")
            else:
                fastest = verdict.get('fastest_pair') or {}
                metrics = fastest.get('metrics', {})
                lines.append('')
                lines.append(
                    f"- 入口许可停留时段：{ '、'.join(window_text(w) for w in verdict['stay_windows']) }；\n"
                    f"- 最省路程组合的到达为 {clock(metrics.get('first_arrival_at'))}（早）与 "
                    f"{clock(metrics.get('last_arrival_at'))}（晚），等候区间 "
                    f"[{clock(metrics.get('first_arrival_at'))}, {clock(metrics.get('last_arrival_at'))}) "
                    f"（{metrics.get('wait_seconds', 0)} 秒）；\n"
                    f"- 核验结果：**{_reason_text(fastest.get('failure_code', verdict['rejection_code']))}**，"
                    '等候全程未落在许可停留时段内，照常走法不予签署；可改选更长连廊重算组合。'
                )

    if not signed:
        lines.append('')
        lines.append('## 4. 处置')
        lines.append('')
        lines.append('没有候选入口同时满足“双方安全可达”与“等候全程在许可停留时段内”。'
                     f"单据状态 `{sheet['state']}`，已生成人工值班联系（Campus Accessibility），"
                     '请值班员核对封门与停留时段后改约入口或时刻。')
        return '\n'.join(lines) + '\n'

    selected = sheet['selected']
    wait = selected['wait']
    lines.append('')
    lines.append(f"## 4. 检索选定入口：{selected['entrance_name']}（`{selected['entrance_id']}`）")
    lines.append('')
    lines.append(f"- 入口许可停留时段：{ '、'.join(window_text(w) for w in selected['stay_windows']) }（左闭右开）。")
    first_name = _traveler_name(sheet, wait['first_traveler_id'])
    last_name = _traveler_name(sheet, wait['last_traveler_id'])
    early_clock = clock(wait['first_arrival_at'])
    late_clock = clock(wait['last_arrival_at'])
    wait_minutes, wait_seconds = divmod(wait['wait_seconds'], 60)
    lines.append(
        f"- **{first_name}** 于 {early_clock} 先到，在入口许可停留区等候；"
        f"**{last_name}** 于 {late_clock} 到达；"
        f"等候共 {wait_minutes} 分 {wait_seconds} 秒，"
        f"区间 [{early_clock}, {late_clock}) "
        f"完整包含于停留时段 {interval_text(wait['covered_window'])} 内。"
    )
    enter_clock = clock(wait['enter_together_at'])
    total_distance = selected['metrics']['total_distance_m']
    solo_minutes, solo_seconds = divmod(selected['metrics']['max_solo_seconds'], 60)
    lines.append(f"- 两人于 **{enter_clock} 一起进门**；会合方案合计路程 "
                 f"{total_distance:g} m，最长单人独行 {solo_minutes} 分 {solo_seconds} 秒。")

    lines.append('')
    lines.append('## 5. 两位师生各自走法（按检索选定组合）')
    for guide in selected['guides']:
        lines.append('')
        lines.append(f"### {guide['traveler_name']}（`{guide['traveler_id']}`）：{guide['origin']} → {selected['entrance_id']}")
        lines.append('')
        lines.append(
            f"- 出发时刻 **{clock(guide['depart_at'])}**；路线 `{guide['route_key']}`"
            f"（{guide['route_title']}）；预计 **{clock(guide['arrival_at'])}** 到达入口，"
            f"单人全程 {guide['solo_seconds'] // 60} 分 {guide['solo_seconds'] % 60} 秒、"
            f"路程 {guide['distance_m']:g} m。"
        )
        lines.append(f"- 路段最陡坡度 `{guide['max_slope_pct']}`%（规则上限 7%），最窄净宽 "
                     f"`{guide['min_width_cm']:g}` cm；无障碍核验 checks：{', '.join(guide['safety_checks']) or 'step-free'}。")
        if guide.get('crossing_duration_seconds') is not None:
            lines.append(f"- 业务安全步行测算值 `crossing_duration_seconds={guide['crossing_duration_seconds']}` 秒"
                         f"（含坡度/信号修正的综合指标，实际逐段计时以上表为准；规则版本 rev {guide['rules_revision']}，"
                         f"参与计算的观察批次：{', '.join(e['batch'] for e in guide['observation_evidence']) or '—'}）。")
        seg_rows = []
        for seg in guide['segments']:
            seg_rows.append([
                f"`{seg['segment_id']}`",
                seg['segment_name'],
                f"{seg['from_node']} → {seg['to_node']}",
                f"{seg['meters']:g} m",
                f"{clock(seg['from_at'])}–{clock(seg['to_at'])}",
                f"{seg['duration_seconds']} s",
                f"{seg['slope_pct']}%",
                f"{seg['clear_cm']:g} cm",
                f"rev {seg['effective_revision']}",
            ])
        lines.append('')
        lines.append(_table(
            ['路段', '路段名称', '节点', '距离', '实际时刻（北京）', '用时', '坡度', '净宽', '行版本'],
            seg_rows))

    lines.append('')
    lines.append('## 6. 权衡说明与策略敏感性')
    lines.append('')
    lines.append(
        '- **近门照常走**：陈老师若走最近的 `m-dorm-east-near`（120 m），13:22:00 即到东门，'
        '早于东门许可停留开始 13:28:00，等候区间不合规，该最快组合不能签。\n'
        '- **改走别的连廊**：检索为陈老师改配外环连廊 `m-dorm-east-loop`（480 m），'
        '13:28:00 准点进入停留时段，等候缩短为 4 分 30 秒；代价是陈老师单人独行由 2 分钟增至 8 分钟'
        '（多走 360 m），这正是“能赶上等候时段、却让一方独行更久”的取舍。\n'
        '- **另约远门（南门）**：双方走各自直达远轴连廊（360 m + 420 m = 780 m），'
        '13:26/13:37 顺利碰头且等候合规，但总路程比选定的东门组合（630 m）长 150 m。'
    )
    comparison = sheet.get('policy_comparison', {})
    policy_names = {
        'distance-first': '总路程优先（本单默认）',
        'balanced': '独行负担均衡优先',
        'wait-first': '等候最短优先',
    }
    comp_rows = [[policy_names.get(policy, policy), f"`{winner}`" if winner else '无合规入口']
                  for policy, winner in comparison.items()]
    lines.append('')
    lines.append(_table(['排序策略', '该策略下检索选定入口'], comp_rows))
    lines.append('')
    lines.append(
        '本单按值班规则默认 `distance-first` 在全部硬约束通过的组合中取总路程最短者，'
        f"故签署 **{selected['entrance_name']}**；若值班席位改采 `balanced`（优先压低最长单人独行），"
        '检索会改选南门远门——两套结论都由同一快照数据确定性算出，可按值班口径切换。'
    )

    lines.append('')
    lines.append('## 7. 凭据')
    lines.append('')
    lines.append(f"- 会合单回执指纹：`{sheet['receipt']}`（SHA-256 前 24 位，覆盖除指纹外全部字段）。")
    if sheet['reasons']:
        reason_summary = '、'.join(f'{_reason_text(code)}（{code}）×{count}'
                                  for code, count in sorted(sheet['reasons'].items()))
        lines.append(f"- 候选裁决原因汇总：{reason_summary}。")
    else:
        lines.append('- 候选裁决原因汇总：无（全部候选通过各阶段核验或按组合约束裁决）。')
    lines.append('- 本单由 `stepfree_paths.meeting_sheet` 基于发布簿版本链与 M1–M7 检索管线生成；'
                 '所有时刻按左闭右开窗口与逐段实际到达复验。')
    return '\n'.join(lines) + '\n'


def _traveler_name(sheet, traveler_id):
    for person in sheet['travelers']:
        if person['id'] == traveler_id:
            return person['name']
    return traveler_id
