#!/usr/bin/env python3
"""Inspect Google Flights filter controls through the frozen browser harness."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from experiments.browser_eval.runner import _install_isolated_browser_context, load_env


def _summary(page: dict) -> list[dict]:
    return [
        {
            "kind": action.get("kind"),
            "role": action.get("role"),
            "label": action.get("label"),
            "value": action.get("value"),
            "checked": action.get("checked"),
        }
        for action in page.get("actions", [])
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-url", required=True)
    parser.add_argument(
        "--filter",
        choices=("stops", "price", "airlines", "bags", "times"),
        required=True,
    )
    parser.add_argument("--summary-only", action="store_true")
    args = parser.parse_args()

    load_env(Path(".env"))
    from jev_ultrafast.browser import Browser

    cleanup_context = _install_isolated_browser_context()
    browser = Browser(args.start_url)
    try:
        prefix = {
            "stops": "Stops,",
            "price": "Price,",
            "airlines": "Airlines,",
            "bags": "Bags,",
            "times": "Times,",
        }[args.filter]
        deadline = time.monotonic() + 12
        page = browser.observe(screenshot=False)
        opener = None
        while time.monotonic() < deadline:
            opener = next(
                (
                    action
                    for action in page["actions"]
                    if action.get("kind") == "click"
                    and str(action.get("label", "")).startswith(prefix)
                ),
                None,
            )
            if opener is not None:
                break
            time.sleep(0.25)
            page = browser.observe(screenshot=False)
        if opener is None:
            raise RuntimeError(
                f"{prefix!r} filter was not observable: "
                + json.dumps({"url": page.get("url"), "actions": _summary(page)})
            )
        browser.act(opener, page)
        time.sleep(0.25)
        opened = browser.observe(screenshot=False)
        raw_ranges = browser.evaluate(
            r"""(() => [...document.querySelectorAll(
              '[role="slider"],input[type="range"],input[type="number"]')]
              .filter(element => {
                const rect=element.getBoundingClientRect();
                return rect.width>0 && rect.height>0 &&
                  element.checkVisibility({checkOpacity:true,checkVisibilityCSS:true});
              })
              .map(element => ({
                tag: element.tagName,
                role: element.getAttribute('role'),
                type: element.getAttribute('type'),
                label: element.getAttribute('aria-label'),
                value: element.getAttribute('aria-valuenow') ?? element.value,
                min: element.getAttribute('aria-valuemin') ?? element.min,
                max: element.getAttribute('aria-valuemax') ?? element.max,
                text: element.textContent?.trim()
              })))()"""
        )
        raw_controls = browser.evaluate(
            r"""(() => [...document.querySelectorAll(
              'button,[role="button"],[role="radio"],[role="checkbox"],input')]
              .filter(element => {
                const rect=element.getBoundingClientRect();
                return rect.width>0 && rect.height>0 && rect.bottom>0 &&
                  rect.top<innerHeight && element.checkVisibility({
                    checkOpacity:true,checkVisibilityCSS:true
                  });
              })
              .map(element => ({
                tag: element.tagName,
                role: element.getAttribute('role'),
                type: element.getAttribute('type'),
                label: element.getAttribute('aria-label'),
                labelledby: element.getAttribute('aria-labelledby'),
                value: element.getAttribute('aria-valuenow') ?? element.value,
                checked: element.getAttribute('aria-checked') ?? element.checked,
                text: element.innerText?.trim() || element.textContent?.trim()
              })))()"""
        )
        popover_dump = browser.evaluate(
            r"""(() => {
              const close=[...document.querySelectorAll('button')]
                .find(element=>element.getAttribute('aria-label')==='Close dialog');
              const root=close?.closest('[role="dialog"]') || close?.parentElement?.parentElement;
              if (!root) return null;
              return {
                text: root.innerText,
                descendants: [...root.querySelectorAll('*')].slice(0,150).map(element=>({
                  tag: element.tagName,
                  role: element.getAttribute('role'),
                  type: element.getAttribute('type'),
                  label: element.getAttribute('aria-label'),
                value: element.getAttribute('aria-valuenow') ?? element.value ??
                  element.getAttribute('data-value'),
                min: element.getAttribute('aria-valuemin') ?? element.min,
                max: element.getAttribute('aria-valuemax') ?? element.max,
                step: element.step,
                  checked: element.getAttribute('aria-checked'),
                  tabindex: element.getAttribute('tabindex'),
                  text: element.children.length ? null : element.textContent?.trim()
                }))
              };
            })()"""
        )
        payload = (
            json.dumps(
                {
                    "filter": args.filter,
                    "opener": opener,
                    "observed_actions": _summary(opened),
                    "visible_range_controls": raw_ranges,
                    "visible_raw_controls": raw_controls,
                    "popover": popover_dump,
                },
                indent=2,
            )
        )
        if args.summary_only:
            concise = {
                "filter": args.filter,
                "popover_text": (popover_dump or {}).get("text"),
                "range_controls": [
                    item
                    for item in (popover_dump or {}).get("descendants", [])
                    if item.get("type") == "range" or item.get("role") == "slider"
                ],
            }
            payload = json.dumps(concise, indent=2)
        print(payload)
    finally:
        browser.close()
        cleanup_context()


if __name__ == "__main__":
    main()
