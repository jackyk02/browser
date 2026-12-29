"""Experiment-layer observation and execution for Google Flights filters."""

from __future__ import annotations

import json
import time


def compact_price_actions(actions: list[dict], requested_price: int | None, *, radius: int = 2) -> list[dict]:
    """Keep route endpoints plus a small observed neighborhood around the target.

    Google can expose dozens of slider stops.  The retained actions still span
    the live control and include the best selectable value at or below the
    requested maximum, but avoid asking Qwen to encode every redundant step.
    """
    priced = sorted(
        (
            int(action["constraint_price_value"]),
            str(action["id"]),
        )
        for action in actions
        if action.get("constraint_price_value") is not None
    )
    if requested_price is None or len(priced) <= radius * 2 + 3:
        return actions
    target_index = max(
        (index for index, (value, _) in enumerate(priced) if value <= requested_price),
        default=0,
    )
    indexes = {
        0,
        len(priced) - 1,
        *range(max(0, target_index - radius), min(len(priced), target_index + radius + 1)),
    }
    retained = {priced[index][1] for index in indexes}
    return [
        action
        for action in actions
        if action.get("constraint_price_value") is None or str(action["id"]) in retained
    ]


def install_constraint_browser(task: dict):
    """Expose native Stops, Price, and Airlines choices without changing core."""
    from jev_ultrafast import browser as browser_module

    original_observe = browser_module.Browser.observe
    original_act = browser_module.Browser.act
    requested_price = task.get("constraints", {}).get("max_price_usd")
    requested_departure_before = task.get("constraints", {}).get("departure_before_hour")

    seen_price_menu = False

    def constraint_observe(self, screenshot=True):
        nonlocal seen_price_menu
        page = original_observe(self, screenshot=screenshot)
        # The first results render can reset a slider. Observe only, once per search.
        if (
            requested_price is not None
            and not seen_price_menu
            and "/flights/search" in page.get("url", "")
            and any("price," in a.get("label", "").lower() for a in page.get("actions", []))
        ):
            seen_price_menu = True
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if "something went wrong" in page.get("text", "").lower() or any(
                    "select flight" in a.get("label", "").lower() for a in page.get("actions", [])
                ):
                    break
                time.sleep(0.08)
                page = original_observe(self, screenshot=screenshot)
        synthetic = self.evaluate(
            r"""((requestedPrice, requestedDepartureBefore) => {
              const cache=window.__jevFast;
              if (!cache) return [];
              const identity=element=>{
                if (!cache.ids.has(element)) cache.ids.set(element,cache.next++);
                const node=cache.ids.get(element); cache.nodes.set(node,element); return node;
              };
              const dialogs=[...document.querySelectorAll('[role="dialog"]')]
                .filter(dialog=>{
                  const rect=dialog.getBoundingClientRect();
                  return rect.width>0 && rect.height>0 && rect.bottom>0 && rect.top<innerHeight;
                });
              const dialog=dialogs.find(candidate=>/^(Stops|Price|Airlines|Times)\b/.test(
                candidate.innerText.trim()));
              if (!dialog) return [];
              if (/^Stops\b/.test(dialog.innerText.trim())) {
                return [...dialog.querySelectorAll('input[type="radio"]')]
                  .map(input=>({
                    id:'constraint-stop-'+identity(input),
                    node:identity(input),
                    role:'radio',
                    kind:'click',
                    label:[...(input.labels||[])].map(label=>label.innerText.trim()).join(' ')||'stop option',
                    value:input.value||'',
                    checked:String(input.checked),
                    constraint_stop:true
                  }));
              }
              if (/^Airlines\b/.test(dialog.innerText.trim())) {
                // Every airline checkbox is checked while Google's default
                // "Select all airlines" control is active.  Expose one stable
                // logical "<airline> only" operation per native checkbox;
                // execution first clears "all" and then checks the target.
                const selectAll=dialog.querySelector(
                  'button[role="switch"][aria-label="Select all airlines"]');
                const allSelected=selectAll?.getAttribute('aria-checked')==='true';
                return [...dialog.querySelectorAll('input[type="checkbox"]')]
                  .map(input=>{
                    const airline=[...(input.labels||[])]
                      .map(candidate=>candidate.innerText.trim()).find(Boolean)||
                      input.getAttribute('aria-label')||'';
                    return {
                      id:'constraint-airline-'+identity(input),
                      node:identity(input),
                      role:'button',
                      kind:'click',
                      label:airline+' only',
                      value:airline,
                      checked:String(input.checked && !allSelected),
                      constraint_airline:airline
                    };
                  })
                  .filter(action=>action.value);
              }
              if (/^Times\b/.test(dialog.innerText.trim())) {
                const slider=dialog.querySelector(
                  'input[type="range"][aria-label="Latest departure"]');
                if (!slider || requestedDepartureBefore==null) return [];
                const minimum=Number(slider.min), maximum=Number(slider.max);
                const target=Math.max(minimum,Math.min(maximum,Number(requestedDepartureBefore)));
                const values=[...new Set([minimum,maximum,target,target-1,target+1])]
                  .filter(value=>value>=minimum && value<=maximum)
                  .sort((a,b)=>a-b);
                const clock=value=>{
                  const normalized=value%24;
                  const suffix=normalized<12?'AM':'PM';
                  const hour=normalized%12||12;
                  return hour+':00 '+suffix;
                };
                return values.map(value=>({
                  id:'constraint-time-'+identity(slider)+'-'+value,
                  node:identity(slider),
                  role:'slider',
                  kind:'select',
                  label:'Latest departure → '+clock(value)+' [hour '+value+']',
                  value:String(value),
                  current_value:String(slider.value),
                  constraint_time_value:value,
                  constraint_time_kind:'latest_departure'
                }));
              }
              const slider=dialog.querySelector('input[type="range"][aria-label="Maximum price"]');
              if (!slider) return [];
              const minimum=Number(slider.min), maximum=Number(slider.max), step=Number(slider.step)||1;
              const values=[];
              for (let value=minimum; value<=maximum && values.length<80; value+=step) values.push(value);
              if (requestedPrice!=null && requestedPrice>=minimum && requestedPrice<=maximum &&
                  Math.abs((requestedPrice-minimum)/step-Math.round((requestedPrice-minimum)/step))<1e-6 &&
                  !values.includes(requestedPrice)) values.push(requestedPrice);
              values.sort((a,b)=>a-b);
              return values.map(value=>({
                id:'constraint-price-'+identity(slider)+'-'+value,
                node:identity(slider),
                role:'slider',
                kind:'select',
                label:'Maximum price → $'+value.toLocaleString('en-US'),
                value:String(value),
                current_value:String(slider.value),
                constraint_price_value:value
              }));
            })"""
            + "("
            + json.dumps(requested_price)
            + ","
            + json.dumps(requested_departure_before)
            + ")"
        ) or []
        synthetic = compact_price_actions(synthetic, requested_price)
        if synthetic:
            insert_at = next(
                (
                    index
                    for index, action in enumerate(page["actions"])
                    if action.get("kind") in {"scroll", "wait"}
                ),
                len(page["actions"]),
            )
            page["actions"][insert_at:insert_at] = synthetic
            for action in synthetic:
                page.setdefault("guards", {}).setdefault(str(action["node"]), None)
            page["fingerprint"] = browser_module.fingerprint(page)
        return page

    def constraint_act(self, action, page, text=None):
        if not (
            action.get("constraint_stop")
            or action.get("constraint_airline")
            or action.get("constraint_price_value") is not None
            or action.get("constraint_time_value") is not None
        ):
            return original_act(self, action, page, text=text)
        if not self.fresh(page, action):
            raise browser_module.StalePage("Flight filter changed before execution")
        if action.get("constraint_airline"):
            cleared_all = self.evaluate(
                r"""(() => {
                  const dialog=[...document.querySelectorAll('[role="dialog"]')]
                    .find(candidate=>/^Airlines\b/.test(candidate.innerText.trim()));
                  const control=dialog?.querySelector(
                    'button[role="switch"][aria-label="Select all airlines"]');
                  if (!control) return false;
                  if (control.getAttribute('aria-checked')==='true') control.click();
                  return true;
                })()"""
            )
            if not cleared_all:
                raise browser_module.StalePage("Airline select-all control was unavailable")
            for _ in range(20):
                target_checked = self.evaluate(
                    f"Boolean(window.__jevFast?.nodes.get({int(action['node'])})?.checked)"
                )
                if not target_checked:
                    break
                time.sleep(0.05)
            else:
                raise browser_module.StalePage("Select-all did not clear airline checkboxes")
            selected = self.evaluate(
                r"""(action=>{
                  const element=window.__jevFast?.nodes.get(action.node);
                  if (!element?.isConnected || element.type!=='checkbox') return false;
                  if (!element.checked) element.click();
                  return element.checked;
                })"""
                + "("
                + json.dumps(action)
                + ")"
            )
            if not selected:
                raise browser_module.StalePage("Requested airline checkbox was not selected")
            self.after_input = None
            time.sleep(0.2)
            return {"executed": action["id"]}
        executed = self.evaluate(
            r"""(action=>{
              const element=window.__jevFast?.nodes.get(action.node);
              if (!element?.isConnected) return false;
              if (action.constraint_stop) {
                if (element.type!=='radio') return false;
                element.click();
                return true;
              }
              if (element.type!=='range') return false;
              const selected=action.constraint_price_value ?? action.constraint_time_value;
              const value=String(selected);
              if (Number(value)<Number(element.min)||Number(value)>Number(element.max)) return false;
              const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')?.set;
              element.focus({preventScroll:true});
              setter.call(element,value);
              element.dispatchEvent(new Event('input',{bubbles:true}));
              element.dispatchEvent(new Event('change',{bubbles:true}));
              // Google commits range-filter state after the native control
              // loses focus.  Without this, the DOM can briefly report the
              // requested value and then restore the previous value during
              // the following React render.
              element.blur();
              return String(element.value)===value;
            })"""
            + "("
            + json.dumps(action)
            + ")"
        )
        if not executed:
            raise browser_module.StalePage("Flight filter action was not applied")
        self.after_input = None
        # Let Google's filter state survive one render before the next model
        # decision is allowed to close the dialog.  This is browser settling,
        # not a second action or a task-specific retry.
        time.sleep(0.4)
        return {"executed": action["id"]}

    browser_module.Browser.observe = constraint_observe
    browser_module.Browser.act = constraint_act

    def cleanup():
        browser_module.Browser.observe = original_observe
        browser_module.Browser.act = original_act

    return cleanup
