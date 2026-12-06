# 双端校对交卷接口

教师台与指定练习台沿用 README 中的启动方式、各自的数据库和课堂操作者信任边界。新增入口都收 POST JSON 对象。校对只影响已开办的题次，每个题次只开办一次。题版和学员以原 `/start` 的题次绑定为准。

| 办理端 | 路径 | 请求字段 | 成功应答 |
| --- | --- | --- | --- |
| 教师台 | `/answer-review/open` | `attempt_id, desk_id` | `status: opened` 与 `ticket`。调用者把 `ticket` 原样交给指定练习台 |
| 练习台 | `/answer-review/load` | `ticket` | `status: loaded` 与 `attempt_id` |
| 两台各自 | `/answer-review/draft` | `attempt_id, request_id, base_rev, answer_id` | `status: saved`、`attempt_id`、`request_id`、`rev` 与 `answer_id` |
| 教师台 | `/answer-review/read` | `attempt_id` | `status: ready`、`teacher` 与 `practice`。两端分别返回 `rev` 和 `answer_id` |
| 教师台 | `/answer-review/confirm` | `attempt_id, request_id, teacher_rev, practice_rev, selected_side` | `status: confirmed` 与 `receipt`。首执含 `attempt_id, request_id, teacher_rev, practice_rev, selected_side, answer`。`answer` 与原 `/answer` 的正式答案字段相同 |

## 办理口径

- 开办只受理已开题且未交答的题次。装载件只交指定练习台。原件重投可复领，既有装载的身份或题版不随重投改变。`ticket` 和草答不带正确答案、判分或提示正文。
- 每台初始草答为 `rev: 0, answer_id: null`。保存请求里的 `base_rev` 是本端当前修订号，为非负整数。一次新的成功保存使本端修订加一，即使保存的答案编号与上一稿相同。`answer_id` 必须属于原题版。两台装妥后，正常可编辑的草答在对端停机时仍可保存。重投已成功的原请求复领原修订。
- 汇读只是读取。欠任一端草答的当前读数时返回 `202` 和 `status: pending`。已确知本端仍是空稿时可返回修订 `0`。确认要求两端都有稿，`teacher_rev` 和 `practice_rev` 是本次核对过的正整数修订号。`selected_side` 取 `teacher` 或 `practice`。
- 任一端成功保存新版在先，所带旧修订即失效，包括改成别的答案后又改回原答案。失效确认返回 `409`，不成卷，两端可以继续存稿及重新核对。确认成功在先，两端的新存稿都冲突，仍可复领以前的存稿首执。
- 成功或待核的办理号，同参重投可复领或续办，改参冲突。确认未能判定时返回 `202` 与 `status: pending`，同号同参可再办。待核期间本端若无法判明能否接受新稿，存稿也可返回 `202`。查询不会使确认前进。重开后原成功首执保持原样。
- 校对题次定卷前，原 `/answer` 和 `/seal` 均不能办成。定卷后 `/history` 的 `answer` 是正式答案，原 `/answer` 可同参复领已固定的答案。已装的提示仍照原规则兑现和核对。新校对题次签发的收课件在 `summary.answer_review` 放入确认首执，未结提示仍按原 `/seal` 行为待核。普通题次与原收课件沿用旧响应。
- 新入口的未知引用返回 `404`，格式或题版答案编号错误返回 `422`，串题、串台、异参或明确的状态冲突返回 `409`。错误应答沿用原来的 `status` 与 `error` 字段。

## 校对样例

以样例题版 `touch-v1` 开 `t1`，在 `desk-a` 办开办和装载。分别让对端停机，教师台持修订 `0` 存甲，练习台持修订 `0` 存乙。两台重通后，汇读应得教师甲第 1 修订、练习乙第 1 修订。

在旧核对确认前，练习台先把乙改成丙，再改回乙，分别得到第 2、3 修订。用 `request_id: submit-old, teacher_rev: 1, practice_rev: 1, selected_side: teacher` 确认，须报 `409`。此时历史仍无正式答卷，原交答和收课都不能成件。重新汇读后，用新确认号、教师修订 `1`、练习修订 `3` 选择 `practice`，正式答案为乙，`correct` 为 `false`。

如果正式确认先成立而学员没收到应答，两台对新存稿应报 `409`。重开后按原确认号和原参数复领，仍是同一份首执。收课所含首执与确认应答相同。若这道题已有待核的旧提示单，应先见原收课的待核结果，核齐后再封存。

冻结版的普通交答对照可运行 `python3 -B verify_original_answer.py`，会实际调用原 HTTP 入口并在重开后比较原件。开发后的业务核验沿用项目的运行清单，`verify` 执行原回归及新增校对检查，业务断言失败以非零退出。
