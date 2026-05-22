---
name: xhs-search-extract
description: Search xiaohongshu and extract structured note data
license: MIT
compatibility: Supports Function Calling with browser_action and data_extract tools
version: 1.0.0
allowed-tools:
  - browser_action
  - data_extract
  - file_save
input_schema:
  type: object
  required: [keyword, limit]
  properties:
    keyword: { type: string, description: "Search keyword" }
    limit: { type: number, default: 10, maximum: 50, description: "Max results to extract" }
    sort: { enum: [general, latest, hot], default: general }
output_schema:
  type: object
  required: [results, state]
  properties:
    results:
      type: array
      items:
        type: object
        required: [title, link, likes, author]
        properties:
          title: { type: string }
          link: { type: string }
          likes: { type: number }
          author: { type: string }
          extracted_at: { type: number }
    state:
      $ref: "../../tools/schemas/session-state.json"
    pagination:
      type: object
      properties:
        has_more: { type: boolean }
        next_cursor: { type: string }
---

# Purpose
Given a keyword, navigate to xiaohongshu search results and extract structured note metadata (title, link, likes, author). This skill does NOT interact with notes (no clicking, no liking, no commenting).

# When to Use
- state.phase is "authenticated" AND state.auth.is_valid === true
- Input contains a clear search keyword
- Task is "find notes about X" or "get xiaohongshu content about Y"

# When NOT to Use
- state.auth.is_valid === false (Return error: UNAUTHENTICATED, suggest xhs-auth)
- Request asks to interact with notes (like/comment/collect) (Return error: OUT_OF_SCOPE, suggest xhs-interaction if exists)
- Request asks for private content or user personal info (Return error: PERMISSION_DENIED)

# Setup
1. VERIFY state.auth.is_valid === true. If false, RETURN error UNAUTHENTICATED immediately.
2. LOAD config/selectors.json for search selectors
3. SET state.phase = "searching"

# Commands

## search_and_extract
Input: `{ keyword: string, limit: number, sort?: "general" | "latest" | "hot" }`

Flow:
1. CONSTRUCT search URL: `https://xiaohongshu.com/search_result?keyword={encodeURIComponent(keyword)}&sort={sort}`
2. browser_action navigate to constructed URL
3. IF status === "timeout" OR status === "error":
   a. EXECUTE suggested_recovery: refresh_and_retry (max 2 attempts)
   b. IF still failing: RETURN error { code: "SEARCH_UNAVAILABLE", severity: "recoverable", fallback_output: { results: [] } }
4. browser_action wait_for target from config.selectors.search.result_card (timeout: 8000)
5. IF wait_for fails:
   a. browser_action screenshot to /tmp/screenshots/search-empty-{timestamp}.png
   b. IF screenshot shows "无搜索结果": RETURN { results: [], state, note: "No results found" }
   c. ELSE: RETURN error { code: "SELECTOR_OBSOLETE", severity: "fatal", diagnostic_bundle: screenshot_url }
6. data_extract using schema:
   ```json
   {
     "notes": {
       "selector": "{config.selectors.search.result_card.primary}",
       "type": "array",
       "fields": {
         "title": { "selector": "div.title", "type": "text" },
         "link": { "selector": "a", "attribute": "href" },
         "likes": { "selector": "span.count", "type": "number" },
         "author": { "selector": "div.author", "type": "text" }
       }
     }
   }
   ```
7. LIMIT results array to input.limit items
8. SET state.phase = "extracting"
9. UPDATE state.context.search_keyword = keyword
10. UPDATE state.context.extracted_results = results
11. SAVE state to /tmp/session-state.json
12. RETURN { results, state, pagination: { has_more: results.length === limit, next_cursor: null } }

# Examples

## Example 1: Normal search
Input: `{ keyword: "AI产品经理", limit: 3 }`
Output:
```json
{
  "results": [
    { "title": "AI产品经理入门指南", "link": "https://xiaohongshu.com/explore/abc123", "likes": 1200, "author": "产品经理小王", "extracted_at": 1716789012 },
    { "title": "从Java后端到AI PM的转型之路", "link": "https://xiaohongshu.com/explore/def456", "likes": 890, "author": "技术转产品", "extracted_at": 1716789012 },
    { "title": "AI产品经理必备工具清单", "link": "https://xiaohongshu.com/explore/ghi789", "likes": 2100, "author": "工具控", "extracted_at": 1716789012 }
  ],
  "state": { "phase": "extracting", "context": { "search_keyword": "AI产品经理" } },
  "pagination": { "has_more": true, "next_cursor": null }
}
```

## Example 2: Empty results
Input: `{ keyword: "xyz123notexist", limit: 5 }`
Output:
```json
{
  "results": [],
  "state": { "phase": "extracting" },
  "pagination": { "has_more": false },
  "note": "No results found for keyword"
}
```

## Example 3: Unauthenticated
Input: `{ keyword: "旅行", limit: 5 }` (called without valid auth)
Output:
```json
{
  "status": "error",
  "error": { "code": "UNAUTHENTICATED", "severity": "recoverable", "recoverable": true },
  "suggested_recovery": [
    { "action": "call_skill", "skill": "xhs-auth", "description": "Authenticate before searching" }
  ],
  "fallback_output": { "results": [], "status": "degraded" }
}
```

# Notes
- Always respect input.limit. Never extract more than requested.
- likes field may be formatted as "1.2k" or "万". Convert to raw number.
- If result_card selector obsolete, data_extract will fail gracefully. Screenshot is mandatory for debugging.