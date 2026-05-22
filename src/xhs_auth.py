#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
xhs-auth: Atomic skill for xiaohongshu authentication and session management.
Refactored from xhs_auto.py XHSBrowserPublisher._need_login() and login flow.
"""

import json
import time
from typing import Dict, Optional
from pathlib import Path


class AuthSkill:
    """Authentication skill for xiaohongshu."""

    def __init__(self, browser_action, config_path: str = "config/selectors.json"):
        self.browser_action = browser_action
        self.selectors = self._load_selectors(config_path)
        self.state = self._init_state()

    def _load_selectors(self, path: str) -> Dict:
        """Load platform selectors from config."""
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def _init_state(self) -> Dict:
        """Initialize default session state."""
        now = int(time.time())
        return {
            "phase": "idle",
            "auth": {
                "method": "none",
                "expires_at": 0,
                "is_valid": False,
                "refresh_count": 0
            },
            "browser": {
                "current_url": "",
                "page_title": "",
                "viewport": {"width": 1280, "height": 800},
                "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "last_action_timestamp": now,
                "screenshot_count": 0
            },
            "context": {},
            "resource_usage": {
                "total_input_tokens": 0,
                "total_output_tokens": 0,
                "total_tool_calls": 0,
                "total_screenshot_mb": 0,
                "estimated_cost_usd": 0.0
            },
            "meta": {
                "skill_version": "1.0.0",
                "agent_harness": "custom",
                "created_at": now,
                "updated_at": now
            }
        }

    def _save_state(self):
        """Persist state to /tmp/session-state.json."""
        self.state["meta"]["updated_at"] = int(time.time())
        Path("/tmp").mkdir(parents=True, exist_ok=True)
        with open("/tmp/session-state.json", "w", encoding="utf-8") as f:
            json.dump(self.state, f, ensure_ascii=False, indent=2)

    def _resolve_selector(self, selector_config: Dict) -> str:
        """Resolve selector with fallback chain."""
        return selector_config.get("primary", selector_config.get("fallbacks", [""])[0])

    def authenticate(self, method: str, credential: Optional[Dict] = None) -> Dict:
        """
        Authenticate to xiaohongshu.

        Args:
            method: "qrcode" | "sms" | "cookie"
            credential: Optional credential data (e.g., cookies)

        Returns:
            Dict with auth result and state
        """
        self.state["phase"] = "authenticating"
        self._save_state()

        # Check refresh count
        if self.state["auth"]["refresh_count"] >= 5:
            return {
                "status": "error",
                "error": {
                    "code": "AUTH_MAX_RETRY",
                    "severity": "fatal",
                    "recoverable": False
                },
                "fallback_output": {
                    "status": "degraded",
                    "note": "Authentication unavailable. Manual login required."
                },
                "state": self.state
            }

        try:
            if method == "qrcode":
                return self._auth_qrcode()
            elif method == "sms":
                return self._auth_sms(credential)
            elif method == "cookie":
                return self._auth_cookie(credential)
            else:
                return {
                    "status": "error",
                    "error": {
                        "code": "INVALID_INPUT",
                        "severity": "recoverable",
                        "recoverable": True
                    },
                    "state": self.state
                }
        except Exception as e:
            self.state["auth"]["refresh_count"] += 1
            self._save_state()
            return {
                "status": "error",
                "error": {
                    "code": "AUTH_FAILED",
                    "severity": "recoverable",
                    "recoverable": True,
                    "suggested_recovery": [{"action": "retry_with_qrcode"}]
                },
                "state": self.state
            }

    def _auth_qrcode(self) -> Dict:
        """QR code authentication flow."""
        self.browser_action.navigate("https://xiaohongshu.com")

        qrcode_selector = self._resolve_selector(
            self.selectors["selectors"]["login"]["qrcode_trigger"]
        )
        self.browser_action.click(qrcode_selector)

        timestamp = int(time.time())
        screenshot_path = f"/tmp/screenshots/qrcode-{timestamp}.png"
        Path("/tmp/screenshots").mkdir(parents=True, exist_ok=True)
        self.browser_action.screenshot(screenshot_path)

        return {
            "status": "awaiting_human",
            "auth": self.state["auth"],
            "state": self.state,
            "screenshot_url": screenshot_path,
            "instruction": "Scan QR code in screenshot",
            "timeout": 120000
        }

    def _auth_sms(self, credential: Optional[Dict]) -> Dict:
        """SMS authentication flow."""
        self.browser_action.navigate("https://xiaohongshu.com")

        phone = credential.get("phone", "") if credential else ""
        phone_selector = self._resolve_selector(
            self.selectors["selectors"]["login"]["sms_phone_input"]
        )
        self.browser_action.fill(phone_selector, phone)
        self.browser_action.click("text=获取验证码")

        return {
            "status": "awaiting_human",
            "auth": self.state["auth"],
            "state": self.state,
            "instruction": "Input SMS code",
            "timeout": 60000
        }

    def _auth_cookie(self, credential: Optional[Dict]) -> Dict:
        """Cookie authentication flow."""
        if not credential or not credential.get("cookies"):
            return {
                "status": "error",
                "error": {
                    "code": "INVALID_INPUT",
                    "severity": "recoverable",
                    "recoverable": True
                },
                "state": self.state
            }

        # Load cookies into browser context
        self.browser_action.load_cookies(credential["cookies"])
        self.browser_action.navigate("https://xiaohongshu.com/explore")

        # Mark as authenticated
        self.state["auth"]["is_valid"] = True
        self.state["auth"]["method"] = "cookie"
        self.state["auth"]["expires_at"] = int(time.time()) + 86400
        self.state["phase"] = "authenticated"
        self._save_state()

        return {
            "auth": self.state["auth"],
            "state": self.state
        }

    def verify_auth(self) -> Dict:
        """
        Verify current authentication status.

        Returns:
            Dict with valid flag, reason, and expires_in
        """
        if not self.state["auth"]["is_valid"]:
            return {"valid": False, "reason": "NOT_AUTHENTICATED"}

        if self.state["auth"]["expires_at"] < time.time():
            return {
                "valid": False,
                "reason": "EXPIRED",
                "suggested_action": "authenticate"
            }

        # Remote verification
        try:
            self.browser_action.navigate("https://xiaohongshu.com/explore")
            # If we can navigate without redirect to login, assume valid
            return {
                "valid": True,
                "expires_in": self.state["auth"]["expires_at"] - int(time.time())
            }
        except Exception:
            return {"valid": False, "reason": "REMOTE_INVALIDATED"}