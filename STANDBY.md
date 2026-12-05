# 麦边备台办理接口

两台分别使用原 HTTP 启动入口和各自数据库。两台相互不可访问时，已经装单的备台仍可接收现场转交的正式拍件并核计。办理员可以把回包中的交接件原样交给另一台。`handoff`、`fact` 和 `outcome` 是服务发出的 JSON 值，办理员原样传递，内部格式由服务决定。两台均可读取部署设置 `STANDBY_ROLE`（`main` 或 `standby`）及同一对台的 `STANDBY_SHARED_KEY`。演练还给主台设置备台的环回地址 `STANDBY_PEER`，供需要联机访问备台的部署使用。原单台启动和普通轮继续可用。

| 值班入口 | 位置与输入 | 办成后的 JSON 字段 |
| --- | --- | --- |
| `POST /standby_grants` | 主台，`session_id, turn_id, grant_id` | `grant_id, handoff`，同单复领原交接件 |
| `POST /standby_install` | 备台，`grant_id, handoff` | `grant_id`，表示交接件已装妥。重复装单不能恢复已经结束的资格 |
| `POST /standby_fact` | 签出拍件的主台，原 `delivery` 对象 | `fact`，可转交原正式拍件。取件不等于计时实收 |
| `POST /standby_facts` | 备台，`grant_id, fact` | `grant_id`，表示此件已实收 |
| `POST /standby_tick` | 备台，`grant_id, beat` | 能实切时返回 `phase: cut, cutoff, outcome`。欠足额依据时返回 202。首次实切拍的请求可复领同一原执 |
| `POST /standby_return` | 备台，`grant_id` | `phase, cutoff, outcome`。未切交还为 `returned` 且 `cutoff` 为 `null`，已实切为 `cut` 且给出原执 |
| `POST /standby_reconcile` | 主台，`grant_id, outcome` | `phase, cutoff`。核回未切交还后，原 tick 可用两台实收依据继续核计。核回实切后，`cutoff` 为同一实切原执 |
| `GET /standby_grants?grant_id=…` | 任一台，按号查本站已知阶段 | `grant_id, phase, cutoff`。本站已知实切时给原执，其他阶段为 `null`。主台未核回时可报 `outstanding`，备台已装未结时为 `active`，核明的终局为 `returned` 或 `cut` |

`grant_id` 在这对台内绑定原场和原轮。新入口办成返回 200，未具备足额依据或尚待核回返回 202。改参、串场串轮、越界拍件或资格冲突返回 409，未知引用返回 404，字段或字段类型有误返回 422。备台未切交还后，迟到的 `/standby_tick` 返回 409。同号同参复领办成原件时，保持实际首切和交还终局。查单不续办。

接管以主台当时的场钟和封拍边界为准，备台可以晚收该边界内的原件。主台未核回前，对接管轮请求 `/tick` 时仍返回 202 并且不切麦。已经核回的备台实切，能用原 `/floor_event` 的动作号查到同一原执，原 `/floor_history` 只列一次实切。核回实切可放行下一轮，即使原轮的业务耗尽拍仍待核。下一轮开麦拍不得早于前轮的实际切麦拍。原轮证据不足时仍用 `in_progress` 返回，迟件可按原入口补定耗尽拍，已实切动作不变。结册沿原赛制核齐固定轮报，轮报仍用 `business_end_beat`、`actual_cut_beat` 和 `cutoff` 读回。

## 值班演练

- 一轮额度为 1，第 0 拍开麦。第 1 拍两席都签出未暂停件，主台只核收裁判件。第 2 拍装单成功但回包丢失，停掉主台。主持件未实收时备台返回 202，串场件及接管时未封拍的件均拒收。实收第 1 拍主持件后，备台在拍 2 实切。截留实切回包并重开备台，按原参复领。主台重开后即使独立收到同一主持件，也不能先切麦或先开下一轮。核回后原轮报为业务拍 1、实切拍 2，保留当次原执。另一场在交接期间办出的普通开麦仍能凭原号查询。
- 同样的分路到件，备台在实切前办理未切交还，截留回包并重开。旧备台 tick 返回 409。主台核回前不能切，核回后无需向主持再索原件，即可在拍 3 实切并记业务拍 1。若实切先成，交还入口只回实切原执。
- 第 1 拍裁判暂停件迟到，第 2 拍两席均未暂停且确认实收。备台在第 2 拍能确定额度已尽并实切。主台核回后可以开下一轮，第 1 拍暂停件抵达前，原轮报仍待核。补收到件后，固定业务拍为 2，实切拍和原执保持。两轮结束后按原赛制领册，重开仍领同一册。

`python3 -B standby_lab.py probe` 跑普通业务的双台夹具检查。`python3 -B standby_lab.py feature` 使用新增入口走完上述演练。夹具以实际 HTTP 状态检查响应，模拟失答时截留已收到的回包。业务断言失败时命令返回非零。原运行清单中的 verify 和 demo 继续核验普通业务，启动项用 `POINTWISE_HOST` 与 `POINTWISE_PORT` 指定环回服务。
