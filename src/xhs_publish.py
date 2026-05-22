#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
xhs-publish: Atomic skill for publishing notes to xiaohongshu.
Refactored from xhs_auto.py XHSBrowserPublisher._upload_images(),
_input_title(), _input_content().
"""

import json
import time
from typing import Dict, List, Optional
from pathlib import Path


class PublishSkill:
    """Publish skill for xiaohongshu."""

    def __init__(self, browser_action, config_path: str = "config/selectors.json"):
        self.browser_action = browser_action
        self.selectors = self._load_selectors(config_path)

    def _load_selectors(self, path: str) -> Dict:
        """Load platform selectors from config."""
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def _resolve_selector(self, selector_config: Dict) -> str:
        """Resolve selector with fallback chain."""
        return selector_config.get("primary", selector_config.get("fallbacks", [""])[0])

    def _validate_draft(self, draft: Dict) -> tuple[bool, Optional[Dict]]:
        """Validate draft input. Returns (is_valid, error_response)."""
        missing = []
        invalid = []

        title = draft.get("title", "")
        if not title or len(title) == 0:
            missing.append("title")
            invalid.append("title: empty")
        elif len(title) > 100:
            invalid.append("title: exceeds maxLength 100")

        body = draft.get("body", "")
        if not body or len(body) == 0:
            missing.append("body")
            invalid.append("body: empty")
        elif len(body) > 10000:
            invalid.append("body: exceeds maxLength 10000")

        images = draft.get("images", [])
        if not images or len(images) == 0:
            missing.append("images")
            invalid.append("images: empty")
        elif len(images) > 18:
            invalid.append("images: exceeds maxItems 18")

        tags = draft.get("tags", [])
        if len(tags) > 10:
            invalid.append("tags: exceeds maxItems 10")

        if missing or invalid:
            return False, {
                "status": "error",
                "error": {
                    "code": "INVALID_INPUT",
                    "severity": "recoverable",
                    "recoverable": True,
                    "detail": {"missing": missing, "invalid": invalid},
                    "suggested_recovery": [
                        {
                            "action": "request_clarification",
                            "description": "Provide non-empty title and at least 1 image"
                        }
                    ]
                }
            }

        return True, None

    def publish_note(
        self,
        draft: Dict,
        publish_options: Optional[Dict] = None,
        state: Optional[Dict] = None
    ) -> Dict:
        """
        Publish a note to xiaohongshu.

        Args:
            draft: Draft content {title, body, images[], tags[]}
            publish_options: Optional publish options
            state: Current session state

        Returns:
            Dict with published_url, published_at, and state
        """
        # Validate auth
        if not state or not state.get("auth", {}).get("is_valid", False):
            return {
                "status": "error",
                "error": {
                    "code": "UNAUTHENTICATED",
                    "severity": "recoverable",
                    "recoverable": True
                },
                "suggested_recovery": [
                    {
                        "action": "call_skill",
                        "skill": "xhs-auth",
                        "description": "Authenticate before publishing"
                    }
                ],
                "state": state or {}
            }

        # Validate draft
        is_valid, error_response = self._validate_draft(draft)
        if not is_valid:
            error_response["state"] = state
            return error_response

        # Set publishing phase
        state["phase"] = "publishing"
        state["meta"]["updated_at"] = int(time.time())

        try:
            # Navigate to creator page
            self.browser_action.navigate("https://creator.xiaohongshu.com/publish/publish")

            # Wait for page load
            self.browser_action.wait_for_load_state("networkidle")

            # Fill title
            title_selector = self._resolve_selector(
                self.selectors["selectors"]["publish"]["editor_title"]
            )
            self.browser_action.fill(title_selector, draft["title"])

            # Fill body (combine body and tags)
            full_body = draft["body"]
            if draft.get("tags"):
                full_body += "\n\n" + " ".join(f"#{tag}" for tag in draft["tags"])

            # Try multiple content input selectors
            content_selectors = [
                'textarea[placeholder*="正文"]',
                'textarea[placeholder*="填写正文"]',
                '[class*="content"] textarea',
                '[class*="content-input"]',
                'div[contenteditable="true"]'
            ]
            content_filled = False
            for selector in content_selectors:
                try:
                    self.browser_action.fill(selector, full_body)
                    content_filled = True
                    break
                except Exception:
                    continue

            if not content_filled:
                raise Exception("Could not find content input field")

            # Upload images
            image_paths = draft.get("images", [])
            if image_paths:
                upload_selectors = [
                    'input[type="file"]',
                    '[class*="upload"]',
                    '[class*="image-upload"]',
                    'text=上传图片'
                ]
                file_input = None
                for selector in upload_selectors:
                    try:
                        if self.browser_action.count(selector) > 0:
                            file_input = selector
                            break
                    except Exception:
                        continue

                if file_input:
                    self.browser_action.upload_files(file_input, image_paths)
                    time.sleep(3)  # Wait for upload

            # Click publish
            self.browser_action.click('text=发布')

            # Wait for confirmation
            time.sleep(3)

            # Try to extract published URL
            published_url = None
            try:
                # Try confirmation toast or page redirect
                current_url = self.browser_action.get_url()
                if "/explore/" in current_url:
                    published_url = current_url
            except Exception:
                pass

            # Fallback: check profile page
            if not published_url:
                try:
                    self.browser_action.navigate("https://xiaohongshu.com/user/profile")
                    time.sleep(2)
                    # Try to extract latest note URL
                    latest_note = self.browser_action.get_attribute(
                        '[class*="note"] a:first-child',
                        "href"
                    )
                    if latest_note:
                        published_url = latest_note
                except Exception:
                    pass

            # Update state
            state["phase"] = "completed"
            state["context"]["draft_content"] = draft
            state["meta"]["updated_at"] = int(time.time())

            # Save state
            Path("/tmp").mkdir(parents=True, exist_ok=True)
            with open("/tmp/session-state.json", "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=False, indent=2)

            published_at = int(time.time())

            return {
                "published_url": published_url or "https://xiaohongshu.com/explore/unknown",
                "published_at": published_at,
                "state": state
            }

        except Exception as e:
            state["phase"] = "error"
            state["error"] = {
                "code": "PUBLISH_FAILED",
                "severity": "recoverable",
                "recoverable": True,
                "last_failed_action": str(e)
            }
            return {
                "status": "error",
                "error": state["error"],
                "state": state
            }