# RedNote Copilot

> **AI-native automation for xiaohongshu (小红书 / RedNote), built as composable atomic skills.**

RedNote Copilot is not a monolithic script. It is a **skill-first architecture** where every capability — authentication, search, publish, orchestration — is an independent, testable, and agent-callable unit. Each skill exposes a `SKILL.md` contract that any AI agent (Claude Code, Codex, Gemini CLI) can read and execute via Function Calling.

---

## Why RedNote Copilot?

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
