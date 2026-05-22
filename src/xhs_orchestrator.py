#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
xhs-orchestrator: Workflow orchestrator for xiaohongshu atomic skills.
Chains auth -> search -> optional publish in correct sequence.
"""

import json
import time
from typing import Dict, List, Optional
from pathlib import Path

from xhs_auth import AuthSkill
from xhs_search_extract import SearchExtractSkill
from xhs_publish import PublishSkill


class OrchestratorSkill:
    """Orchestrator for xiaohongshu end-to-end workflows."""

    def __init__(self, browser_action, config_path: str = "config/selectors.json"):
        self.browser_action = browser_action
        self.auth_skill = AuthSkill(browser_action, config_path)
        self.search_skill = SearchExtractSkill(browser_action, config_path)
        self.publish_skill = PublishSkill(browser_action, config_path)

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

    def _load_state(self) -> Dict:
        """Load state from /tmp/session-state.json if exists."""
        state_path = Path("/tmp/session-state.json")
        if state_path.exists():
            try:
                with open(state_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                pass
        return self._init_state()

    def _save_state(self, state: Dict):
        """Persist state to /tmp/session-state.json."""
        state["meta"]["updated_at"] = int(time.time())
        Path("/tmp").mkdir(parents=True, exist_ok=True)
        with open("/tmp/session-state.json", "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)

    def run_workflow(
        self,
        workflow: str,
        params: Dict,
        state: Optional[Dict] = None
    ) -> Dict:
        """
        Run a workflow: search_only or search_and_publish.

        Args:
            workflow: "search_only" | "search_and_publish"
            params: Workflow parameters {keyword, limit, draft_template}
            state: Optional existing session state

        Returns:
            Dict with workflow result, steps_executed, and final_state
        """
        state = state or self._load_state()
        steps_executed = []

        # Step 1: Auth
        steps_executed.append("auth")
        auth_result = self.auth_skill.verify_auth()

        if not auth_result.get("valid", False):
            # Try cookie auth first, then qrcode
            auth_result = self.auth_skill.authenticate("cookie", {})
            if auth_result.get("status") == "error":
                # Cookie failed, try qrcode
                auth_result = self.auth_skill.authenticate("qrcode")
                if auth_result.get("status") == "error":
                    state["phase"] = "error"
                    state["error"] = {
                        "code": "WORKFLOW_BLOCKED",
                        "severity": "fatal",
                        "recoverable": False,
                        "reason": "Authentication failed"
                    }
                    self._save_state(state)
                    return {
                        "workflow": workflow,
                        "steps_executed": steps_executed,
                        "error": state["error"],
                        "final_state": state
                    }

            # Update state from auth
            if "state" in auth_result:
                state.update(auth_result["state"])

        # Step 2: Search
        steps_executed.append("search")
        keyword = params.get("keyword", "")
        limit = params.get("limit", 10)

        search_result = self.search_skill.search_and_extract(
            keyword=keyword,
            limit=limit,
            sort=params.get("sort", "general"),
            state=state
        )

        # Handle search errors
        if search_result.get("status") == "error":
            error = search_result.get("error", {})
            state["error"] = error
            self._save_state(state)

            # If recoverable, try once
            if error.get("severity") == "recoverable" and error.get("recoverable", False):
                # Wait and retry once
                time.sleep(5)
                search_result = self.search_skill.search_and_extract(
                    keyword=keyword,
                    limit=limit,
                    state=state
                )
                if search_result.get("status") == "error":
                    return {
                        "workflow": workflow,
                        "steps_executed": steps_executed,
                        "error": search_result.get("error"),
                        "final_state": state
                    }
            else:
                return {
                    "workflow": workflow,
                    "steps_executed": steps_executed,
                    "error": error,
                    "final_state": state
                }

        # Update state from search
        if "state" in search_result:
            state = search_result["state"]

        # If search_only, return results
        if workflow == "search_only":
            self._save_state(state)
            return {
                "workflow": workflow,
                "steps_executed": steps_executed,
                "results": {
                    "extracted": search_result.get("results", [])
                },
                "final_state": state
            }

        # Step 3: Publish (only for search_and_publish)
        if workflow == "search_and_publish":
            steps_executed.append("publish")

            # Generate draft from template + results
            draft = self._generate_draft(params, search_result.get("results", []))

            publish_result = self.publish_skill.publish_note(
                draft=draft,
                state=state
            )

            # Handle publish errors
            if publish_result.get("status") == "error":
                error = publish_result.get("error", {})
                state["error"] = error
                self._save_state(state)
                return {
                    "workflow": workflow,
                    "steps_executed": steps_executed,
                    "error": error,
                    "final_state": state
                }

            # Update state from publish
            if "state" in publish_result:
                state = publish_result["state"]

            self._save_state(state)
            return {
                "workflow": workflow,
                "steps_executed": steps_executed,
                "results": {
                    "extracted": search_result.get("results", []),
                    "published_url": publish_result.get("published_url", "")
                },
                "final_state": state
            }

        # Unknown workflow
        return {
            "workflow": workflow,
            "steps_executed": steps_executed,
            "error": {
                "code": "INVALID_WORKFLOW",
                "severity": "recoverable",
                "recoverable": True
            },
            "final_state": state
        }

    def _generate_draft(self, params: Dict, results: List[Dict]) -> Dict:
        """Generate a draft from template and search results."""
        template = params.get("draft_template", "")
        keyword = params.get("keyword", "")

        if template:
            count = len(results)
            title = template.replace("{{count}}", str(count)).replace("{{keyword}}", keyword)
        else:
            title = f"整理了{len(results)}篇关于{keyword}的热门笔记"

        # Build body from results
        body_parts = [f"#{keyword} 精选内容整理\n\n"]
        for i, result in enumerate(results, 1):
            body_parts.append(f"{i}. {result.get('title', '')}")
            body_parts.append(f"   作者: {result.get('author', '')}")
            body_parts.append(f"   点赞: {result.get('likes', 0)}")
            body_parts.append("")

        body = "\n".join(body_parts)

        return {
            "title": title[:100],  # Enforce maxLength
            "body": body[:10000],  # Enforce maxLength
            "images": [],  # Will need manual image selection or generation
            "tags": [keyword]
        }