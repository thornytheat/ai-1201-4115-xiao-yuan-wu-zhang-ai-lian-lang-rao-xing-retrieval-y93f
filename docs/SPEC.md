# 校园无障碍连廊绕行检索接口与数据

有向边按距离展开无环路径，验证实际走到每道门的到达时刻，再比较坡度、距离和安全余量。

## 请求与回复

`POST /api/campus/route` 传入 `query`、整数 Unix 秒 `at`、可选 `request_id`、`limit`、`revision`、`previous` 和 `options`。`campus` 选择查询区，示例用 `main`。`options.mobility_route_need` 可加边界条件。`ramp_surface_filter` 只能选择发布配置登记的来源。完整可运行请求在 `sample_data/request.json`。

输出结果包含判定时刻、发布版、当前生效版、状态、候选脱落原因与结果凭据。每个 `accessible_route` 都指向明确的行版本。业务测量字段可随记录携带 `crossing_lux`、`surface_width_cm`、`slope_grade_pct`、`signal_delay_seconds`。额外计算值 `crossing_duration_seconds` 的单位是 `seconds`，并注明规则版本和参与计算的观察批次。

搜索尽量使用发布版与请求时刻确定的输入。相同请求标识携带不同内容或跨当前版本重放时返回 409。分页游标随目录版本失效。问答引用以 Unicode 字符位置切取原文。

## 发布与查询状态

持久化采用SQLite WAL 增量链和逐记录倒排变更。`base` 控制预期版本，`operation_id` 使写入可重试。`upsert` 写入完整行，`remove` 从目录中撤下，`ban` 是不可由回滚恢复的撤销。`settings` 是合并进版本配置的完整顶层字段集合。普通有效窗口统一使用左闭右开区间。`POST /api/rollbacks` 需要 `base`、`to` 与 `operation_id`，回滚生成新版本。

`GET /healthz` 返回就绪状态和版本。`GET /routes` 返回已启用接口。读取请求须用 `application/json`，变更通过环境变量配置的操作员凭据授权。成功为 200，校验错误包含 `error` 与 `message`，过期游标和状态冲突为 409。

## 双行人会合单接口

`POST /api/campus/meeting`（CLI：`python3 -m stepfree_paths meeting <request.json> [--output f.json] [--report f.md]`）接收 `sheet_id`、`at`、`campus`、`policy.selection`（`distance-first`/`balanced`/`wait-first`）、`travelers[]`（`id`、`name`、`role`、`origin`、`depart_at`）与 `candidate_entrances[]`，可选 `revision` 锁定发布版。入口的许可停留时段来自发布设置 `meeting_entrance_directory`，与路段 `windows` 一样按左闭右开解释。

服务对整单只取一次 `AccessSegmentEdition` 快照，每位出行人到每个入口的腿都复用 `/api/campus/route` 的 intake→图召回→坡度核验→门禁复验→优先级排序阶段。入口裁决为 `eligible`（存在双方安全路线且某路线组合的整段等候 `[早到, 晚到)` 被某个停留窗口包含）或 `rejected`（`party-unreachable` / `wait-outside-stay-window`）。响应含 `state`、`catalog`（`release`、`live_release`、`guides_share_release`、`mixed_old_new_directory`）、`candidates` 裁决表、`selected`（等候安排与两位出行人的逐段指引及行版本）、`policy_comparison` 与 `receipt`。未知入口、未知策略、字段校验失败返回结构化 `Rejected` 错误（`unknown-candidate-entrance`、`invalid-meeting-policy` 等）。演练数据与结论见 `sample_data/meeting_catalog.json`、`sample_data/meeting_request.json` 与 `scripts/run_meeting_scenario.sh`。
