# Lumina 架构：工具 / Skill / Plugin / MCP 的边界与工作区微内核

## 一句话原则

四者是**不同层次**，不是并列选项。**工具（Tool）是唯一的最底层**——Agent 能调用的
最小能力单元。MCP、Plugin、内置能力、SnowLuma 动作，最终都注册成 Tool，统一走
「工作区作用域隔离 + 权限分级 + 渐进披露」。

## 定义与判定

| 概念 | 是什么 | 什么时候用 | 判定口诀 |
|---|---|---|---|
| **工具 Tool** | 可调用能力单元（`name + description + parameters + run`） | 一切能力的最终形态 | 「Agent 要调的那个函数」 |
| **MCP** | 接**外部进程/服务**的协议通道（`stdio` / `sse` / `streamable_http`） | 能力在**另一个独立进程或宿主机服务**里，要跨进程/跨语言复用 | 「别人提供的、独立的服务」 |
| **Skill** | 纯行为指导：轻量 `触发词 → 提示词` 或标准 `SKILL.md` 三级渐进披露 | 只教 Agent **用现有工具怎么干活**，零新代码、零状态 | 「一个套路 / 领域作业手册」 |
| **Plugin** | 代码包：新工具 + 状态 + 后台任务 + 启停生命周期 | 需要**新代码 / 新函数 / 持久化 / 定时任务** | 「要写代码的功能模块」 |

## 决策树

遇到一个新能力，按顺序问三句：

1. 它只是「用现有工具完成某件事的套路或作业流程」？→ **Skill**（轻量写 `trigger + prompt`，复杂领域SOP放 `data/skills/<name>/SKILL.md`）
2. 它需要「新代码 / 新工具 / 状态 / 定时任务」？→ **Plugin**（写 `manifest.yaml + main.py`，`register` 注册 `Tool`）
3. 它来自「外部独立进程或宿主机服务，要跨进程复用」？→ **MCP**（接 `stdio` / `sse` / `streamable_http`，工具自动进 `ToolRegistry`）

无论哪条路，**终点都是 Tool**。

## 硬规则

1. **SnowLuma 走「工具」（直连 OneBot HTTP/反向 WS），不走 MCP。** SnowLuma 是一等依赖，
   已直连 HTTP，再套 MCP 只是多一个会挂的中间层。MCP 只留给第三方独立服务（如 MinerU 文档解析、宿主机飞书 `lark-mcp` 等）。
2. **Plugin 的定时任务 callable 必须用「模块级函数 + 模块级全局」**（对齐
   `lumina/agent/reminders.py`），因为 APScheduler 的 `SQLAlchemyJobStore` 要 pickle；
   绑定方法 + 实例属性（`httpx` client 等）不可序列化。通过 `context["get_provider"]()` 动态获取当前热重载后的模型实例。
3. **Skill 不写代码、不存状态**，它只是行为指令与参考文档。`SKILL.md` 采用三级渐进披露：
   - **Level 1（目录摘要）**：系统提示词仅注入当前群可见的技能名与一句话简介；
   - **Level 2（主指令）**：Agent 按需调用内置工具 `read_skill(name)` 读取 `SKILL.md` 正文；
   - **Level 3（参考附件）**：按需调用 `read_skill(name, reference="references/...")` 读取附属手册（带路径穿越防护）。
4. **核心内置工具**（权限/人设/梗库/知识库/画像/任务/提醒/工作区）是微内核地基，深耦合上下文组装
   与双层权限门禁，留在 `lumina/agent/`；可插拔的业务扩展统一进 `plugins/`。
5. **群组工作区硬隔离（GroupWorkspace）优先于用户权限级别**：
   - 每个 QQ 群拥有独立的 `WorkspaceProfile`（`reply_mode`、`style_mode: casual | assistant`、专属 `provider_id` + `fallback_providers` 熔断降级链、`enabled_mcp_servers`、`enabled_skills`、群梗与跨群用户画像开关）。
   - 绑定了专属群（`allowed_groups` / `groups`）的 MCP 工具在 `ToolRegistry` 层执行**先于 `developer` 权限**的硬边界过滤——即使开发者在其他闲聊群发言，也绝不会跨群暴露或误调垂直业务群的私有外部工具。

## 7 阶段异步会话管线（Pure-Harness Pipeline）

1. **CQ 语义归一化与并发调度**：反向 WS 按会话作用域（`group:{gid}` / `priv:{uid}`）独立加锁，跨群并发执行、同群保序；CQ 码归一化为干净语义文本与真实 `reply_to_id`。
2. **群聊旁听消息流（Ambient Stream）**：`mention_only` 群在未 `@` 机器人时零 LLM 开销写入 `MemoryStore`（`is_ambient=1`，保留真实 `message_id` 与发言人），触发对话时自动提供最近群聊上下文，原生支撑「把上一条设精华/撤回」与指代消解。
3. **工作区与双模提示词装配**：`casual` 模式装配人设、群梗与跨群画像；`assistant` 模式切换客观助教提示词并自动隔离闲聊群梗与跨群画像。
4. **预过滤增量向量工具披露**：先过工作区与三级 ACL 权限预过滤，再由带增量缓存的 `ToolRetriever` 召回 Top-K 工具合并 15 个核心常驻工具（`ALWAYS_ON`），长尾能力走 `search_tools` 动态解锁。
5. **带熔断与自愈的 ReAct 循环**：`ProviderManager` 支持按群路由、60 秒故障冷却熔断与多模态路由；工具参数 JSON 解析异常自动回填自愈提示供模型重试。
6. **无损回复净化与媒体抑制**：仅剥离已知发言人回显前缀与残留 CQ 码，保留 `[结论]`、`[10:30]` 等合法方括号。
7. **后台异步画像沉淀**：对话落盘后通过后台 Task 仅基于当前发言人自身历史提取画像，零阻塞主回复延迟。

## Lumina 现状映射

| 能力 | 归属 | 位置 |
|---|---|---|
| 199 个 SnowLuma OneBot 动作 | 工具（直连 HTTP） | `lumina/tools/snowluma_actions.json` → `ToolRegistry` |
| 权限/工作区/人设/梗库/FTS5 知识库/画像/任务/提醒/天气/搜索 | 核心内置工具 | `lumina/agent/*.py` |
| 运行时热重载容器（模型/MCP/白名单/配置统一状态） | 微内核容器 | `lumina/runtime.py` → `lumina/web.py` |
| QQ 空间自动说说/评论、专属语音 TTS、音乐点歌、微信聊天检索 | 插件 | `plugins/{qzone,voice_tts,music_plus,wechat_chatlog}/` |
| 轻量触发词技能 / 领域渐进披露技能（如 `taojin-manual-lookup`） | 技能 | `data/skills.json` + `skills/` & `data/skills/<name>/SKILL.md` |
| 外部独立服务（如 MinerU 解析、宿主机飞书 `lark-mcp`） | MCP | `lumina/mcp_client.py` + `mcp_servers.yaml` |

## 目录约定

```
lumina/            # 微内核：RuntimeContainer + ToolRegistry + 7 阶段 Agent 循环
  tools/           # Tool 定义 + 工作区/权限注册表 + SnowLuma 动作 schema + search_tools
  agent/           # 内置模块（group_config/skills/plugins/reminders/permissions/persona/memes/knowledge/profile/task）
  llm/             # OpenAICompatProvider + ProviderManager（60s 熔断降级）+ 双协议 EmbeddingClient
  memory/          # 持久化 WAL SQLite 会话与群聊旁听流存储
  onebot/          # 直连 HTTP 动作调用 + 作用域并发反向 WS 服务 + CQ 语义归一化
  runtime.py       # 统一运行时容器与原子热重载入口
  web.py           # FastAPI 管理后台 API（挂载 dashboard/dist）
plugins/           # 内置插件（manifest.yaml + main.py，支持真实启停生命周期）
skills/            # 随仓库分发的通用 SKILL.md（可选）
data/              # 运行时持久化数据（gitignore：SQLite、group_config.json、data/skills/、data/plugins/）
dashboard/         # Vue 3 + Vuetify 3 管理控制台（含群组工作区、多协议 MCP 与 SKILL.md 管理）
mcp_servers.yaml   # 第三方 MCP 服务器配置（支持 stdio / sse / streamable_http 与群白名单 groups）
providers.yaml     # 多模型供应商与熔断降级配置（支持 ${ENV} 环境变量占位符）
```
