# 校园无障碍连廊绕行检索运行演练

当校园交通与无障碍值班员验证一次变更时，先用命令行运行 `PYTHONPATH=src python3 -m stepfree_paths demo`，核对初始回执和异常回执的 `release` 与 `state`。正常请求为 `gate > library`。同一批路段的临时封门覆盖行进时刻，给出人工值班联系。

随后启动容器并调用 `/api/campus/route`。用样例请求确认当前版本和 `accessible_route`，再用管理员凭据发布 `sample_data/amendment.json`。正常场景返回 `detour-found`。样例事故后预期状态为 `contact-campus-access`，恢复请求预期为 `detour-found`。

完成时，检查正常与事故状态的原因和观测版本都能对账。重新启动同一数据目录，确认服务继续读取最后版本。遇到 409 时先读取 `/healthz`，审查操作的版本与标识再决定重试。

## 两位轮椅师生会合单演练

需要核对双行人会合场景时，直接运行 `bash scripts/run_meeting_scenario.sh`：脚本在 `var/meeting-catalog.sqlite` 上播种会合目录（rev 1），发布 `sample_data/meeting_amendment.json`（值班期间同时到达的外环连廊更新，rev 2），再调用 `meeting` 出单并写 `reports/meeting-sheet.md`。核对要点：

- `state=meeting-signed`、`selected_entrance=east`，两条指引的 `catalog.release` 同为 2，`mixed_old_new_directory=false`；
- 陈老师改走 `m-dorm-east-loop`（行版本 rev 2、批次 readings-m9）13:28 到达，林同学走 `m-teach-east-near`（行版本 rev 1）13:32:30 到达，等候 270 秒完整落在东门停留窗口 `[1796102880,1796104200)`；
- 西门裁决 `party-unreachable`（林同学唯一通道 `m-teach-west-stairs` 为台阶段），不签；南门为合规远门备选；
- `reports/meeting-sheet-pinned-rev1.json` 是显式 `revision=1` 的对照件：同一检索在旧目录上两条指引全部回到 rev 1 行，证明并发更新下两条指引不会混用新旧目录。
- 服务运行时同样可 `POST /api/campus/meeting`（请求体同 `sample_data/meeting_request.json`），读者令牌即可查询，发布类操作仍需操作员凭据。
