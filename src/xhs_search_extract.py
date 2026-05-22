#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
xhs-search-extract: Atomic skill for searching xiaohongshu and extracting structured note data.
New capability not present in the original monolithic codebase.
"""

import json
import time
import re
from typing import Dict, List, Optional
from urllib.parse import quote
from pathlib import Path


class SearchExtractSkill:
    """Search and extract skill for xiaohongshu."""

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

    def _parse_likes(self, text: str) -> int:
        """Parse likes text to raw number. Handles '1.2k', '万', etc."""
        text = str(text).strip().replace(",", "")
        if "万" in text:
            match = re.search(r'(\d+\.?\d*)', text)
            if match:
                return int(float(match.group(1)) * 10000)
        if "k" in text.lower():
            match = re.search(r'(\d+\.?\d*)', text)
            if match:
                return int(float(match.group(1)) * 1000)
        match = re.search(r'(\d+)', text)
        return int(match.group(1)) if match else 0

    def search_and_extract(
        self,
        keyword: str,
        limit: int = 10,
        sort: str = "general",
        state: Optional[Dict] = None
    ) -> Dict:
        """
        Search xiaohongshu and extract structured note data.

        Args:
            keyword: Search keyword
            limit: Max results to extract (max 50)
            sort: Sort order (general | latest | hot)
            state: Current session state

        Returns:
            Dict with results, state, and pagination info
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
                        "description": "Authenticate before searching"
                    }
                ],
                "fallback_output": {"results": [], "status": "degraded"},
                "state": state or {}
            }

        state["phase"] = "searching"
        state["meta"]["updated_at"] = int(time.time())

        # Build search URL
        sort_map = {"general": "general", "latest": "time", "hot": "hot"}
        sort_param = sort_map.get(sort, "general")
        encoded_keyword = quote(keyword)
        search_url = f"https://xiaohongshu.com/search_result?keyword={encoded_keyword}&sort={sort_param}"

        # Navigate with retry
        max_retries = 2
        for attempt in range(max_retries + 1):
            try:
                self.browser_action.navigate(search_url)
                break
            except Exception as e:
                if attempt >= max_retries:
                    state["phase"] = "error"
                    state["error"] = {
                        "code": "SEARCH_UNAVAILABLE",
                        "severity": "recoverable",
                        "recoverable": True,
                        "retry_count": attempt + 1,
                        "max_retries": max_retries
                    }
                    return {
                        "status": "error",
                        "error": state["error"],
                        "fallback_output": {"results": [], "status": "degraded"},
                        "state": state
                    }
                time.sleep(2 ** attempt)  # exponential backoff

        # Wait for results
        result_card_selector = self._resolve_selector(
            self.selectors["selectors"]["search"]["result_card"]
        )

        try:
            self.browser_action.wait_for(result_card_selector, timeout=8000)
        except Exception:
            # Screenshot for debugging
            timestamp = int(time.time())
            screenshot_path = f"/tmp/screenshots/search-empty-{timestamp}.png"
            Path("/tmp/screenshots").mkdir(parents=True, exist_ok=True)
            try:
                self.browser_action.screenshot(screenshot_path)
            except Exception:
                pass

            # Check if page shows "no results"
            try:
                page_text = self.browser_action.get_text("body")
                if "无搜索结果" in page_text or "no results" in page_text.lower():
                    state["phase"] = "extracting"
                    return {
                        "results": [],
                        "state": state,
                        "pagination": {"has_more": False, "next_cursor": None},
                        "note": "No results found for keyword"
                    }
            except Exception:
                pass

            return {
                "status": "error",
                "error": {
                    "code": "SELECTOR_OBSOLETE",
                    "severity": "fatal",
                    "recoverable": False,
                    "diagnostic_bundle": screenshot_path
                },
                "state": state
            }

        # Extract data
        try:
            raw_results = self.browser_action.extract_data(
                result_card_selector,
                {
                    "title": {"selector": "div.title", "type": "text"},
                    "link": {"selector": "a", "attribute": "href"},
                    "likes": {"selector": "span.count", "type": "text"},
                    "author": {"selector": "div.author", "type": "text"}
                }
            )
        except Exception as e:
            return {
                "status": "error",
                "error": {
                    "code": "EXTRACTION_FAILED",
                    "severity": "recoverable",
                    "recoverable": True
                },
                "state": state
            }

        # Normalize and limit results
        results = []
        for item in raw_results[:limit]:
            results.append({
                "title": item.get("title", ""),
                "link": item.get("link", ""),
                "likes": self._parse_likes(item.get("likes", "0")),
                "author": item.get("author", ""),
                "extracted_at": int(time.time())
            })

        # Update state
        state["phase"] = "extracting"
        state["context"]["search_keyword"] = keyword
        state["context"]["extracted_results"] = results
        state["meta"]["updated_at"] = int(time.time())

        # Save state
        Path("/tmp").mkdir(parents=True, exist_ok=True)
        with open("/tmp/session-state.json", "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)

        return {
            "results": results,
            "state": state,
            "pagination": {
                "has_more": len(results) == limit,
                "next_cursor": None
            }
        }