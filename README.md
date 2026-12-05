# 榆桥辩论发言计时服务

赛务员登记固定轮序，主持和裁判各自处理本席暂停，计时员凭已到账的席端事实核定发言并控制麦克风，领队领取固定轮报及全场结册。服务使用 Python 3.11 标准库、SQLite 和环回 HTTP。麦克风由服务持有实际开切状态和动作原账。

## 运行

从工程根目录运行。

```sh
python3 -B check_project.py
python3 -B -m tests.scenario_fixture examples/session.json
python3 -B -m rounds.http_service --db debate.sqlite3 --port 8765 --session-file examples/session.json
```

省略 `--session-file` 可使用空库或继续使用既有库，显式登记请调用 `register_session`。指定文件时按内容正式登记，同参复用，异参报错退出并保留原赛制。重启服务只补齐缺失结构。demo 从空的临时库启动本机服务，真实发送两轮请求，随后关闭服务并用同一数据库重开复领。

## JSON HTTP

服务只监听 `127.0.0.1`。POST 输入为 JSON 对象。GET 使用表中列出的查询参数。各请求使用列出的完整字段，`session_id` 和 `turn_id` 合用定位一轮。

| 方法与路径 | 输入 | 成功结果 |
| --- | --- | --- |
| `POST /register_session` | `session_id, turns`，每条轮规则含 `turn_id, speaker, quota` | 固定轮序与额度，`position` 从 1 起 |
| `POST /open_round` | `session_id, turn_id, request_id`，由已登记赛制取值 | 原额度、开麦拍及 `opening` 原动作首执 |
| `POST /clock` | `session_id, beat, seal` | 当前拍及 `sealed_through`，显式控制受理窗口 |
| `POST /pause_action` | `session_id, turn_id, seat, action, operation_id` | 正式受理时间、原序及该动作受理后的席态 |
| `GET /desk_operation` | `session_id, turn_id, operation_id` | 原正式操作及原执 |
| `POST /hand_back_facts` | `session_id, turn_id, seat, beat` | 本席具名拍的 `paused`、截至该拍末次操作原执或 `null`，以及可转交的 `delivery` 对象 |
| `POST /receive_evidence` | 完整 `delivery` 对象，含 `fact_id, session_id, turn_id, seat, beat` | 计时台登记的原事实。重复交回返回相同内容 |
| `POST /tick` | `session_id, turn_id, beat` | 核计结果、实麦状态、开麦和已有切麦动作 |
| `GET /floor_event` | `session_id, turn_id, action_id` | 一项已发生的动作与原执 |
| `GET /floor_history` | `session_id, turn_id` | 按动作原序列出本轮实际动作，未开轮的动作列表为空 |
| `GET /round_report` | `session_id, turn_id` | `in_progress` 在办状态和当前计时，或 `final` 固定轮报 |
| `POST /close_session` | `session_id` | 赛制顺序的固定轮报结册 |

唯一的两席为 `judge` 和 `host`，动作为 `pause` 和 `resume`。开轮请求号在场内绑定原轮，操作号在轮内绑定原席和原动作。同号同参复领首次结果，同号异参为冲突。额度是 SQLite 整数范围内的正整数，场钟是同范围内的非负整数。布尔值和字符串不作整数。非法字段或参数返回 422，格式错误的 JSON 或查询返回 400，未知场、轮、事实或原动作返回 404，违反当前业务状态返回 409。错误响应为 `{"error":{"code":"...","message":"..."}}`。失败请求回滚本次写入。

## 受理、核计和出册

场钟初始在已封的第 0 拍。在麦克风已经开启的轮中，用 `clock` 的 `seal:false` 进入下一拍并开放拍首受理。推进自动封定过去的拍。用 `seal:true` 或 `tick` 封定当前拍，同拍重投无法重新开放受理。开麦拍是序列起点，后一拍起计费。拍首同席多个合法动作按该席正式原序生效。恢复自受理拍起解除暂停。已封拍只能补交正式事实。出件须指向开麦之后已经封定的拍。切麦后只能为截止到实际切麦拍的历史出件。出件和转交是两个请求，暂扣某一具名拍的 `delivery` 可以复演传递延迟。仅收到较晚的具名拍不会填充更早的缺口。

`tick` 可以在同一场钟上核计新到账资料。晚到资料可通过在当前场钟对原轮重新核计处理。`beats` 逐拍列出 `charged`、`paused` 或 `unknown`，以整数拍记录，无舍入。任一席已证暂停足以免扣，两席均证实未暂停才扣一拍。`charged` 是已证扣拍数，`possible_charged` 还包括未知拍，均以本次扫描到的 `through_beat` 为界。`possible_end_beat` 及 `proven_end_beat` 分别是按可能和按已证扣拍首次达额的位置，尚无该位置时为 `null`。`running` 表示上界未达额，`pending` 表示仅有可能达额并保持开麦，`exhausted_pending` 表示已切麦且业务耗尽拍待核，`final` 表示业务耗尽拍已固定。后两种都有实际切麦原执。切麦已经发生后，历史核计最多扫到实际切麦拍。正式耗尽拍一旦固定，核定账到该拍为止。`cutoff.beat` 记录实际执行拍，`business_end_beat` 独立记录业务截止。

上一轮实际切麦后可开下一轮，上一轮的历史归因仍可办理。轮报需要固定的业务耗尽拍和本轮实际动作原执。结册逐一核对原赛制中的全部轮次，包含尚未开轮和实麦已切但尚待归因的轮。成功后按固定轮序复领。结册和轮报都保留原实麦出处。

## 样例和业务预期

`examples/session.json` 登记林岚和周禾，每轮 2 拍。第 0 拍打开第一轮，第 1 拍两席均确认无暂停，因此扣 1 拍。裁判在第 2 拍暂停、第 4 拍恢复。主持第 4 拍的资料暂扣，故第 2、3 拍免扣，第 4 拍仍可能决定耗尽，麦克风保持开启。第 6 拍收到主持第 4 拍无暂停的依据，当拍切麦，固定业务耗尽拍 4。第二轮在第 6 拍开麦，第 7、8 拍无暂停，在第 8 拍耗尽和切麦。领队按原轮序领取结册，重开后可以复领原件。

重叠对照让主持在第 3 拍暂停并于第 5 拍恢复。两席依据到齐时，第 1、5 拍各扣一次，第 2–4 拍各免扣一次。回归还验证只收到一席肯定暂停、逆序交回、同拍补齐、耗尽已确定但业务拍待核、未完成轮拦截结册，以及轮报与动作首执在重开后的原样复领。测试及 demo 的 `POINTWISE_SCENARIO` 行在比较实际 HTTP 结果后输出。
