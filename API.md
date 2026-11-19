# Agent 接口 v1

启动 `app.py` 或 `app.py --headless` 后可用。默认地址 `http://127.0.0.1:18765`。全部接口（包括 `/health`）要求：

```http
Authorization: Bearer <data/config.json 中的 token>
Content-Type: application/json
```

仅绑定 `127.0.0.1`；不允许带 Origin 的浏览器请求，不开放 CORS。Agent 应从本地进程调用。Token 提供接口访问控制，数据库和配置以本地文件保存，未加密。不要把接口转发到公网。只向接口发送整理后的任务及必要来源，不需要发送整份聊天记录。

## 字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `title` | string | 新增必填，去首尾空白，1–200 字符 |
| `description` | string | 备注，最多 20000 字符，默认空 |
| `priority` | string | 下表中的四种值，默认 important_not_urgent |
| `date` | string / null | 本地日期 YYYY-MM-DD，默认 null |
| `start_time` | string / null | HH:MM，需要 date，默认 null |
| `end_time` | string / null | HH:MM，需要 date 和 start_time，须晚于开始时间 |
| `completed` | boolean | 默认 false |
| `repeat` | object / null | 重复规则，默认 null，启用时需要 date；见下文 |
| `source` | string | 来源，1–100 字符；普通新增默认 manual，批量默认 agent |
| `external_id` | string / null | 外部稳定标识，1–300 字符；批量必填 |

| priority | 界面含义 |
| --- | --- |
| important_urgent | 既重要又紧急 |
| important_not_urgent | 重要不紧急 |
| urgent_not_important | 紧急不重要 |
| neither | 不重要且不紧急 |

响应的 task 还包含 id、created_at、updated_at、deleted_at。时间戳是带本地时区偏移的 ISO 8601 字符串。这些是只读字段，写入时不要把完整响应直接回传。

`repeat` 示例：每日 `{"frequency":"daily"}`；每 3 天 `{"frequency":"interval","days":3}`；每周一、周五 `{"frequency":"weekly","weekdays":[0,4]}`（0=周一，6=周日）。`null` 停止循环。读取和更新时会自动按本地日期补刷到最近一期，重置 completed 并更新 updated_at；跨周期的过期编辑仍会触发 If-Match 冲突。批量同步省略 repeat 会保留已有规则。

## 路由

| 方法与路径 | 请求 / 响应 |
| --- | --- |
| GET /health | {status:ok, version:1} |
| GET /api/tasks | {tasks:[...], count:n}，不包含删除任务 |
| GET /api/tasks/{id} | {task:{...}} |
| GET /api/images/{image_id} | 返回已保存任务图片的原始字节及正确的 Content-Type，同样要求 Bearer Token |
| POST /api/tasks | 一个任务对象，返回 201 和 {task:{...}} |
| PATCH /api/tasks/{id} | 要修改的字段，返回 {task:{...}} |
| DELETE /api/tasks/{id} | 软删除，返回 {deleted:id} |
| POST /api/tasks/batch | {tasks:[...]}，返回 {results:[{action:created/updated/skipped_deleted, task:{...}}]} |

表中请求和响应形状为简写，实际请求须使用有效的 JSON。列表查询可组合 date、priority、source 和 completed=true/false。

PATCH 可选 `If-Match: <上一次读取的 updated_at>`，当记录已变化时拒绝覆盖并返回 400。桌面编辑器也使用这个机制。

## 批量写入与去重

一次 1–100 条，整个批次使用同一个事务，有任一任务校验失败则全部回滚。请求体最大 1 MB。

- 以 source + external_id 唯一标识任务，重复调用会更新原任务。
- 新任务必须包含 title；更新任务可只传 source、external_id 和变化字段。
- 更新时省略的字段保持原值，显式 null 清除日期/时段等可空字段。清除日期时须同时清除已有的开始和结束时间。
- Agent 日常同步时不要每次发送 completed:false，否则会重置手动完成状态。
- 删除任务保留去重标识，后续同标识写入返回 skipped_deleted。如确实要新建另一个任务，请使用新的 external_id。

建议 external_id 由「会话稳定标识:消息稳定标识:任务序号」组成，不要使用每日扫描时间或随机 UUID。一个任务跨天更新时沿用同一标识；无法确定日期时不要猜测，省略 date 并在备注中记录待确认信息。

示例请求体见 [examples/tasks.json](examples/tasks.json)。Python 接入器见 [agent_client.py](agent_client.py)，只使用标准库。其他语言按相同 HTTP 协议调用即可。

## 状态码

- 200：读取、更新、批量同步、删除成功。
- 201：单条新增成功。
- 400：字段校验失败、重复外部标识、版本冲突或 JSON 无效。
- 401：缺少或错误的 Bearer Token。
- 403：请求携带浏览器 Origin。
- 404：任务或路由不存在，或该路由不支持请求方法。
- 500：内部错误，详情记录到 data/app.log，响应不暴露内部文件信息。

错误体：`{"error":"中文错误说明"}`。发现 400 时应修正输入后重试；网络超时或临时错误可重试批量接口，同标识不会重复创建。

新版已移除行动清单功能，`checklist` 不再是可写字段，也不会出现在任务响应中；旧 Agent 请去掉该字段。历史数据库列保留以避免删除原始内容。任务级别的 `completed` 继续正常使用。

内置微信群扫描是桌面界面功能，使用独立的 DeepSeek API Key 和 `wechat-cli`，不会改变本接口的认证、路由或写入格式。外部 Agent 可以继续直接调用本 API；微信扫描写入的任务 `source` 为 `wechat`，`external_id` 为 `wechat:<群ID>:<消息ID>:<事项序号>`。

任务响应还包含只读的 `images` 数组：每张图片包含 `id`、`name`、`mime` 和字节数 `size`，无图片时为 `[]`。当前图片在桌面详情中添加；文字新增、PATCH 和批量同步不会清除图片。不要在任务写入请求中传回 `images`。读取图片使用 `GET /api/images/{id}`，任务被软删除后图片接口返回 404，恢复任务后可重新读取。
