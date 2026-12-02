> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 校园无障碍连廊绕行检索

校园交通与无障碍值班员维护连廊坡道与入口连通记录，生成附路段版本和可用入口的无障碍路线。出入口按顺序寻路。阶梯、过陡坡段和超出门禁窗的边会被排除，结果列出每段版本与预计到达。

## 快速运行

在工程根目录执行以下命令。Python 使用 3.11，运行只需要标准库。

```sh
PYTHONPATH=src python3 -m stepfree_paths demo
PYTHONPATH=src python3 -m stepfree_paths seed
PYTHONPATH=src python3 -m stepfree_paths request sample_data/request.json
PYTHONPATH=src python3 -m unittest
```

`demo` 单次输出正常请求、增量变更、异常结果和回滚结果，使用临时目录。演示查询为 `gate > library`。同一批路段的临时封门覆盖行进时刻，给出人工值班联系。

容器启动后可查看服务状态及当前发布版。

```sh
docker compose up -d --build
curl -sf http://127.0.0.1:18214/healthz
curl -sf http://127.0.0.1:18214/routes
curl -sf http://127.0.0.1:18214/api/campus/route \
  -H 'Content-Type: application/json' --data-binary @sample_data/request.json
```

`seed`、`request`、`publish`、`rollback`、`meeting`、`health`、`routes`、`serve` 可通过 `python3 -m stepfree_paths --help` 查看。`--db` 指定持久化位置，默认 `var/catalog.sqlite`。Compose 数据存放在命名卷中，重建服务容器后仍有效。支持具备 pytest 的环境直接执行 `pytest -q`。

## 两位轮椅师生会合单

值班员为两位出行人录入各自出发地、出发时刻与候选入口，`POST /api/campus/meeting` 或 `python3 -m stepfree_paths meeting sample_data/meeting_request.json` 在**同一个发布版快照**上为每位出行人、每个入口复算 M2-M6 无障碍路线，再应用会合约束：

- 任一方没有通过台阶/坡度/净宽/生效期/逐段门禁时段核验的路线，该入口裁决 `party-unreachable`，不签；
- 枚举两人的路线组合，先到者的整段等候区间 `[早到时刻, 晚到时刻)` 必须完整落在入口登记的 `meeting_entrance_directory.<id>.stay_windows`（左闭右开）内；最快组合过早时检索会改配更长连廊；
- 合规入口按 `policy.selection` 确定性排序：默认 `distance-first`（总路程 → 最长单人独行 → 等候 → 入口 id），另支持 `balanced`、`wait-first`；
- 输出含 `state`（`meeting-signed` / `contact-campus-access`）、`catalog.release/live_release`、`guides_share_release`、候选裁决表、选定入口的两条逐段指引（含 `effective_revision`）与回执指纹；`--report out.md` 同时生成中文会合单。

一键演练：`bash scripts/run_meeting_scenario.sh`，依次播种 `sample_data/meeting_catalog.json`（rev 1）、提交 `sample_data/meeting_amendment.json` 的同时连廊更新（rev 2）、出单到 `reports/meeting-sheet.json` 与 `reports/meeting-sheet.md`，并生成锁定 rev 1 的对照件 `reports/meeting-sheet-pinned-rev1.json`。本演练检索选定**图书馆东门（近门）**：陈老师 13:20 走外环连廊 `m-dorm-east-loop`（480 m，13:28 准点到达，行 rev 2），林同学 13:30 走林荫连廊 `m-teach-east-near`（150 m，13:32:30 到达，行 rev 1）；陈老师在许可停留时段 13:28–13:50 内等候 4 分 30 秒，两人 13:32:30 一起进门。西门因林同学唯一通道为台阶段被否；南门远门（合计 780 m）合规但比东门组合（630 m）长，`balanced` 策略下会改选南门。

## 使用说明

- [接口、数据和发布约定](docs/SPEC.md)
- [业务模块与边界操作](docs/DEPTH.md)
- [实际演练步骤](docs/OPERATIONS.md)
- [维护时的隐私与权限约定](docs/ACCESS.md)
