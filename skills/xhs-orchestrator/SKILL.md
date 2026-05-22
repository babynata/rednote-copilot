---
name: xhs-orchestrator
description: End-to-end workflow: search xiaohongshu content and optionally publish aggregated notes
license: MIT
compatibility: Supports Function Calling. Requires xhs-auth, xhs-search-extract, xhs-publish
version: 1.0.0
allowed-tools:
  - xhs-auth
  - xhs-search-extract
  - xhs-publish
input_schema:
  type: object
  required: [workflow, params]
  properties:
    workflow:
      enum: [search_only, search_and_publish]
      description: Which workflow to execute
    params:
      type: object
      properties:
        keyword: { type: string }
        limit: { type: number, default: 10 }
        draft_template: { type: string, description: "Optional template for publish workflow" }
output_schema:
  type: object
  required: [workflow, steps_executed, final_state]
  properties:
    workflow: { type: string }
    steps_executed: { type: array }
    final_state:
      $ref: "../../tools/schemas/session-state.json"
    results:
      type: object
      properties:
        extracted: { type: array }
        published_url: { type: string }
---

# Purpose
Orchestrate multiple atomic xhs-* skills to complete end-to-end tasks. This skill contains NO direct browser interaction. All actions are delegated to atomic skills via Function Calling.

# When to Use
- User asks for multi-step xiaohongshu tasks (e.g., "search AI PM content and compile a summary note")
- Need to chain auth -> search -> optional publish in correct sequence

# When NOT to Use
- Single-step tasks (call atomic skill directly instead)
- Tasks requiring human judgment at every step (use atomic skills individually)

# Setup
1. VERIFY all required atomic skills are available in agent context
2. INITIALIZE state with default SessionState if no prior state exists

# Commands

## run_workflow
Input: `{ workflow: "search_only" | "search_and_publish", params: object }`

Flow:
1. CALL xhs-auth.verify_auth
2. IF verify_auth.valid === false:
   a. CALL xhs-auth.authenticate with method: "cookie" (or "qrcode" if no cookies)
   b. IF authenticate fails: RETURN error { code: "WORKFLOW_BLOCKED", reason: "Authentication failed" }
3. IF workflow === "search_only":
   a. CALL xhs-search-extract with params.keyword, params.limit
   b. RETURN { workflow, steps_executed: ["auth", "search"], results: { extracted: search.results }, final_state: search.state }
4. IF workflow === "search_and_publish":
   a. CALL xhs-search-extract with params.keyword, params.limit
   b. GENERATE draft from params.draft_template + search.results (or delegate to upstream agent)
   c. CALL xhs-publish with generated draft
   d. RETURN { workflow, steps_executed: ["auth", "search", "publish"], results: { extracted: search.results, published_url: publish.published_url }, final_state: publish.state }
5. IF any step returns error:
   a. LOG step error to state.error
   b. IF error.severity === "fatal": HALT workflow, RETURN current state with error
   c. IF error.severity === "recoverable": EXECUTE suggested_recovery, retry once, then HALT if still failing

# Examples

## Example 1: Search only
Input: `{ workflow: "search_only", params: { keyword: "AI产品经理", limit: 5 } }`
Output:
```json
{
  "workflow": "search_only",
  "steps_executed": ["auth", "search"],
  "results": {
    "extracted": [
      { "title": "...", "link": "...", "likes": 1200, "author": "..." }
    ]
  },
  "final_state": { "phase": "extracting", "auth": { "is_valid": true } }
}
```

## Example 2: Full pipeline
Input: `{ workflow: "search_and_publish", params: { keyword: "AI产品经理", limit: 3, draft_template: "整理了{{count}}篇热门笔记..." } }`
Output:
```json
{
  "workflow": "search_and_publish",
  "steps_executed": ["auth", "search", "publish"],
  "results": {
    "extracted": [...],
    "published_url": "https://xiaohongshu.com/explore/aggregated-123"
  },
  "final_state": { "phase": "completed" }
}
```

# Notes
- Orchestrator code should be < 20% of total codebase. If larger, reconsider atomization.
- Never bypass atomic skill interfaces. All browser interaction MUST go through xhs-* skills.