# Lumina 🐋

**直接跑在 OneBot 11（[SnowLuma](https://github.com/4869-yinxu/SnowLuma)）之上的一体化 QQ Harness Agent。**

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![OneBot v11](https://img.shields.io/badge/Protocol-OneBot%20v11-00B4D8)](DEPLOY.md)
[![Vue 3 Dashboard](https://img.shields.io/badge/Dashboard-Vue%203-4FC08D?logo=vuedotjs&logoColor=white)](dashboard/)
[![MCP Ready](https://img.shields.io/badge/MCP-Supported-6E56CF)](ARCHITECTURE.md)
[![Release](https://img.shields.io/github/v/release/4869-yinxu/lumina?color=orange)](https://github.com/4869-yinxu/lumina/releases)

不用记一堆 `/指令`，也不用维护 `OneBot -> 机器人框架 -> 桥接插件 -> 外部 Agent 网关` 的多层套娃链路。Lumina 把 **ReAct 多步工具循环、近 200 个 OneBot 原生动作、长期记忆、定时任务、MCP 扩展和 Vue 3 控制台** 收进同一个轻量容器里，模型按聊天意图自己选工具、分步执行并回传结果。

![Lumina 智能体控制台概览](docs/assets/dashboard-overview.png)

---

## 为什么做 Lumina？

之前折腾 `AstrBot + 桥接插件 + OpenClaw / Hermes` 时，每次框架升级或双端协议变动都要重新排障；而把上百个群管和 QQ 接口直接塞给大模型，又会撑爆上下文 Token 甚至引发群友越权风险。Lumina 用一套极简边界解决了这三件事：

| 痛点场景 | 传统 Bot 框架 + 外部 Agent 桥接 | Lumina 一体化架构 |
|---|---|---|
| **部署链路** | OneBot + Bot 框架 + 桥接插件 + 外部 Gateway，双端配置易断连 | **单服务直连 OneBot 11**（反向 WS 收事件 + HTTP 调动作），`docker compose` 一键拉起 |
| **海量工具 vs Token** | 全塞进 Prompt 撑爆上下文，或只能手写少量固定命令 | **渐进式披露**：高频工具常驻 + 198 个 OneBot 长尾动作经 `bge-m3` 语义检索按需挂载 |
| **群聊防越权** | 工具要么全开（容易被群友套话踢人/发公告），要么全关 | **双层风控**：工具分 `safe / risky / forbidden`，用户分 `user / vip / svip / developer`，工具级硬拦截 |
| **定时与记忆** | 定时只能推固定文本，换个话题就失忆 | **Agent 级定时任务**（到点自动联网查信息/调工具）+ 自动抽取**人物画像** + 独立**知识库** |

---

## 架构概览

在 Lumina 里，内置能力、OneBot 动作、Plugin 和第三方 MCP 最终都统一收敛为最底层的 **`Tool`**，走同一套权限门禁与语义挂载（详见 [ARCHITECTURE.md](ARCHITECTURE.md)）：

```mermaid
flowchart LR
    QQ["QQ 群聊 / 私聊 / 空间"] <-->|"OneBot 11 (反向 WS + HTTP)"| SL["SnowLuma / OneBot 客户端"]
    SL <--> Loop["Lumina ReAct Agent 循环"]
    Loop <--> LLM["多模型 ProviderManager<br/>(DeepSeek / GLM / 视觉模型 热切换回退)"]
    Loop <--> Reg["ToolRegistry<br/>权限分级 + bge-m3 渐进式披露"]
    Reg --- OB["198+ OneBot 原生动作<br/>消息 / 群管 / 群文件 / 相册 / 闪传"]
    Reg --- Core["核心内置能力<br/>人设 / 梗库 / 画像 / 知识库 / 定时任务"]
    Reg --- Plug["内置与扩展 Plugins<br/>QQ空间 / 语音克隆翻唱 / 点歌 / 微信记录"]
    Reg --- MCP["外部 MCP 服务<br/>如 Agent Reach 跨平台检索"]
    Web["Vue 3 管理控制台 (:8081)"] <--> Loop
```

---

## 核心特性

- **ReAct 多步工具循环**：模型根据对话意图自主规划调用顺序，支持连续查资料、读群文件、定提醒、发消息。
- **198 个 OneBot 动作开箱即用**：覆盖消息、群管理、群文件、群相册、QQ 空间、闪传等，默认按 `safe`（如查群信息、读列表）与 `risky / forbidden`（如发群公告、删文件）精细分级。
- **渐进式工具披露**：核心能力常驻上下文，长尾动作通过本地 `bge-m3` 向量检索按需挂载，兼顾响应速度、低 Token 消耗与完整操作面。
- **多模型热切换与失败回退**：通过 `providers.yaml` 独立配置对话、嵌入、视觉模型（支持 DeepSeek、智谱 GLM 等 OpenAI 兼容接口），主模型波动自动切备用。
- **三层人设 + 实时梗库**：内置「大肥鱼 / 鲸鱼娘」默认人设，支持全局 / 单群 / 单用户三层绑定；对话里直接教口头禅和梗，实时入库生效。
- **人物画像 + 个人知识库 + 多人协作任务**：每隔 N 条消息自动抽取群友稳定画像；每用户独立命名空间的 `记住 / 回忆` 长期记忆；支持私信多人催办任务并在截止时自动汇总。
- **内置特色插件（`plugins/`）**：
  - `qzone`：QQ 空间自动发说说与动态管理；
  - `voice_tts` + 本地 ONNX 语音：对接 GPT-SoVITS v2 专属音色日常语音回复与清唱翻唱；
  - `music_plus`：网易云 / QQ 音乐多音源搜歌、热评歌词、原曲语音或音乐卡片发送；
  - `wechat_chatlog`：Owner 独占的本地聊天记录只读检索总结与 MinerU 文档附件解析；
  - **MCP 即插即用**：在 `mcp_servers.yaml` 挂载任意 MCP 服务（例如接入 Agent Reach 直接只读检索 B 站、小红书、GitHub 与网页正文）。
- **Vue 3 智能体控制台**：支持中/EN 切换与暗色模式，一站式查看消息趋势、放开/收紧风险动作、管理模型供应商、在线聊天测试、查看实时日志。

---

## 3 分钟快速开始

### 1. 准备环境

- Docker 与 Docker Compose
- 一个运行中的 OneBot 11 实例（推荐使用 [SnowLuma](https://github.com/4869-yinxu/SnowLuma)）
- 任一 OpenAI 兼容模型 API Key（如 DeepSeek / 智谱 GLM）
- 本地或远程 Embedding 服务（推荐 Ollama 运行 `bge-m3` 用于长尾工具语义检索）

### 2. 启动容器

```bash
git clone https://github.com/4869-yinxu/lumina.git
cd lumina

# 1. 复制并填写配置（API Key、OneBot Token、管理台密码）
cp .env.example .env

# 2. 创建共享网络并一键启动
docker network create botnet || true
docker compose up -d --build
```

### 3. 对接 OneBot 与打开控制台

- **反向 WebSocket 事件接入**：将 SnowLuma / OneBot 配置中的 `wsClients` 地址指向 `ws://lumina:8080/ws`（详细步骤见 [DEPLOY.md](DEPLOY.md)）。
- **打开管理台**：浏览器访问 `http://127.0.0.1:8081`，使用 `.env` 中设置的 `LUMINA_ADMIN_PASSWORD` 登录。

---

## 配置与目录结构

| 文件 / 目录 | 说明 |
|---|---|
| `.env` | 密钥与基础运行配置（`LUMINA_*` 前缀） |
| `providers.yaml` | 多模型供应商定义（`chat` / `embedding` / `vision` 及回退顺序） |
| `mcp_servers.yaml` | 外部 MCP 服务器配置（工具自动注册进 `ToolRegistry`） |
| `lumina/` | Python 核心后端（FastAPI + OneBot 反向 WS + ReAct Agent 循环 + 工具注册表） |
| `plugins/` | 内置功能插件（`qzone` / `voice_tts` / `music_plus` / `wechat_chatlog`） |
| `dashboard/` | Vue 3 管理台前端源码 |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Tool / Skill / Plugin / MCP 四层职责边界说明 |
| [DEPLOY.md](DEPLOY.md) | 从旧版 AstrBot 平滑切换到 Lumina 的容器网络配置指南 |

---

## License

[PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0) —— 源码公开可见，**个人与非商业使用完全免费**；商业使用请联系作者获取授权。
