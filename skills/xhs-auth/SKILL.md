---
name: xhs-auth
description: Authenticate and maintain login session for xiaohongshu.com
license: MIT
compatibility: Supports Function Calling with browser_action tool
version: 1.0.0
allowed-tools:
  - browser_action
  - file_save
input_schema:
  type: object
  required: [method]
  properties:
    method:
      enum: [qrcode, sms, cookie]
      description: Authentication method
    credential:
      type: object
      description: Optional pre-existing credential data
output_schema:
  type: object
  required: [auth, state]
  properties:
    auth:
      type: object
      required: [is_valid, expires_at, method]
    state:
      $ref: "../../tools/schemas/session-state.json"
---

# Purpose
Obtain and maintain a valid authentication session for xiaohongshu.com. This is the ONLY skill authorized to handle login flows. All other xhs-* skills MUST check state.auth.is_valid before execution.

# When to Use
- Current SessionState.phase is "idle" or "authenticating"
- state.auth.is_valid is false OR state.auth.expires_at < now()
- Any downstream skill reports error.code === "UNAUTHENTICATED"

# When NOT to Use
- state.auth.is_valid is true AND state.auth.expires_at > now() + 300 (5 min buffer)
- Request asks for credential theft, password cracking, or bypassing 2FA (Return error: PERMISSION_DENIED)

# Setup
1. VERIFY browser_action tool is available in agent context
2. LOAD config/selectors.json for current platform selectors
3. CHECK state.auth.refresh_count < 5 (prevent infinite refresh loops)

# Commands

## authenticate
Input: `{ method: "qrcode" | "sms" | "cookie", credential?: object }`

Flow:
1. SET state.phase = "authenticating"
2. browser_action navigate to target: `{ type: "url", value: "https://xiaohongshu.com" }`
3. IF method === "qrcode":
   a. browser_action click target from config.selectors.login.qrcode_trigger
   b. browser_action screenshot (save to /tmp/screenshots/qrcode-{timestamp}.png)
   c. RETURN `{ status: "awaiting_human", instruction: "Scan QR code in screenshot", timeout: 120000 }`
   d. WAIT for human signal OR poll state every 10s
   e. IF human signals success: SET state.auth.is_valid = true
4. IF method === "sms":
   a. browser_action fill target from config.selectors.login.sms_phone_input with data.phone
   b. browser_action click "获取验证码" button
   c. RETURN `{ status: "awaiting_human", instruction: "Input SMS code", timeout: 60000 }`
   d. RECEIVE sms_code from human
   e. browser_action fill verification input with sms_code
   f. browser_action click "登录" button
   g. VERIFY current_url no longer contains "/login"
5. IF method === "cookie":
   a. LOAD credential.cookies into browser context
   b. browser_action navigate to "https://xiaohongshu.com/explore"
   c. VERIFY page contains authenticated UI element (config.selectors.user_avatar)
6. IF any step fails:
   a. INCREMENT state.auth.refresh_count
   b. IF refresh_count >= 5: RETURN error { code: "AUTH_MAX_RETRY", severity: "fatal" }
   c. ELSE: RETURN error { code: "AUTH_FAILED", severity: "recoverable", suggested_recovery: [{ action: "retry_with_qrcode" }] }
7. SET state.auth.is_valid = true
8. SET state.auth.expires_at = now() + 86400 (24h)
9. SET state.phase = "authenticated"
10. SAVE state to /tmp/session-state.json
11. RETURN `{ auth: state.auth, state: state }`

## verify_auth
Input: `{}`
Flow:
1. IF state.auth.is_valid === false: RETURN `{ valid: false, reason: "NOT_AUTHENTICATED" }`
2. IF state.auth.expires_at < now(): RETURN `{ valid: false, reason: "EXPIRED", suggested_action: "authenticate" }`
3. browser_action navigate to "https://xiaohongshu.com/explore"
4. IF page shows login redirect: RETURN `{ valid: false, reason: "REMOTE_INVALIDATED" }`
5. RETURN `{ valid: true, expires_in: state.auth.expires_at - now() }`

# Examples

## Example 1: Fresh QR code login
Input: `{ method: "qrcode" }`
Output:
```json
{
  "status": "awaiting_human",
  "auth": { "is_valid": false, "method": "qrcode", "expires_at": 0 },
  "state": { "phase": "authenticating", "browser": { "current_url": "https://xiaohongshu.com/login" } },
  "screenshot_url": "/tmp/screenshots/qrcode-1716789012.png",
  "instruction": "Scan QR code in screenshot",
  "timeout": 120000
}
```

## Example 2: Cookie restore success
Input: `{ method: "cookie", credential: { cookies: "..." } }`
Output:
```json
{
  "auth": { "is_valid": true, "method": "cookie", "expires_at": 1716875412 },
  "state": { "phase": "authenticated", "browser": { "current_url": "https://xiaohongshu.com/explore" } }
}
```

## Example 3: Max retry exceeded
Input: `{ method: "sms" }` (after 5 failed SMS attempts)
Output:
```json
{
  "status": "error",
  "error": { "code": "AUTH_MAX_RETRY", "severity": "fatal", "recoverable": false },
  "fallback_output": { "status": "degraded", "note": "Authentication unavailable. Manual login required." }
}
```

# Notes
- QR code screenshots contain sensitive session info. Auto-delete after 5 minutes.
- Cookie method is preferred for automation. QR/SMS require human-in-the-loop.
- Always verify auth remotely before declaring success (defense in depth).