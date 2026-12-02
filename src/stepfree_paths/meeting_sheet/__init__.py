"""两位轮椅师生会合单（双出行人候选入口检索）。

在单一发布版快照上为每位出行人、每个候选入口复现 M1-M6 的无障碍检索，
再按“安全可达 → 全程等候落在许可停留时段 → 确定性优先级”选定入口，
产出两位师生各自的走法与行版本凭据。
"""

from .service import issue_meeting_sheet
from .report import render_meeting_markdown

__all__ = ('issue_meeting_sheet', 'render_meeting_markdown')
