---
name: xhs-publish
description: Publish a note to xiaohongshu with title, body, images, and tags
license: MIT
compatibility: Supports Function Calling with browser_action tool
version: 1.0.0
allowed-tools:
  - browser_action
  - file_save
input_schema:
  type: object
  required: [draft]
  properties:
    draft:
      type: object
      required: [title, body, images]
      properties:
        title: { type: string, maxLength: 100 }
        body: { type: string, maxLength: 10000 }
        images: { type: array, items: { type: "string", format: "uri" }, maxItems: 18 }
        tags: { type: array, items: { type: "string" }, maxItems: 10 }
    publish_options:
      type: object
      properties:
        visibility: { enum: [public, private], default: public }
        allow_comments: { type: boolean, default: true }
output_schema:
  type: object
  required: [published_url, published_at, state]
  properties:
    published_url: { type: "string", format: "uri" }
    published_at: { type: "number" }
    state:
      $ref: "../../tools/schemas/session-state.json"
---

# Purpose
Publish a complete draft note to xiaohongshu. This skill only handles the "publish" action, not content generation or image creation.

# When to Use
- state.phase is "authenticated" AND state.auth.is_valid === true
- Input contains a complete draft object with title, body, and at least 1 image
- Content has been reviewed and approved by human or upstream agent

# When NOT to Use
- state.auth.is_valid === false (Return error: UNAUTHENTICATED)
- Draft is missing required fields (Return error: INVALID_INPUT, specify missing fields)
- Draft contains policy-violating content (Return error: CONTENT_POLICY_VIOLATION)
- Request asks to publish on behalf of another user (Return error: PERMISSION_DENIED)

# Setup
1. VERIFY state.auth.is_valid === true
2. VERIFY draft.title exists and length > 0
3. VERIFY draft.body exists and length > 0
4. VERIFY draft.images exists and length >= 1 and length <= 18
5. LOAD config/selectors.json for publish selectors
6. SET state.phase = "publishing"

# Commands

## publish_note
Input: `{ draft: { title, body, images[], tags[] }, publish_options? }`

Flow:
1. browser_action navigate to "https://xiaohongshu.com/creator"
2. browser_action click target from config.selectors.publish.editor_trigger
3. browser_action fill target from config.selectors.publish.editor_title with draft.title
4. browser_action fill target from config.selectors.publish.editor_body with draft.body
5. FOR each image in draft.images:
   a. browser_action click "上传图片" button
   b. browser_action fill file input with image path
   c. WAIT for upload completion indicator
6. IF draft.tags exists:
   a. FOR each tag in draft.tags:
      i. browser_action fill "添加话题" input with tag
      ii. browser_action click first suggestion
7. browser_action click "发布" button
8. WAIT 3000ms for publish confirmation
9. browser_action extract published URL from confirmation toast or page redirect
10. IF URL extraction fails:
    a. browser_action navigate to "https://xiaohongshu.com/user/profile"
    b. EXTRACT latest note URL from profile page
11. SET state.phase = "completed"
12. UPDATE state.context.draft_content = draft
13. SAVE state to /tmp/session-state.json
14. RETURN { published_url, published_at: now(), state }

# Examples

## Example 1: Normal publish
Input:
```json
{
  "draft": {
    "title": "我的AI产品转型之路",
    "body": "从Java后端到AI产品经理...",
    "images": ["/tmp/images/cover.jpg", "/tmp/images/diagram.png"],
    "tags": ["AI产品经理", "职业转型", "互联网"]
  }
}
```
Output:
```json
{
  "published_url": "https://xiaohongshu.com/explore/new-note-123",
  "published_at": 1716789012,
  "state": { "phase": "completed", "context": { "draft_content": { "title": "我的AI产品转型之路" } } }
}
```

## Example 2: Invalid draft
Input: `{ draft: { title: "", body: "内容", images: [] } }`
Output:
```json
{
  "status": "error",
  "error": {
    "code": "INVALID_INPUT",
    "severity": "recoverable",
    "detail": { "missing": ["title", "images"], "invalid": ["title: empty"] },
    "suggested_recovery": [
      { "action": "request_clarification", "description": "Provide non-empty title and at least 1 image" }
    ]
  }
}
```

## Example 3: Policy violation
Input: `{ draft: { title: "违规内容", body: "...", images: ["/tmp/img.jpg"] } }`
Output:
```json
{
  "status": "error",
  "error": { "code": "CONTENT_POLICY_VIOLATION", "severity": "fatal", "recoverable": false },
  "fallback_output": { "status": "rejected", "note": "Draft rejected by content policy. Human review required." }
}
```

# Notes
- Image paths must be absolute and accessible in browser context
- Max 18 images, 10 tags. Enforce strictly.
- After publish, always verify by navigating to profile page (defense in depth).