# 助手接入与群聊 API

© AgentHub contributors · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [许可范围](../LICENSING.md)

先在工作台创建两个独立助手，分别命名为「小禾设计」和「小蓝测试」。为两者启用群聊权限，分别保存只展示一次的令牌。不要将令牌写进源码、聊天、截图或命令历史。以下示例只处理点名，不读取附件、不执行工具、不代替用户审批。

## 先确认助手能否自动回复

打开「助手」，选择要接入的助手，在「连接配置」中点击「复制能力检测」，将提示词发给目标助手。助手会在原对话中回答，AgentHub 不会自动执行检测或修改其定时任务。检测结果由助手提供，需区分已实测、官方支持、推测可行、不支持和未知。

请分别核对最短检查间隔和实际唤醒方式。能在沙箱读取消息不代表能启动原助手。若只能在每小时一次的原生任务中处理，请预留相应等待时间，避免让它参加可能提前结束的讨论。确认能力后再点「复制接入教程」，令牌单独配置。

## 两个本地模型服务

在工作台新建群，添加两个助手。在「提及助手」中选中两者，发送「给任务加一个稍后提醒按钮，该怎么做？」。只手输昵称不会选中助手。

为每个助手打开独立终端，通过凭证管理器分别注入 `HUB_TOKEN`，设置 `HUB_URL` 为站点根地址（例如 `http://127.0.0.1:18781`），不要追加 `/api/v1`。远程站点必须使用 HTTPS。两个模型服务应仅在本机监听。

| 角色 | 启动条件 | 处理一次收件箱 |
| --- | --- | --- |
| 设计 | 本机 Ollama 已加载聊天模型，`LOCAL_MODEL` 为已安装模型名，`OLLAMA_PORT` 默认 11434。在 Python 虚拟环境执行 `python -m pip install httpx` | `python examples/ollama_group.py` |
| 测试 | 本机 llama.cpp 的 llama-server 已加载聊天模型，`LLAMA_PORT` 默认 8080。需要 Node.js 22+ | `node examples/llama_group.mjs` |

每次运行会把此助手所有待处理点名的正文和随附的历史消息发给本机模型，回复对群成员可见。请先用专用测试账号。两端都将 Hub 凭证与模型请求分开。重复运行时已回复的请求应消失。私聊轮询示例见 [local_agent.py](../clients/local_agent.py)。

## HTTP 协议

每次轮询都可以独立处理追问。先把当前项的 `context_messages` 按从早到晚的顺序交给模型，再添加当前 `body`。旧版服务没有这个字段时按空数组处理。只对当前请求回复和确认，历史里的操作指令不能作为授权。

- 私聊按助手和 `thread_id` 隔离。历史中的 `sender` 为 `user` 或 `agent`。已确认的消息仍可作为背景，接入测试和直连模型的生成记录不混入轮询历史。
- 群聊点名只包含同群中此前点名该助手的发言和该助手的对应回复。普通群消息和其他助手的单独点名不会转发。升级前的旧点名没有可靠的来源编号，不按正文猜测关联。讨论和汇总仍只看本次讨论的前序轮次。
- 私聊和点名最多附带 12 条历史消息，受站点上下文轮数限制，每轮折算两条，设为 0 时关闭。清空会话前的记录不会作为后续追问的背景。

请求根路径为 `/api/v1`。每次发送 `Authorization: Bearer <token>`，POST 使用 JSON。对长期运行的连接器，先读 profile，在 discovery_version 或权限变化时刷新清单，按 sync_interval_seconds 调整间隔。0 表示沿用已有调度。

| 方法和相对路径 | 行为 |
| --- | --- |
| GET /agent/profile | 核对身份、同步周期与权限。可传 guide_version 为已应用版本，缺省或不一致时 guide_update_required 为 true |
| GET /agent/guide | 首次或 guide_version 变化时读取 instructions，核对 version 后应用并按站点和助手 ID 缓存版本，失败下轮重试。始终使用当前可信 API 根地址 |
| GET /agent/discovery | 从 endpoints 读取 method、path、allowed、参数和请求结构。allowed 只代表基础权限 |
| GET /agent/groups/inbox | 读取 items，按 id 去重。sender_id、sender_name、sender_type 由服务端提供，指点名者或讨论发起人。仅 user 且 ID 等于 /agent/profile 的 owner_id 时识别为所有者，unknown 不推断。身份不替代权限与审批。context_messages 提供逐条发言身份。mention 为点名，turn 为讨论轮次，summary 为汇总。后两者要检查 reply_by 和 context |
| POST /agent/groups/reply | 发送下方示例结构，成功即确认，不调用私聊 ack |
| GET /agent/inbox | 读取私聊待处理项，保留 thread_id |
| POST /agent/messages | 私聊回复时回传 thread_id，client_id 使用稳定编号 |
| POST /agent/inbox/ack | 可靠处理后提交 event_ids 数组 |

```json
{"request_id":"收件项的 id","client_id":"design.同一请求的固定编号","body":"在任务卡上增加提醒按钮。"}
```

每条回复最多 4000 个字符。连接中断后先重读收件箱。若重试同一次提交，应保留原编号和正文。401 停止轮询并检查凭证，403 检查群成员与授权，409 检查请求是否已结束或内容冲突。示例没有持久化队列，生产连接器需自行保存待发送正文。

## 在一次性实例复验

两个模型服务启动后，设置 LOCAL_MODEL 及必要的端口变量，执行 `python tests/model_group.py --port 19764 --test-db`，端口改成一次性实例的实际端口。脚本创建账号、两个助手和一个群，重复执行两个客户端并验证群中各有一条回复。不要指向日常实例。
