# RedNote Copilot

> **专为小红书（RedNote）打造的 AI 原生自动化平台，采用可组合的原子化技能架构。**

RedNote Copilot 不是一个臃肿的单体脚本。它是一个**技能优先（Skill-First）的架构**，每一个能力——认证、搜索、发布、编排——都是独立、可测试、可被 AI Agent 调用的原子单元。每个技能都通过一份 `SKILL.md` 合约暴露接口，任何 AI Agent（Claude Code、Codex、Gemini CLI）都可以通过 Function Calling 读取并执行。

---

## 目录

1. [核心亮点](#核心亮点)
2. [架构总览](#架构总览)
3. [快速开始](#快速开始)
4. [技能目录](#技能目录)
5. [CI / CD](#ci--cd)
6. [错误代码参考](#错误代码参考)
7. [设计原则](#设计原则)
8. [English Version](#english-version)

---

## 核心亮点

### 1. 原子化技能，告别单体脚本

传统的自动化工具把认证、搜索、发布、错误处理全部塞进一个无法维护的巨型文件。RedNote Copilot 将每个关注点拆分为**独立的原子技能**，各自拥有接口、状态合约和评估套件。

| 技能 | 职责 | 允许的工具 |
|:---|:---|:---|
| `xhs-auth` | 二维码 / 短信 / Cookie 登录，会话生命周期管理 | `browser_action`, `file_save` |
| `xhs-search-extract` | 搜索笔记并提取结构化元数据 | `browser_action`, `data_extract`, `file_save` |
| `xhs-publish` | 发布包含标题、正文、图片、标签的笔记 | `browser_action`, `file_save` |
| `xhs-orchestrator` | 编排端到端工作流（认证 → 搜索 → 发布） | 仅委托给原子技能 |

**编排器完全不包含任何浏览器逻辑。** 所有交互都通过原子技能接口完成。平台 UI 变了？只需更新一个技能——而非整个代码库。

### 2. 原生支持 Function Calling

每个技能都附带一份**Agent 可执行格式**的 `SKILL.md`：

- YAML frontmatter 声明 `input_schema`、`output_schema` 和 `allowed-tools`
- 命令章节描述精确的流程步骤和 `browser_action` 工具调用
- 示例展示真实输入输出
- "When NOT to Use" 章节防止误用（例如禁止绕过认证、禁止窃取凭证）

AI Agent 读取 `skills/xhs-auth/SKILL.md` 后，就能准确知道如何调用 `authenticate({ method: "qrcode" })`，预期返回什么，以及如何处理 `AUTH_MAX_RETRY`。

### 3. 标准化 JSON 模式

所有技能共享两个规范模式：

- **`tools/schemas/browser-action.json`** — 浏览器操作统一接口（`navigate`、`click`、`fill`、`extract`、`screenshot`、`scroll`、`wait`、`refresh`）。每个操作支持 `fallback_selectors`、可配置的 `timeout` 和 `retry_policy`。
- **`tools/schemas/session-state.json`** — 状态机包含 8 个阶段（`idle` → `authenticating` → `authenticated` → `searching` → `extracting` → `publishing` → `completed` | `error`）。追踪认证、浏览器上下文、提取结果、资源消耗和元数据。

这意味着从 Playwright 切换到 Puppeteer 或真实 CDP Agent，只需更改**一个适配器**——而非每个技能。

### 4. 选择器降级链

平台 UI 会变化。RedNote Copilot 从不依赖单个选择器。`config/selectors.json` 中的每个选择器都定义了 `primary` 和 `fallbacks` 数组：

```json
{
  "qrcode_trigger": {
    "primary": "[data-testid='login-qrcode']",
    "fallbacks": [".login-qrcode", "button:has-text('扫码登录')"]
  }
}
```

主选择器失败时，适配器自动尝试降级选择器。全部失败时，技能返回 `SELECTOR_OBSOLETE`（致命错误）并附带诊断截图——让失败**可行动**，而非无声崩溃。

### 5. 结构化错误码与自愈能力

每个错误都携带 `severity`（`fatal` | `recoverable` | `warning`）和可选的 `suggested_recovery` 数组：

| 错误码 | 严重级别 | 恢复动作 |
|:---|:---|:---|
| `UNAUTHENTICATED` | 可恢复 | 自动委托给 `xhs-auth.authenticate` |
| `TIMEOUT` | 可恢复 | 指数退避重试（2倍延迟，最多3次） |
| `RATE_LIMITED` | 可恢复 | 休眠60秒，重试，升级告警 |
| `SELECTOR_OBSOLETE` | 致命 | 需要人工介入维护 |
| `AUTH_MAX_RETRY` | 致命 | 需要手动认证 |
| `CONTENT_POLICY_VIOLATION` | 致命 | 需要人工审核 |

编排器自动解释 `suggested_recovery`。可恢复的认证错误会触发重新认证，无需人工干预。致命错误会停止工作流并给出清晰的下一步指引。

### 6. 评估驱动开发（Eval-Driven Development）

每个技能都包含 `evals/evals.json` —— 一套可由 LLM Judge 评估的断言：

```bash
# 运行所有技能评估（含基线对比）
npm run eval

# 静态验证（无需 LLM 调用，快速）
npm run eval:static

# 验证 JSON 模式
npm run validate:schemas
```

评估覆盖正常路径、边界情况（空结果、超时）和安全场景（未认证访问尝试）。CI 流水线的通过率低于 80% 时会自动阻断合并。

### 7. 状态机生命周期

会话状态不是事后考虑。它是拥有严格阶段转换的一等公民：

```
                    ┌─────────────┐
                    │    idle     │
                    └──────┬──────┘
                           │ authenticate()
                    ┌──────▼──────┐
                    │authenticating│
                    └──────┬──────┘
                           │ success
                    ┌──────▼──────┐     ┌─────────────┐
         ┌─────────│authenticated│◄────┤   verify()  │
         │         └──────┬──────┘     │ (refresh)   │
         │                │ search()   └─────────────┘
         │         ┌──────▼──────┐
         │         │  searching  │
         │         └──────┬──────┘
         │                │ extract()
         │         ┌──────▼──────┐
         │         │ extracting  │
         │         └──────┬──────┘
         │                │ publish()
         │         ┌──────▼──────┐
         │         │ publishing  │
         │         └──────┬──────┘
         │                │ done
         │         ┌──────▼──────┐
         └────────►│  completed  │
                   └─────────────┘
                           │
              error()      │
         ┌─────────────────┘
         │
    ┌────▼────┐
    │  error  │
    └─────────┘
```

每次阶段变更后，状态都会持久化到 `/tmp/session-state.json`。技能可以从任何阶段恢复，无需重复已完成的工作。

### 8. 原生支持人机协作

自动化不等于无人值守。RedNote Copilot 明确支持人机协作：

- **二维码登录**：Agent 截取截图，用户扫码，Agent 轮询完成状态
- **短信登录**：Agent 填写手机号，用户输入验证码，Agent 完成流程
- **预览关卡**：内容生成和图片创作故意放在发布技能之外——编排器可以在调用 `xhs-publish` 前暂停，等待人工审批

Cookie 认证可用于完全无头运行，但人机协作始终是最安全的默认选项。

---

## 架构总览

```
┌─────────────────────────────────────────────────────────────┐
│                      Agent / CLI                             │
│  (Claude Code, Codex, Gemini CLI, Custom Agent)              │
└──────────────────────┬──────────────────────────────────────┘
                       │ 读取 SKILL.md，通过 Function Calling 调用
┌──────────────────────▼──────────────────────────────────────┐
│                    原子技能 (Atomic Skills)                   │
│  ┌─────────────┐  ┌─────────────────┐  ┌─────────────────┐  │
│  │  xhs-auth   │  │xhs-search-extract│  │  xhs-publish    │  │
│  │  SKILL.md   │  │    SKILL.md     │  │   SKILL.md      │  │
│  │  evals.json │  │   evals.json    │  │   evals.json    │  │
│  └──────┬──────┘  └────────┬────────┘  └────────┬────────┘  │
│         │                  │                    │            │
│         └──────────────────┴────────────────────┘            │
│                            │                                 │
│                   ┌────────▼────────┐                        │
│                   │ xhs-orchestrator │                        │
│                   │    SKILL.md      │                        │
│                   │   evals.json     │                        │
│                   └────────┬─────────┘                        │
└────────────────────────────┼─────────────────────────────────┘
                             │ 委托 browser_action 调用
┌────────────────────────────▼─────────────────────────────────┐
│              browser_action 适配器 (Python)                    │
│         (Playwright / Puppeteer / CDP — 可替换)               │
└────────────────────────────┬─────────────────────────────────┘
                             │
                    ┌────────▼────────┐
                    │  xiaohongshu.com │
                    └─────────────────┘
```

---

## 快速开始

### 环境要求

- Python >= 3.10
- Node.js >= 18
- Playwright（浏览器自动化）

### 安装

```bash
# 克隆仓库
git clone <repo-url>
cd rednote-copilot

# Python 依赖
pip install -r requirements.txt
playwright install chromium

# Node 依赖（用于评估）
npm install
```

### 验证模式

```bash
npm run validate:schemas
# ✓ tools/schemas/browser-action.json
# ✓ tools/schemas/session-state.json
# ✓ config/selectors.json
# All schemas valid.
```

### 运行评估

```bash
# 静态验证（快速，无需 LLM 调用）
npm run eval:static

# 完整评估套件（需要 OPENAI_API_KEY）
npm run eval
```

### 使用技能

每个技能都是自文档化的。阅读其 `SKILL.md` 获取精确用法：

```bash
cat skills/xhs-auth/SKILL.md          # 认证流程
cat skills/xhs-publish/SKILL.md       # 发布工作流
cat skills/xhs-orchestrator/SKILL.md  # 端到端编排
```

---

## 技能目录

```
skills/
├── xhs-auth/
│   ├── SKILL.md                  # 认证技能合约
│   └── evals/
│       ├── evals.json            # 3 个评估用例（二维码、Cookie、最大重试）
│       └── files/
│           └── sample-cookies.json
├── xhs-search-extract/
│   ├── SKILL.md                  # 搜索与提取合约
│   └── evals/
│       └── evals.json            # 4 个评估用例（正常路径、空结果、未认证、超时）
├── xhs-publish/
│   ├── SKILL.md                  # 发布合约
│   └── evals/
│       └── evals.json            # 4 个评估用例（正常路径、无效输入、策略违规、未认证）
└── xhs-orchestrator/
    ├── SKILL.md                  # 工作流编排合约
    └── evals/
        └── evals.json            # 3 个评估用例（仅搜索、完整流水线、认证失败）
```

---

## CI / CD

GitHub Actions 工作流在每次 `skills/**`、`tools/**` 或 `config/**` 变更时触发：

1. 验证所有 JSON 模式
2. 安装 `agent-skills-eval`
3. 以严格模式运行基线评估
4. 生成 HTML 报告工件
5. 通过率低于 80% 时阻断构建

```yaml
# .github/workflows/skill-eval.yml
on:
  pull_request:
    paths: ['skills/**', 'tools/**', 'config/**']
  push:
    branches: [main]
```

---

## 错误代码参考

| 错误码 | 严重级别 | 自动可恢复 | 恢复动作 |
|:---|:---|:---|:---|
| `ELEMENT_NOT_FOUND` | 可恢复 | 是（降级选择器） | 尝试 fallbacks → 刷新 → 切换视口 |
| `TIMEOUT` | 可恢复 | 是（指数退避） | 2倍延迟重试，最多3次 |
| `UNAUTHENTICATED` | 可恢复 | 是（调用 xhs-auth） | 委托给 `xhs-auth.authenticate` |
| `RATE_LIMITED` | 可恢复 | 是（等待60秒） | 休眠60秒，重试，升级告警 |
| `SEARCH_UNAVAILABLE` | 可恢复 | 是（刷新重试） | 刷新并重试2次 |
| `SELECTOR_OBSOLETE` | 致命 | 否 | 需要人工介入维护 |
| `AUTH_MAX_RETRY` | 致命 | 否 | 需要手动认证 |
| `INVALID_INPUT` | 可恢复 | 是（请求澄清） | 返回具体缺失字段 |
| `CONTENT_POLICY_VIOLATION` | 致命 | 否 | 需要人工审核 |
| `PERMISSION_DENIED` | 致命 | 否 | 立即拒绝，记录审计日志 |
| `WORKFLOW_BLOCKED` | 致命 | 否 | 修复认证后重试工作流 |

---

## 设计原则

1. **单一职责** — 每个技能只做一件事，做好一件事。
2. **显式合约** — SKILL.md 就是 API。不在技能合约里的，就不被支持。
3. **大声失败，安全恢复** — 每个错误都有严重级别、错误码和建议恢复路径。没有静默失败。
4. **状态即真相** — 会话状态文件是单一真相源。技能读取它、更新它、持久化它。
5. **Agent 无关** — SKILL.md 使用抽象工具名（`browser_action`、`data_extract`）。适配器将它们映射到 Playwright、Puppeteer 或真实 CDP Agent。
6. **评估优先** — 每个技能在投入生产前都附带评估套件。无法测试的，就无法信任。

---

## 许可证

MIT

---

---

# English Version

> **AI-native automation for xiaohongshu (小红书 / RedNote), built as composable atomic skills.**

RedNote Copilot is not a monolithic script. It is a **skill-first architecture** where every capability — authentication, search, publish, orchestration — is an independent, testable, and agent-callable unit. Each skill exposes a `SKILL.md` contract that any AI agent (Claude Code, Codex, Gemini CLI) can read and execute via Function Calling.

---

## Table of Contents

1. [Highlights](#highlights)
2. [Architecture](#architecture)
3. [Quick Start](#quick-start)
4. [Skill Directory](#skill-directory)
5. [CI / CD](#ci--cd-1)
6. [Error Code Reference](#error-code-reference)
7. [Design Principles](#design-principles)

---

## Highlights

### 1. Atomic Skills, Not Monolithic Scripts

Traditional automation tools collapse auth, search, publish, and error handling into a single unmaintainable file. RedNote Copilot splits each concern into a **self-contained atomic skill** with its own interface, state contract, and eval suite.

| Skill | Responsibility | Allowed Tools |
|:---|:---|:---|
| `xhs-auth` | Login via QR / SMS / Cookie, session lifecycle | `browser_action`, `file_save` |
| `xhs-search-extract` | Search notes and extract structured metadata | `browser_action`, `data_extract`, `file_save` |
| `xhs-publish` | Publish drafts with title, body, images, tags | `browser_action`, `file_save` |
| `xhs-orchestrator` | Compose end-to-end workflows (auth → search → publish) | Delegates to atomic skills only |

**The orchestrator contains zero direct browser logic.** Every interaction goes through atomic skill interfaces. If a platform UI changes, you update one skill — not the entire codebase.

### 2. Function Calling Native

Every skill ships with a `SKILL.md` written in **agent-executable format**:

- YAML frontmatter declares `input_schema`, `output_schema`, and `allowed-tools`
- Command sections describe exact flow steps with `browser_action` tool calls
- Examples show real inputs and outputs
- "When NOT to Use" sections prevent misuse (e.g., no auth bypass, no credential theft)

An AI agent reads `skills/xhs-auth/SKILL.md` and knows precisely how to call `authenticate` with `{ method: "qrcode" }`, what to expect back, and how to handle `AUTH_MAX_RETRY`.

### 3. Standardized JSON Schemas

All skills share two canonical schemas:

- **`tools/schemas/browser-action.json`** — Unified interface for browser operations (`navigate`, `click`, `fill`, `extract`, `screenshot`, `scroll`, `wait`, `refresh`). Each action supports `fallback_selectors`, configurable `timeout`, and `retry_policy`.
- **`tools/schemas/session-state.json`** — A state machine with 8 phases (`idle` → `authenticating` → `authenticated` → `searching` → `extracting` → `publishing` → `completed` | `error`). Tracks auth, browser context, extracted results, resource usage, and metadata.

This means switching from Playwright to Puppeteer to a real CDP agent requires changing **one adapter** — not every skill.

### 4. Selector Fallback Chains

Platform UIs change. RedNote Copilot never relies on a single selector. Every selector in `config/selectors.json` defines a `primary` plus a `fallbacks` array:

```json
{
  "qrcode_trigger": {
    "primary": "[data-testid='login-qrcode']",
    "fallbacks": [".login-qrcode", "button:has-text('扫码登录')"]
  }
}
```

If the primary selector fails, the adapter automatically tries fallbacks. If all fail, the skill returns `SELECTOR_OBSOLETE` (fatal) with a diagnostic screenshot — making failures **actionable** instead of silent.

### 5. Structured Error Codes with Self-Healing

Every error carries a `severity` (`fatal` | `recoverable` | `warning`) and, when applicable, a `suggested_recovery` array:

| Code | Severity | Recovery Action |
|:---|:---|:---|
| `UNAUTHENTICATED` | recoverable | Auto-delegate to `xhs-auth.authenticate` |
| `TIMEOUT` | recoverable | Exponential retry (2x delay, max 3) |
| `RATE_LIMITED` | recoverable | Sleep 60s, retry, escalate |
| `SELECTOR_OBSOLETE` | fatal | Human-in-the-loop maintenance required |
| `AUTH_MAX_RETRY` | fatal | Manual authentication required |
| `CONTENT_POLICY_VIOLATION` | fatal | Human review required |

The orchestrator interprets `suggested_recovery` automatically. A recoverable auth error triggers re-authentication without human intervention. A fatal error halts the workflow and surfaces a clear next step.

### 6. Eval-Driven Development

Every skill includes `evals/evals.json` — a suite of testable assertions evaluated by an LLM judge:

```bash
# Run all skill evals with baseline comparison
npm run eval

# Static validation (no LLM calls)
npm run eval:static

# Validate JSON schemas
npm run validate:schemas
```

Evals cover happy paths, edge cases (empty results, timeouts), and security scenarios (unauthenticated access attempts). The CI pipeline fails if the pass rate drops below 80%.

### 7. State Machine Lifecycle

Session state is not an afterthought. It is a first-class citizen with strict phase transitions:

```
                    ┌─────────────┐
                    │    idle     │
                    └──────┬──────┘
                           │ authenticate()
                    ┌──────▼──────┐
                    │authenticating│
                    └──────┬──────┘
                           │ success
                    ┌──────▼──────┐     ┌─────────────┐
         ┌─────────│authenticated│◄────┤   verify()  │
         │         └──────┬──────┘     │ (refresh)   │
         │                │ search()   └─────────────┘
         │         ┌──────▼──────┐
         │         │  searching  │
         │         └──────┬──────┘
         │                │ extract()
         │         ┌──────▼──────┐
         │         │ extracting  │
         │         └──────┬──────┘
         │                │ publish()
         │         ┌──────▼──────┐
         │         │ publishing  │
         │         └──────┬──────┘
         │                │ done
         │         ┌──────▼──────┐
         └────────►│  completed  │
                   └─────────────┘
                           │
              error()      │
         ┌─────────────────┘
         │
    ┌────▼────┐
    │  error  │
    └─────────┘
```

State is persisted to `/tmp/session-state.json` after every phase change. Skills can resume from any phase without repeating completed work.

### 8. Human-in-the-Loop by Design

Automation does not mean unsupervised. RedNote Copilot explicitly supports human collaboration:

- **QR login**: Agent captures screenshot, user scans code, agent polls for completion
- **SMS login**: Agent fills phone number, user inputs code, agent completes flow
- **Preview gates**: Content generation and image creation are intentionally outside the publish skill — the orchestrator can pause for human approval before calling `xhs-publish`

Cookie-based auth is available for fully headless runs, but human-in-the-loop is always the safest default.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                      Agent / CLI                             │
│  (Claude Code, Codex, Gemini CLI, Custom Agent)              │
└──────────────────────┬──────────────────────────────────────┘
                       │ reads SKILL.md, calls via Function Calling
┌──────────────────────▼──────────────────────────────────────┐
│                    Atomic Skills                             │
│  ┌─────────────┐  ┌─────────────────┐  ┌─────────────────┐  │
│  │  xhs-auth   │  │xhs-search-extract│  │  xhs-publish    │  │
│  │  SKILL.md   │  │    SKILL.md     │  │   SKILL.md      │  │
│  │  evals.json │  │   evals.json    │  │   evals.json    │  │
│  └──────┬──────┘  └────────┬────────┘  └────────┬────────┘  │
│         │                  │                    │            │
│         └──────────────────┴────────────────────┘            │
│                            │                                 │
│                   ┌────────▼────────┐                        │
│                   │ xhs-orchestrator │                        │
│                   │    SKILL.md      │                        │
│                   │   evals.json     │                        │
│                   └────────┬─────────┘                        │
└────────────────────────────┼─────────────────────────────────┘
                             │ delegates browser_action calls
┌────────────────────────────▼─────────────────────────────────┐
│              browser_action Adapter (Python)                 │
│         (Playwright / Puppeteer / CDP — swappable)           │
└────────────────────────────┬─────────────────────────────────┘
                             │
                    ┌────────▼────────┐
                    │  xiaohongshu.com │
                    └─────────────────┘
```

---

## Quick Start

### Prerequisites

- Python >= 3.10
- Node.js >= 18
- Playwright (for browser automation)

### Install

```bash
# Clone
git clone <repo-url>
cd rednote-copilot

# Python dependencies
pip install -r requirements.txt
playwright install chromium

# Node dependencies (for evals)
npm install
```

### Validate Schemas

```bash
npm run validate:schemas
# ✓ tools/schemas/browser-action.json
# ✓ tools/schemas/session-state.json
# ✓ config/selectors.json
# All schemas valid.
```

### Run Evals

```bash
# Static validation (fast, no LLM calls)
npm run eval:static

# Full eval suite with LLM judge (requires OPENAI_API_KEY)
npm run eval
```

### Use a Skill

Each skill is self-documenting. Read its `SKILL.md` for exact usage:

```bash
cat skills/xhs-auth/SKILL.md      # Authentication flows
cat skills/xhs-publish/SKILL.md   # Publishing workflow
cat skills/xhs-orchestrator/SKILL.md  # End-to-end composition
```

---

## Skill Directory

```
skills/
├── xhs-auth/
│   ├── SKILL.md                  # Auth skill contract
│   └── evals/
│       ├── evals.json            # 3 eval cases (qrcode, cookie, max-retry)
│       └── files/
│           └── sample-cookies.json
├── xhs-search-extract/
│   ├── SKILL.md                  # Search & extract contract
│   └── evals/
│       └── evals.json            # 4 eval cases (happy path, empty, unauth, timeout)
├── xhs-publish/
│   ├── SKILL.md                  # Publish contract
│   └── evals/
│       └── evals.json            # 4 eval cases (happy path, invalid, policy, unauth)
└── xhs-orchestrator/
    ├── SKILL.md                  # Workflow orchestration contract
    └── evals/
        └── evals.json            # 3 eval cases (search-only, full pipeline, auth failure)
```

---

## CI / CD

The GitHub Actions workflow triggers on every change to `skills/**`, `tools/**`, or `config/**`:

1. Validates all JSON schemas
2. Installs `agent-skills-eval`
3. Runs baseline evals with strict mode
4. Generates HTML report artifact
5. Fails the build if pass rate < 80%

```yaml
# .github/workflows/skill-eval.yml
on:
  pull_request:
    paths: ['skills/**', 'tools/**', 'config/**']
  push:
    branches: [main]
```

---

## Error Code Reference

| Code | Severity | Auto-Recoverable | Recovery Action |
|:---|:---|:---|:---|
| `ELEMENT_NOT_FOUND` | recoverable | Yes (fallback selectors) | Try fallbacks → refresh → switch viewport |
| `TIMEOUT` | recoverable | Yes (exponential retry) | Retry with 2x delay, max 3 |
| `UNAUTHENTICATED` | recoverable | Yes (call xhs-auth) | Delegate to `xhs-auth.authenticate` |
| `RATE_LIMITED` | recoverable | Yes (wait 60s) | Sleep 60s, retry, escalate |
| `SEARCH_UNAVAILABLE` | recoverable | Yes (refresh retry) | Refresh and retry x2 |
| `SELECTOR_OBSOLETE` | fatal | No | Human-in-the-loop maintenance |
| `AUTH_MAX_RETRY` | fatal | No | Manual authentication required |
| `INVALID_INPUT` | recoverable | Yes (request clarification) | Return specific missing fields |
| `CONTENT_POLICY_VIOLATION` | fatal | No | Human review required |
| `PERMISSION_DENIED` | fatal | No | Reject immediately, log audit |
| `WORKFLOW_BLOCKED` | fatal | No | Fix auth then retry workflow |

---

## Design Principles

1. **Single Responsibility** — Each skill does one thing and does it well.
2. **Explicit Contracts** — SKILL.md is the API. If it is not in the skill contract, it is not supported.
3. **Fail Loud, Recover Safe** — Every error has a severity, a code, and a suggested recovery path. No silent failures.
4. **State is Truth** — The session state file is the single source of truth. Skills read it, update it, and persist it.
5. **Agent Agnostic** — SKILL.md uses abstract tool names (`browser_action`, `data_extract`). The adapter maps them to Playwright, Puppeteer, or a real CDP agent.
6. **Eval First** — Every skill ships with evals before it ships to production. If you cannot test it, you cannot trust it.

---

## License

MIT
