# Lumina 架构：工具 / Skill / Plugin / MCP 的边界

## 一句话原则

四者是**不同层次**，不是并列选项。**工具（Tool）是唯一的最底层**——Agent 能调用的
最小能力单元。MCP、Plugin、内置能力、SnowLuma 动作，最终都注册成 Tool，统一走
「权限分级 + 渐进披露」。

## 定义与判定

| 概念 | 是什么 | 什么时候用 | 判定口诀 |
|---|---|---|---|
| **工具 Tool** | 可调用能力单元（name + description + parameters + run） | 一切能力的最终形态 | 「Agent 要调的那个函数」 |
| **MCP** | 接**外部进程**的协议通道（stdio/HTTP） | 能力在**另一个独立进程/服务**里，要跨进程/跨语言复用 | 「别人提供的、独立的服务」 |
| **Skill** | 纯行为：`触发词 → 提示词` | 只教 Agent **用现有工具怎么干活**，零新代码、零状态 | 「一个套路/话术」 |
| **Plugin** | 代码包：新工具 + 状态 + 后台任务 + 生命周期 | 需要**新代码 / 新函数 / 持久化 / 定时任务** | 「要写代码的功能模块」 |

## 决策树

遇到一个新能力，按顺序问三句：

1. 它只是「用现有工具完成某件事的套路」？→ **Skill**（写 trigger + prompt）
2. 它需要「新代码 / 新工具 / 状态 / 定时任务」？→ **Plugin**（写 main.py，register 注册 Tool）
3. 它来自「外部独立进程，要跨进程复用」？→ **MCP**（接 stdio/HTTP，工具自动进 registry）

无论哪条路，**终点都是 Tool**。

## 硬规则

1. **SnowLuma 走「工具」（直连 OneBot HTTP），不走 MCP。** SnowLuma 是一等依赖，
   已直连 HTTP，再套 MCP 只是多一个会挂的中间层。MCP 只留给第三方独立服务。
2. **Plugin 的定时任务 callable 必须用「模块级函数 + 模块级全局」**（对齐
   `lumina/agent/reminders.py`），因为 APScheduler 的 SQLAlchemyJobStore 要 pickle；
   绑定方法 + 实例属性（httpx client 等）不可序列化。
3. **Skill 不写代码、不存状态**，它只是提示词。要代码/状态就升级成 Plugin。
4. **核心内置工具**（权限/人设/梗库/知识库/画像/任务/提醒）是地基，深耦合上下文注入
   与权限门禁，暂留 core；只有当它们能解耦成「可插拔、可替换」时才拆 Plugin。

## Lumina 现状映射

| 能力 | 归属 | 位置 |
|---|---|---|
| 199 个 SnowLuma 动作 | 工具（直连 HTTP） | `lumina/tools/snowluma_actions.json` → `ToolRegistry` |
| 权限/人设/梗库/知识库/画像/任务/提醒 | 核心内置工具 | `lumina/agent/*.py` |
| 发说说 / 评论轮询自动回复 | 插件 | `plugins/qzone/` |
| 「发说说」用法 | 技能 | `data/skills.json`（种子在 `lumina/main.py`） |
| 第三方外部服务（未来） | MCP | `lumina/mcp_client.py` + `mcp_servers.yaml` |

## 目录约定

```
lumina/            # 核心：ToolRegistry + 内置工具 + agent 循环（地基）
  tools/           # Tool 定义 + 注册表 + SnowLuma 动作 schema
  agent/           # 内置工具（reminders/permissions/persona/memes/kb/profile/task/skills/plugins）
  llm/  onebot/  memory/  sandbox/  web.py
plugins/           # 内置插件（每个插件 = manifest.yaml + main.py，Plugin.register 注册工具）
data/plugins/      # 用户自装插件（运行时，gitignore）
mcp_servers.yaml   # 第三方 MCP 服务器（工具自动接入，当前为空）
```
