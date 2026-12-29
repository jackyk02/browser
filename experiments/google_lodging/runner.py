"""Evaluate CLM policies on Google Hotels and Vacation Rentals."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import statistics
import sys
import threading
import time
from datetime import date
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from experiments.browser_eval.joint_action import joint_request
from experiments.browser_eval.protocol import (
    ModelConfig,
    _post_json,
    _validate_choice,
    build_request,
    candidate_actions,
    make_chooser,
)
from experiments.browser_eval.runner import (
    TRAVEL_MODEL,
    TRAVEL_URL,
    _core_hashes,
    _install_isolated_browser_context,
    load_env,
    mean_decision_latency_ms,
    model_config,
)

from .calendar import make_lodging_calendar_chooser
from .form_stage import (
    FILTER_CATEGORY_MARKERS,
    _filter_key,
    _filter_value_matches,
    location_primary_matches,
    lodging_filter_checks,
    lodging_stage_request,
    with_indexed_state,
)
from .prompts import LODGING_PROMPTS
from .state import (
    lodging_autocomplete_request,
    lodging_location_candidate_kind,
    normalize_lodging_body,
)

ROOT = Path(__file__).resolve().parents[2]
TASKS_PATH = Path(__file__).with_name("tasks.json")
PROBE_TASKS_PATH = Path(__file__).with_name("probe_tasks.json")
START_URL = "https://www.google.com/travel/hotels?hl=en&gl=us&curr=USD"


def _location_refresh_marker(browser) -> dict:
    """Snapshot the resource timeline immediately before location selection."""
    return browser.evaluate(
        r"""(() => ({
          timeOrigin: performance.timeOrigin,
          now: performance.now()
        }))()"""
    )


def _wait_for_location_refresh(browser, marker: dict, timeout: float = 1.5) -> bool:
    """Wait once for the location RPC/document commit, not for listings."""
    deadline = time.monotonic() + timeout
    stable_since = None
    previous_signature = None
    while time.monotonic() < deadline:
        snapshot = browser.evaluate(
            r"""(marker => {
              const travelRpc = performance.getEntriesByType('resource')
                .filter(entry => entry.startTime >= marker.now - 5)
                .filter(entry => /\/_\/TravelFrontendUi\/data\/batchexecute|\/travel\/.*batchexecute/i
                  .test(entry.name))
                .map(entry => [entry.name, Math.round(entry.responseEnd)])
                .sort();
              return {
                timeOrigin: performance.timeOrigin,
                ready: document.readyState,
                travelRpc
              };
            })"""
            + "("
            + json.dumps(marker)
            + ")"
        )
        committed = (
            snapshot.get("timeOrigin") != marker.get("timeOrigin")
            or bool(snapshot.get("travelRpc"))
        )
        signature = json.dumps(snapshot, sort_keys=True)
        if committed and snapshot.get("ready") in {"interactive", "complete"}:
            if signature != previous_signature:
                stable_since = time.monotonic()
                previous_signature = signature
            elif stable_since is not None and time.monotonic() - stable_since >= 0.08:
                return True
        time.sleep(0.02)
    return False


def _install_lodging_snapshot(
    task: dict | None = None,
    *,
    fast_calendar_settle: bool = True,
):
    """Expose Google's visibly rendered lodging calendar in this experiment.

    Google places the Hotels/Vacation Rentals calendar inside an ancestor
    marked ``aria-hidden=true`` even while the panel is visibly open. The core
    harness correctly excludes aria-hidden content in general, so install a
    narrowly scoped exception for controls inside the small visible panel that
    contains the live date grid. The core snapshot file remains unchanged.
    """
    from jev_ultrafast import browser as browser_module

    original_state = browser_module.READ_STATE
    original_marker = browser_module.MARKER
    original_fresh = browser_module.Browser.fresh
    original_act = browser_module.Browser.act
    filter_mode = bool(task and task.get("filters"))
    old = """const visible = e => !e.closest('[aria-hidden="true"],[inert]') &&
    e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true});"""
    new = "const lodgingFilterMode=" + str(filter_mode).lower() + ";\n" + """const lodgingCalendarScope = e => {
    if (lodgingFilterMode) {
      const er=e.getBoundingClientRect();
      const x=er.x+er.width/2, y=er.y+er.height/2;
      if (!(er.width>0 && er.height>0 && x>=0 && y>=0 &&
            x<innerWidth && y<innerHeight && e.contains(document.elementFromPoint(x,y))))
        return false;
    }
    for (let a=e; a && a!==document.body; a=a.parentElement) {
      const r=a.getBoundingClientRect();
      if (r.width>0 && r.height>0 && r.width<900 && r.height<700 &&
          a.querySelector('[role="grid"] [role="gridcell"]')) return true;
    }
    return false;
  };
  const lodgingFilterScope = e => {
    const dialog=e.closest('dialog,[role="dialog"]');
    const text=dialog?.innerText||'';
    return !!dialog && /close dialog/i.test(text) &&
      /(clear all|amenities|guest rating|property type)/i.test(text) &&
      dialog.getBoundingClientRect().width>0 && dialog.getBoundingClientRect().height>0;
  };
  const visible = e => lodgingFilterScope(e) ||
    ((!e.closest('[aria-hidden="true"],[inert]') || lodgingCalendarScope(e)) &&
      e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));"""
    if old not in original_state:
        raise RuntimeError("Core snapshot visibility expression changed")
    patched = original_state.replace(old, new, 1)
    requested_dates = [] if task is None else [task["check_in"], task["check_out"]]
    requested_date_names = {
        iso: f"{date.fromisoformat(iso):%A, %B} {date.fromisoformat(iso).day}, {date.fromisoformat(iso).year}"
        for iso in requested_dates
    }
    fast_branch_point = "  const actions=[];"
    fast_branch = f"""  // After the learned check-in click, Google exposes check-out only briefly.
  // Snapshot just the two task-date candidates and the observed Done control
  // before walking the large, price-volatile page. The model still chooses.
  if (window.__lodgingFastCalendar ||
      document.querySelector('[role="grid"] [role="gridcell"]')) {{
    const onTop=e=>{{
      const r=e.getBoundingClientRect(), x=r.x+r.width/2, y=r.y+r.height/2;
      return r.width>0 && r.height>0 && x>=0 && y>=0 && x<innerWidth && y<innerHeight &&
        e.contains(document.elementFromPoint(x,y));
    }};
    // Google sometimes keeps the closed calendar mounted in the DOM.  Treat
    // it as open only while at least one grid cell is actually on top; an
    // aria-hidden but visibly rendered open calendar still satisfies this.
    const visibleCalendarRoot=candidate=>[...candidate.querySelectorAll(
      '[role="grid"] [role="gridcell"]')].some(onTop);
    const dialogs=[...document.querySelectorAll('[role="dialog"]')]
      .filter(visibleCalendarRoot);
    const visibleDone=[...document.querySelectorAll('button,[role="button"]')]
      .find(e=>/^done(?:\\.|\\s|$)/i.test(name(e).trim()) && onTop(e));
    const dialog=dialogs.find(candidate=>visibleDone && candidate.contains(visibleDone)) ||
      dialogs[0] || (visibleCalendarRoot(document) ? document : null);
    if (dialog) {{
      const actions=[];
      const visibleRequestedIsos=[];
      for (const iso of {json.dumps(requested_dates)}) {{
        const wanted={json.dumps(requested_date_names)}[iso].toLowerCase();
        const cell=dialog.querySelector('[role="gridcell"][data-iso="'+iso+'"]') ||
          [...dialog.querySelectorAll('[role="gridcell"]')].find(candidate=>
            name(candidate).toLowerCase().includes(wanted));
        const e=cell?.querySelector('[role="button"]') || cell;
        // A requested cell can exist in Google's horizontally virtualized
        // calendar while it is still off screen. Never expose that hidden
        // node as actionable: fall back to the full snapshot so the learned
        // navigation mode can choose Next/Previous first.
        if (!e || !onTop(e)) continue;
        const r=e.getBoundingClientRect();
        actions.push({{node:identity(e),role:role(e)||'button',
          label:e.querySelector('[aria-label]')?.getAttribute('aria-label')||name(e),
          rect:{{x:r.x,y:r.y,w:r.width,h:r.height}},kind:'click',value:''}});
        visibleRequestedIsos.push(iso);
      }}
      // Google occasionally reparents the calendar footer outside the dialog
      // subtree while retaining the same visible picker. Keep the observed
      // button in the candidate set; CLM still decides whether to click it.
      const done=visibleDone;
      const selectedDateCount=Array.isArray(window.__lodgingSelectedDates) ?
        new Set(window.__lodgingSelectedDates).size : 0;
      const requestedIsos={json.dumps(requested_dates)};
      const nextRequestedIso=requestedIsos[Math.min(selectedDateCount,
        Math.max(0,requestedIsos.length-1))];
      const nextRequestedVisible=visibleRequestedIsos.includes(nextRequestedIso);
      if (done) {{
        const r=done.getBoundingClientRect();
        actions.push({{node:identity(done),role:role(done)||'button',label:name(done),
          rect:{{x:r.x,y:r.y,w:r.width,h:r.height}},kind:'click',value:''}});
      }}
      // When the requested date is not in the current window, expose a compact
      // price-free navigation state instead of walking the entire Google page.
      // The learned calendar policy still sees the visible date range and
      // chooses Next/Previous; only unrelated listings and volatile prices are
      // omitted.
      if (!nextRequestedVisible) {{
        const inViewport=e=>{{
          const r=e.getBoundingClientRect();
          return r.width>0 && r.height>0 && r.right>0 && r.bottom>0 &&
            r.left<innerWidth && r.top<innerHeight &&
            e.checkVisibility({{checkOpacity:true,checkVisibilityCSS:true}});
        }};
        const datePattern=new RegExp(
          '\\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\\s*'+
          '(?:January|February|March|April|May|June|July|August|September|October|'+
          'November|December)\\s+\\d{{1,2}},\\s+\\d{{4}}\\b','i');
        const visibleDates=[...dialog.querySelectorAll('[role="gridcell"]')]
          .map(cell=>({{cell,e:cell.querySelector('[role="button"]')||cell}}))
          .filter(row=>inViewport(row.e))
          .map(row=>{{
            const iso=row.cell.getAttribute('data-iso');
            const date=iso ? new Intl.DateTimeFormat('en-US',{{weekday:'long',month:'long',
              day:'numeric',year:'numeric',timeZone:'UTC'}}).format(
                new Date(iso+'T12:00:00Z')) :
              (name(row.cell).match(datePattern)||name(row.e).match(datePattern)||[])[0];
            return {{e:row.e,date}};
          }})
          .filter(row=>row.date);
        const nav=[...document.querySelectorAll('button,[role="button"]')]
          .filter(onTop)
          .filter(e=>/^(next|previous)$/i.test(name(e).trim()));
        if (visibleDates.length>=14 && nav.length) {{
          for (const row of visibleDates) {{
            const r=row.e.getBoundingClientRect();
            actions.push({{node:identity(row.e),role:role(row.e)||'button',label:row.date,
              rect:{{x:r.x,y:r.y,w:r.width,h:r.height}},kind:'click',value:''}});
          }}
          for (const e of nav) {{
            const r=e.getBoundingClientRect();
            actions.push({{node:identity(e),role:role(e)||'button',label:name(e).trim(),
              rect:{{x:r.x,y:r.y,w:r.width,h:r.height}},kind:'click',value:''}});
          }}
        }}
      }}
      // During Google's calendar transition the dialog can remain on top for
      // a frame while none of the task dates or footer controls are usable.
      // Do not collapse that transient frame to a WAIT-only state; fall back
      // to the complete snapshot instead so the next real control is exposed.
      if (nextRequestedVisible || (done && selectedDateCount>=2) || actions.length>=16) {{
        const text='lodging fast calendar';
        const height=document.documentElement.scrollHeight;
        const page_key=cache.pageKey(), guards={{}};
        for (const a of actions) guards[a.node]=cache.guard(cache.nodes.get(a.node));
        const semantics=actions.map(({{rect,...action}})=>action);
        const marker=[performance.timeOrigin,location.href,scrollX,scrollY,innerWidth,innerHeight,
          document.title,text,semantics,page_key[6]];
        actions.forEach((a,i)=>a.id='e'+(i+1));
        actions.push({{id:'wait',kind:'wait',label:'Wait for the page to update'}});
        return {{url:location.href,title:document.title,w:innerWidth,h:innerHeight,text,
          scroll:{{y:scrollY,height}},actions,marker,page_key,guards,omitted_actions:0}};
      }}
    }}
    window.__lodgingFastCalendar=false;
  }}
{fast_branch_point}"""
    if fast_branch_point not in patched:
        raise RuntimeError("Core snapshot action array changed")
    patched = patched.replace(fast_branch_point, fast_branch, 1)
    action_loop = """  const actions=[];
  for (const e of document.querySelectorAll(selector)) {"""
    filter_action_loop = """  const actions=[];
  const lodgingFilterScroller=[...document.querySelectorAll('*')].find(element=>
    element.scrollHeight>element.clientHeight+8 &&
    element.clientWidth>=300 && element.clientWidth<=500 &&
    element.clientHeight>=300 && element.clientHeight<=700 &&
    getComputedStyle(element).overflowY==='auto' &&
    /property type/i.test(element.innerText||'') && /amenities/i.test(element.innerText||''));
  if (lodgingFilterScroller &&
      lodgingFilterScroller.scrollTop+lodgingFilterScroller.clientHeight<
        lodgingFilterScroller.scrollHeight-4) {
    const r=lodgingFilterScroller.getBoundingClientRect();
    actions.push({node:identity(lodgingFilterScroller),role:'region',
      label:'Scroll filter options down',rect:{x:r.x,y:r.y,w:r.width,h:r.height},
      // Advance by slightly less than half the observed panel. The overlap
      // keeps every option observable while avoiding many tiny scroll calls.
      kind:'lodging_filter_scroll',delta:Math.max(160,
        Math.floor(lodgingFilterScroller.clientHeight*0.45))});
  }
  for (const e of document.querySelectorAll(selector)) {"""
    if action_loop not in patched:
        raise RuntimeError("Core snapshot action loop changed")
    patched = patched.replace(action_loop, filter_action_loop, 1)

    # Do not inject Google's off-screen finite date cells. They are present in
    # the DOM but cannot be clicked through the horizontal carousel. The
    # learned navigation policy must first move the requested month on screen.
    browser_module.READ_STATE = patched
    browser_module.MARKER = f"(() => {{ const state={browser_module.READ_STATE}; return state?.marker ?? null; }})()"

    requested_date_labels = {}
    if task is not None:
        for iso in requested_dates:
            wanted = date.fromisoformat(iso)
            requested_date_labels[_fold(f"{wanted:%A, %B} {wanted.day}, {wanted.year}")] = iso

    def lodging_fresh(self, page, action=None):
        """Rebind a requested date after Google's volatile price re-render.

        The model has already selected an observed date candidate.  This only
        resolves that same semantic date to the unique live ``data-iso`` cell
        after Google replaces its DOM node while prices load.
        """
        if action is None or action.get("kind") != "click":
            return original_fresh(self, page, action)
        label = _fold(action.get("label")).rstrip(". ")
        iso = next(
            (value for date_label, value in requested_date_labels.items() if date_label in label),
            None,
        )
        calendar_done = label == "done"
        autocomplete_option = label if action.get("role") == "option" else None
        if autocomplete_option is not None:
            return original_fresh(self, page, action)
        if iso is None and not calendar_done and autocomplete_option is None:
            return original_fresh(self, page, action)
        live = self.evaluate(
            """(args => {
          const c=window.__jevFast;
          // The semantic rebind exists specifically because React changes the
          // page key and may rewrite the URL while autocomplete/calendar
          // controls remain logically the same. Require one live semantic
          // match below rather than rejecting that expected transition.
          if (!c) return null;
          const hitTested=candidate=>{
            const r=candidate.getBoundingClientRect();
            const x=r.x+r.width/2, y=r.y+r.height/2;
            return r.width>0 && r.height>0 && x>=0 && y>=0 &&
              x<innerWidth && y<innerHeight &&
              candidate.contains(document.elementFromPoint(x,y));
          };
          if (args.option) {
            const fold=value=>String(value||'').replace(/\\s+/g,' ').trim().toLowerCase();
            const matches=[...document.querySelectorAll('[role="option"]')].filter(candidate=>
              // Use the harness's canonical accessible name—the same text
              // that produced the model candidate—not raw DOM text, which
              // includes Google's hidden suggestion annotations.
              fold(c.guard(candidate)?.[2]||
                candidate.getAttribute('aria-label')||candidate.textContent)===args.option &&
              hitTested(candidate));
            if (matches.length!==1) return null;
            const e=matches[0];
            if (!c.ids.has(e)) c.ids.set(e,c.next++);
            const node=c.ids.get(e); c.nodes.set(node,e);
            return node;
          }
          const dialogs=[...document.querySelectorAll('[role="dialog"]')]
            .filter(dialog=>dialog.querySelector('[role="grid"] [role="gridcell"]'));
          const calendarRoots=dialogs.length ? dialogs :
            (document.querySelector('[role="grid"] [role="gridcell"]') ? [document] : []);
          let e=null;
          if (args.done) {
            const observed=c.nodes.get(args.node);
            const observedLabel=String(
              observed?.getAttribute?.('aria-label')||observed?.textContent||''
            ).trim();
            if (/^done(?:\\.|\\s|$)/i.test(observedLabel) && hitTested(observed)) {
              e=observed;
            }
            const matches=[...document.querySelectorAll('button,[role="button"]')]
              .filter(candidate=>/^done(?:\\.|\\s|$)/i.test(String(
                candidate.getAttribute('aria-label')||candidate.textContent||''
              ).trim()) && hitTested(candidate));
            if (!e && matches.length) e=matches[0];
            if (!e) return null;
          } else {
            const fold=value=>String(value||'').replace(/\\s+/g,' ').trim().toLowerCase();
            const observed=c.nodes.get(args.node);
            const observedLabel=fold(c.guard(observed)?.[2]||
              observed?.getAttribute?.('aria-label')||observed?.textContent);
            if (observedLabel.includes(args.dateLabel) &&
                observed?.closest?.('[role="gridcell"]') && hitTested(observed)) {
              e=observed;
            } else {
              const matches=calendarRoots.map(dialog=>{
                const cell=dialog.querySelector('[role="gridcell"][data-iso="'+args.iso+'"]') ||
                  [...dialog.querySelectorAll('[role="gridcell"]')].find(candidate=>
                    fold(c.guard(candidate)?.[2]||candidate.getAttribute('aria-label')||
                      candidate.textContent).includes(args.dateLabel));
                return cell?.querySelector('[role="button"]') || cell;
              }).filter(candidate=>candidate && hitTested(candidate));
              if (matches.length!==1) return null;
              e=matches[0];
            }
          }
          if (!e?.isConnected || (!args.done && !e.closest('[role="gridcell"]'))) return null;
          if (!c.ids.has(e)) c.ids.set(e,c.next++);
          const node=c.ids.get(e); c.nodes.set(node,e);
          return node;
        })"""
            + "("
            + json.dumps(
                {
                    "iso": iso,
                    "dateLabel": _fold(requested_date_names.get(iso, "")),
                    "done": calendar_done,
                    "option": autocomplete_option,
                    "node": action.get("node"),
                    "url": page["url"],
                }
            )
            + ")"
        )
        if type(live) is not int:
            return False
        action["node"] = live
        return True

    def lodging_act(self, action, page, text=None):
        label = _fold(action.get("label")).rstrip(". ")
        retry_option_signature = None
        if (
            action.get("kind") == "fill"
            and "search for places" in label
            and task.get("_retry_location_primary")
        ):
            retry_option_signature = self.evaluate(
                "[...document.querySelectorAll('[role=\"option\"]')]"
                ".map(element=>String(element.innerText||element.textContent||''))"
                ".join('\\n')"
            )
        location_option_click = (
            action.get("role") == "option"
            and _fold(task["location"].split(",", 1)[0]) in label
        )
        location_refresh_marker = _location_refresh_marker(self) if location_option_click else None
        filter_option_click = (
            action.get("kind") == "click"
            and action.get("role") in {"checkbox", "radio"}
            and any(_filter_value_matches(action.get("label"), spec) for spec in task.get("filters", []))
        )
        selected_date_iso = next(
            (value for date_label, value in requested_date_labels.items() if date_label in label),
            None,
        )
        calendar_navigation = (
            action.get("kind") == "click"
            and label in {"next", "previous"}
            and self.evaluate('!!document.querySelector(\'[role="grid"] [role="gridcell"]\')')
        )

        def visible_calendar_open():
            return self.evaluate(
                r"""[...document.querySelectorAll('[role="grid"] [role="gridcell"]')]
                  .some(element=>{
                    const r=element.getBoundingClientRect();
                    const x=r.x+r.width/2, y=r.y+r.height/2;
                    return r.width>0 && r.height>0 && x>=0 && y>=0 &&
                      x<innerWidth && y<innerHeight &&
                      element.contains(document.elementFromPoint(x,y));
                  })"""
            )

        def reopen_selected_calendar_once():
            """Restore the calendar after a late Google form replacement.

            Location selection can replace the lodging form after the model's
            calendar click has already executed.  Re-click only the unique,
            visible check-in control that represents that same selected
            workflow transition; date choice remains learned.
            """
            return self.evaluate(
                r"""(() => {
                  const c=window.__jevFast;
                  const fold=value=>String(value||'').replace(/\s+/g,' ')
                    .trim().toLowerCase();
                  const hitTested=element=>{
                    const r=element.getBoundingClientRect();
                    const x=r.x+r.width/2, y=r.y+r.height/2;
                    return r.width>0 && r.height>0 && x>=0 && y>=0 &&
                      x<innerWidth && y<innerHeight &&
                      element.contains(document.elementFromPoint(x,y));
                  };
                  const matches=[...document.querySelectorAll(
                    'input,button,[role="button"],[role="textbox"]'
                  )].filter(element=>{
                    const value=fold(c?.guard(element)?.[2]||
                      element.getAttribute('aria-label')||element.textContent);
                    return (value==='check-in' || value==='open check-in') &&
                      hitTested(element);
                  });
                  if (matches.length!==1) return false;
                  matches[0].click();
                  return true;
                })()"""
            )

        close_filter_dialog = (
            action.get("kind") == "click"
            and label == "close dialog"
            and bool(task.get("filters"))
        )
        if close_filter_dialog:
            from jev_ultrafast.browser import StalePage

            # React frequently reparents the filter sheet after a checkbox or
            # radio change. Resolve the exact close control already selected
            # by CLM against the currently visible filter dialog.
            target = self.evaluate(
                r"""(() => {
                  const c=window.__jevFast;
                  const hitTested=element=>{
                    const r=element.getBoundingClientRect();
                    const x=r.x+r.width/2, y=r.y+r.height/2;
                    return r.width>0 && r.height>0 && x>=0 && y>=0 &&
                      x<innerWidth && y<innerHeight &&
                      element.contains(document.elementFromPoint(x,y));
                  };
                  const matches=[...document.querySelectorAll(
                    'dialog button,[role="dialog"] button,dialog [role="button"],'+
                    '[role="dialog"] [role="button"]'
                  )].filter(element=>{
                    const value=String(c?.guard(element)?.[2]||
                      element.getAttribute('aria-label')||element.textContent||'')
                      .replace(/\s+/g,' ').trim().toLowerCase();
                    return value==='close dialog' && hitTested(element);
                  });
                  if (matches.length!==1) return null;
                  const element=matches[0];
                  const r=element.getBoundingClientRect();
                  if (!c.ids.has(element)) c.ids.set(element,c.next++);
                  const node=c.ids.get(element); c.nodes.set(node,element);
                  return {x:r.x+r.width/2,y:r.y+r.height/2,node};
                })()"""
            )
            if not target:
                raise StalePage("Selected lodging filter dialog changed before execution")
            action["node"] = target["node"]
            for event in ("mousePressed", "mouseReleased"):
                self.call(
                    "Input.dispatchMouseEvent",
                    type=event,
                    x=target["x"],
                    y=target["y"],
                    button="left",
                    clickCount=1,
                )
            self.after_input = None
            deadline = time.monotonic() + 0.25
            while time.monotonic() < deadline:
                still_open = self.evaluate(
                    "!![...document.querySelectorAll('dialog,[role=\"dialog\"]')]"
                    ".find(dialog=>/close dialog/i.test(dialog.innerText||''))"
                )
                if not still_open:
                    break
                time.sleep(0.02)
            result = {"executed": action["id"]}
        elif filter_option_click:
            from jev_ultrafast.browser import StalePage

            clicked = self.evaluate(
                r"""(wanted => {
                  const c=window.__jevFast;
                  const fold=value=>String(value||'').replace(/\s+/g,' ').trim().toLowerCase();
                  const matches=[...document.querySelectorAll(
                    'input[type="checkbox"],input[type="radio"],[role="checkbox"],[role="radio"]'
                  )].filter(element=>fold(c?.guard(element)?.[2]||
                    element.getAttribute('aria-label')||element.textContent)===wanted);
                  if (matches.length!==1) return false;
                  const element=matches[0];
                  element.scrollIntoView({block:'center',inline:'center'});
                  element.click();
                  return true;
                })"""
                + "("
                + json.dumps(label)
                + ")"
            )
            if not clicked:
                raise StalePage("Selected lodging filter changed before execution")
            self.after_input = None
            result = {"executed": action["id"]}
        elif selected_date_iso is not None and action.get("kind") == "click":
            # Google's lodging calendar can replace the chosen check-out node
            # after CLM scores it but before the core page-fingerprint check.
            # Rebind only the exact, already model-selected ISO date and click
            # it when there is one visible live match.  This is execution-time
            # stale-node recovery, not a deterministic calendar choice.
            from jev_ultrafast.browser import StalePage

            target = self.evaluate(
                r"""(args=>{
                  const c=window.__jevFast;
                  const fold=value=>String(value||'').replace(/\s+/g,' ').trim().toLowerCase();
                  const hitTested=element=>{
                    const r=element.getBoundingClientRect();
                    const x=r.x+r.width/2, y=r.y+r.height/2;
                    return r.width>0 && r.height>0 && x>=0 && y>=0 &&
                      x<innerWidth && y<innerHeight &&
                      element.contains(document.elementFromPoint(x,y));
                  };
                  const matches=[...document.querySelectorAll('[role="gridcell"]')]
                    .map(cell=>cell.querySelector('[role="button"]')||cell)
                    .filter(element=>{
                      const cell=element.closest('[role="gridcell"]')||element;
                      const value=fold(c?.guard(element)?.[2]||c?.guard(cell)?.[2]||
                        element.getAttribute('aria-label')||cell.getAttribute('aria-label')||
                        element.textContent||cell.textContent);
                      return (cell.getAttribute('data-iso')===args.iso ||
                        value.includes(args.dateLabel)) && hitTested(element);
                    });
                  if (matches.length!==1) return null;
                  const element=matches[0];
                  const r=element.getBoundingClientRect();
                  if (!c.ids.has(element)) c.ids.set(element,c.next++);
                  const node=c.ids.get(element); c.nodes.set(node,element);
                  return {x:r.x+r.width/2,y:r.y+r.height/2,node};
                })"""
                + "("
                + json.dumps(
                    {
                        "iso": selected_date_iso,
                        "dateLabel": _fold(requested_date_names[selected_date_iso]),
                    }
                )
                + ")"
            )
            if not target:
                raise StalePage("Selected lodging date changed before execution")
            action["node"] = target["node"]
            for event in ("mousePressed", "mouseReleased"):
                self.call(
                    "Input.dispatchMouseEvent",
                    type=event,
                    x=target["x"],
                    y=target["y"],
                    button="left",
                    clickCount=1,
                )
            self.evaluate(
                "window.__lodgingSelectedDates=window.__lodgingSelectedDates||[];"
                + f"window.__lodgingSelectedDates.push({json.dumps(selected_date_iso)});"
                + "window.__lodgingFastCalendar=true"
            )
            self.after_input = None
            time.sleep(0.08)
            result = {"executed": action["id"]}
        elif calendar_navigation and not fast_calendar_settle and not filter_mode:
            result = original_act(self, action, page, text=text)
        elif calendar_navigation:
            from jev_ultrafast.browser import StalePage

            if not self.fresh(page, action):
                raise StalePage("Calendar navigation changed before execution")
            calendar_state_script = r"""(labels=>{
              const fold=value=>String(value||'').replace(/\s+/g,' ').trim().toLowerCase();
              const visible=element=>{
                const r=element.getBoundingClientRect();
                return r.width>0 && r.height>0 && r.right>0 && r.bottom>0 &&
                  r.left<innerWidth && r.top<innerHeight &&
                  element.checkVisibility({checkOpacity:true,checkVisibilityCSS:true});
              };
              const cells=[...document.querySelectorAll('[role="gridcell"]')]
                .map(cell=>({cell,element:cell.querySelector('[role="button"]')||cell}))
                .filter(row=>visible(row.element));
              const signature=cells.map(row=>row.cell.getAttribute('data-iso')||
                fold(row.cell.getAttribute('aria-label')||
                  row.element.getAttribute('aria-label')||row.element.textContent))
                .sort().join('|');
              const requested=cells.some(row=>{
                const value=fold(row.cell.getAttribute('aria-label')||
                  row.element.getAttribute('aria-label')||row.element.textContent);
                return labels.some(wanted=>value.includes(wanted));
              });
              return {signature,requested};
            })"""
            requested_labels = list(requested_date_labels)
            before_calendar = self.evaluate(
                calendar_state_script + "(" + json.dumps(requested_labels) + ")"
            )
            clicked = self.evaluate(
                r"""(args=>{
                  const element=window.__jevFast?.nodes.get(args.node);
                  if (!element?.isConnected) return false;
                  const actual=String(window.__jevFast?.guard(element)?.[2]||
                    element.getAttribute('aria-label')||element.textContent||'')
                    .trim().replace(/[.\s]+$/,'').toLowerCase();
                  const r=element.getBoundingClientRect();
                  const x=r.x+r.width/2, y=r.y+r.height/2;
                  if (actual!==args.label || !r.width || !r.height || x<0 || y<0 ||
                      x>=innerWidth || y>=innerHeight ||
                      !element.contains(document.elementFromPoint(x,y))) return false;
                  element.click();
                  return true;
                })"""
                + "("
                + json.dumps({"node": action.get("node"), "label": label})
                + ")"
            )
            if not clicked:
                raise StalePage("Visible calendar navigation target changed before execution")
            requested_visible = False
            deadline = time.monotonic() + 1.0
            # Settle on the finite visible date set used by the next decision
            # rather than every unrelated page mutation. This applies equally
            # to filtered and unfiltered tasks: filters do not change the
            # calendar animation. Prices are excluded from the signature, so
            # late price paints neither delay the policy nor prevent cache
            # reuse across destinations.
            last_signature = None
            stable_since = None
            while time.monotonic() < deadline:
                calendar_state = self.evaluate(
                    calendar_state_script + "(" + json.dumps(requested_labels) + ")"
                )
                requested_visible = bool(calendar_state.get("requested"))
                signature = calendar_state.get("signature")
                changed = bool(signature) and signature != before_calendar.get("signature")
                if changed and signature == last_signature:
                    stable_since = stable_since or time.monotonic()
                    # A requested cell can become hit-testable while the
                    # carousel is still moving. Require a short stable window
                    # before exposing it to the next click.
                    stable_window = 0.12 if requested_visible else 0.06
                    if time.monotonic() - stable_since >= stable_window:
                        break
                else:
                    last_signature = signature
                    stable_since = None
                time.sleep(0.02)
            if not requested_visible and not visible_calendar_open():
                # A late results refresh can replace the whole form while a
                # model-selected Next click is settling. Wait for the new form
                # and restore the same calendar transition once rather than
                # feeding the policy an endless WAIT-only state.
                retry_deadline = time.monotonic() + 3.0
                while time.monotonic() < retry_deadline:
                    if reopen_selected_calendar_once():
                        open_deadline = time.monotonic() + 1.2
                        while time.monotonic() < open_deadline and not visible_calendar_open():
                            time.sleep(0.02)
                        break
                    time.sleep(0.05)
            self.evaluate(
                f"window.__lodgingFastCalendar={str(bool(requested_visible or visible_calendar_open())).lower()}"
            )
            self.after_input = None
            result = {"executed": action["id"]}
        elif action.get("kind") == "lodging_filter_scroll":
            from jev_ultrafast.browser import StalePage

            if not self.fresh(page, action):
                raise StalePage("Filter options changed before scrolling")
            moved = self.evaluate(
                r"""(args => {
                  const element=window.__jevFast?.nodes.get(args.node);
                  if (!element?.isConnected ||
                      element.scrollHeight<=element.clientHeight+8) return false;
                  const before=element.scrollTop;
                  element.scrollTop=Math.min(
                    element.scrollTop+args.delta,
                    element.scrollHeight-element.clientHeight
                  );
                  return element.scrollTop>before;
                })"""
                + "("
                + json.dumps({"node": action.get("node"), "delta": action.get("delta", 320)})
                + ")"
            )
            if not moved:
                raise StalePage("Filter options could not scroll")
            self.after_input = None
            result = {"executed": action["id"]}
        else:
            result = original_act(self, action, page, text=text)
            # Selecting a lodging location starts a second, asynchronous
            # Google results refresh after the autocomplete menu disappears.
            # Opening the calendar during that refresh lets the late render
            # replace an otherwise valid model-selected date node. Give that
            # one cross-page transition time to finish; subsequent form and
            # filter actions keep the normal bounded harness settle.
            if location_refresh_marker is not None:
                _wait_for_location_refresh(self, location_refresh_marker)
        if action.get("kind") == "fill" and "search for places" in label and text is not None:
            current = self.evaluate(
                "(node => String(window.__jevFast?.nodes.get(node)?.value || ''))("
                + json.dumps(action.get("node"))
                + ")"
            )
            if current != text:
                # Google's prefilled country value occasionally survives the
                # first select-all. Retry the same chosen field/value through
                # normal browser input; this is execution validation, not a
                # location decision or task-specific selector.
                modifier = 4 if sys.platform == "darwin" else 2
                self.call(
                    "Input.dispatchKeyEvent",
                    type="keyDown",
                    key="a",
                    code="KeyA",
                    modifiers=modifier,
                    commands=["selectAll"],
                )
                self.call(
                    "Input.dispatchKeyEvent",
                    type="keyUp",
                    key="a",
                    code="KeyA",
                    modifiers=modifier,
                )
                self.call(
                    "Input.dispatchKeyEvent",
                    type="keyDown",
                    key="Backspace",
                    code="Backspace",
                )
                self.call(
                    "Input.dispatchKeyEvent",
                    type="keyUp",
                    key="Backspace",
                    code="Backspace",
                )
                self.call("Input.insertText", text=text)
            if task.get("_retry_location_primary"):
                # A full place name can make Google return only properties.
                # After the learned retry action types the primary city, wait
                # only until suggestions become observable; selection remains
                # a separate CLM decision.
                deadline = time.monotonic() + 2.5
                while time.monotonic() < deadline:
                    option_signature = self.evaluate(
                        "[...document.querySelectorAll('[role=\"option\"]')]"
                        ".map(element=>String(element.innerText||element.textContent||''))"
                        ".join('\\n')"
                    )
                    if option_signature and option_signature != retry_option_signature:
                        break
                    time.sleep(0.03)
        if action.get("role") == "option":
            from jev_ultrafast.browser import StalePage

            # Choosing a location starts a comparatively expensive listings
            # refresh.  The next learned decision only needs the form to be
            # usable; final verification already waits for result cards.  Do
            # not serialize the policy behind the unrelated listings load.
            may_redirect_surface = (
                task is not None
                and task["surface"] == "vacation_rentals"
                and not re.search(r"\b(?:vacation\s+)?rentals?\b", label)
            )
            task.pop("_retry_location_primary", None)
            # Do not serialize the policy behind a fixed listings delay.  A
            # location choice can replace the form once after the option menu
            # closes, so wait only until the committed form itself is stable.
            # Including the harness input identity/value signature catches
            # that late React replacement without waiting for property cards.
            # A location RPC can finish, expose a usable form briefly, then
            # replace it once more when listings commit.  Requiring a short
            # stable-form window prevents the next learned calendar click
            # from landing on that disposable intermediate form.  This is
            # keyed to observed form identity/value stability, not a fixed
            # page-load sleep.
            stable_window = 0.2 if may_redirect_surface else 0.1
            deadline = time.monotonic() + (1.0 if may_redirect_surface else 0.75)
            last_key = None
            stable_since = None
            while time.monotonic() < deadline:
                try:
                    transition = self.evaluate(r"""(() => {
                      const c=window.__jevFast;
                      if (!c) return null;
                      const elements=[...document.querySelectorAll('button,input,[role]')];
                      const fold=value=>String(value||'').replace(/\s+/g,' ')
                        .trim().toLowerCase();
                      const locationControl=elements.find(e=>
                        fold(c.guard(e)?.[2]||e.getAttribute('aria-label'))
                          .includes('search for places'));
                      const selected=[...document.querySelectorAll('[role="tab"],a')]
                        .find(e=>e.getAttribute('aria-current')==='true' ||
                          e.getAttribute('aria-selected')==='true');
                      return {
                        url:globalThis.location.href,
                        value:String(locationControl?.value||''),
                        committed:new URL(globalThis.location.href).searchParams.has('q'),
                        surface:fold(c.guard(selected)?.[2]||
                          selected?.getAttribute('aria-label')||selected?.textContent),
                        checkin:elements.some(e=>String(c.guard(e)?.[2]||'')
                          .toLowerCase().includes('check-in')),
                        expanded:elements.some(e=>e.getAttribute('aria-expanded')==='true' &&
                          String(c.guard(e)?.[2]||'').toLowerCase()
                            .includes('search for places')),
                      };
                    })()""")
                except StalePage:
                    transition = None
                now = time.monotonic()
                if transition and transition["committed"] and transition["value"] and not transition["expanded"]:
                    transitioned = True
                else:
                    transitioned = False
                if transition and transition["checkin"] and transitioned:
                    key = (
                        transition["url"],
                        transition["value"],
                        transition["surface"],
                    )
                    if key == last_key:
                        stable_since = stable_since or now
                        if transition["committed"] and transition["value"] and now - stable_since >= stable_window:
                            break
                    else:
                        last_key = key
                        stable_since = now
                else:
                    stable_since = None
                time.sleep(0.02)
        if action.get("kind") == "click" and (label == "check-in" or "open check-in" in label):
            deadline = time.monotonic() + 1.2
            opened = False
            while time.monotonic() < deadline:
                opened = visible_calendar_open()
                if opened:
                    self.evaluate(
                        "window.__lodgingSelectedDates=[];window.__lodgingFastCalendar=true"
                    )
                    break
                time.sleep(0.02)
            if not opened:
                retry_deadline = time.monotonic() + 3.0
                while time.monotonic() < retry_deadline:
                    if reopen_selected_calendar_once():
                        open_deadline = time.monotonic() + 1.2
                        while time.monotonic() < open_deadline:
                            opened = visible_calendar_open()
                            if opened:
                                self.evaluate(
                                    "window.__lodgingSelectedDates=[];"
                                    "window.__lodgingFastCalendar=true"
                                )
                                break
                            time.sleep(0.02)
                        break
                    time.sleep(0.05)
        opens_filter_dialog = (
            label == "all filters"
            or label.startswith("amenities,")
            or label.startswith("guest rating,")
            or label.startswith("property type,")
        )
        if action.get("kind") == "click" and opens_filter_dialog:
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                opened = self.evaluate(
                    r"""[...document.querySelectorAll('dialog,[role="dialog"]')].some(dialog=>{
                      const text=String(dialog.innerText||'');
                      const r=dialog.getBoundingClientRect();
                      if (!(r.width>0 && r.height>0 && /close dialog/i.test(text) &&
                            /(clear all|amenities|guest rating|property type)/i.test(text))) return false;
                      return [...dialog.querySelectorAll(
                        'input[type="checkbox"],input[type="radio"],[role="checkbox"],[role="radio"]'
                      )].some(element=>{
                        const er=element.getBoundingClientRect();
                        const x=er.x+er.width/2, y=er.y+er.height/2;
                        return er.width>0 && er.height>0 && x>=0 && y>=0 &&
                          x<innerWidth && y<innerHeight &&
                          element.contains(document.elementFromPoint(x,y));
                      });
                    })"""
                )
                if opened:
                    break
                time.sleep(0.02)
        return result

    browser_module.Browser.fresh = lodging_fresh
    browser_module.Browser.act = lodging_act

    def cleanup():
        browser_module.READ_STATE = original_state
        browser_module.MARKER = original_marker
        browser_module.Browser.fresh = original_fresh
        browser_module.Browser.act = original_act

    return cleanup


def load_tasks(path: Path = TASKS_PATH) -> list[dict]:
    tasks = json.loads(path.read_text())["tasks"]
    ids = [task["id"] for task in tasks]
    if len(ids) != len(set(ids)):
        raise ValueError("Task IDs must be unique")
    required = {"id", "split", "surface", "location", "check_in", "check_out", "adults"}
    for task in tasks:
        missing = required - set(task)
        if missing:
            raise ValueError(f"{task.get('id', '<unknown>')} missing {sorted(missing)}")
        if date.fromisoformat(task["check_in"]) >= date.fromisoformat(task["check_out"]):
            raise ValueError(f"{task['id']} must check out after check-in")
        filters = task.get("filters", [])
        if not isinstance(filters, list):
            raise ValueError(f"{task['id']} filters must be a list")
        filter_keys = []
        for spec in filters:
            if not isinstance(spec, dict) or spec.get("kind") not in {"guest_rating", "amenity", "property_type"}:
                raise ValueError(f"{task['id']} has an unsupported filter: {spec!r}")
            if not str(spec.get("value") or "").strip():
                raise ValueError(f"{task['id']} filter values must be nonempty")
            filter_keys.append((spec["kind"], _fold(spec["value"])))
        if len(filter_keys) != len(set(filter_keys)):
            raise ValueError(f"{task['id']} repeats the same filter")
    return tasks


def task_goal(task: dict) -> str:
    check_in = date.fromisoformat(task["check_in"])
    check_out = date.fromisoformat(task["check_out"])
    kind = "hotels" if task["surface"] == "hotels" else "vacation rentals"
    filter_phrases = []
    for spec in task.get("filters", []):
        if spec["kind"] == "guest_rating":
            filter_phrases.append(f"a guest rating of {spec['value']} or higher")
        elif spec["kind"] == "amenity":
            filter_phrases.append(f"the {spec['value']} amenity")
        else:
            filter_phrases.append(f"property type {spec['value']}")
    constraints = f" Apply filters for {', and '.join(filter_phrases)}." if filter_phrases else ""
    return (
        f"Find {kind} in {task['location']}. Check in on {check_in:%B} {check_in.day}, "
        f"{check_in.year} and check out on {check_out:%B} {check_out.day}, {check_out.year} "
        f"for {task['adults']} adult{'s' if task['adults'] != 1 else ''}.{constraints} "
        f"Stop when matching {kind} are visible. Do not open or book a property."
    )


def make_lodging_chooser(config: ModelConfig, task: dict):
    """Route lodging form, workflow-stage, and autocomplete learned CLM modes."""

    def choose(state, goal, history):
        base, targets, controls, _ = build_request(
            state,
            goal,
            history,
            config.name,
            LODGING_PROMPTS,
        )
        body, actions = joint_request(base, config.name)
        indexed_body = normalize_lodging_body(body, task["surface"], retain_indices=True)
        body = normalize_lodging_body(body, task["surface"])
        if "autocomplete_action" in body.get("questions", {}):
            routed_autocomplete = lodging_autocomplete_request(body, task)
            if routed_autocomplete is None:
                raise ValueError("No geographic lodging autocomplete choice available; no action executed.")
            model_body, answer_to_action = routed_autocomplete
            question_id = "lodging_autocomplete"
            record_body = indexed_body
            available_actions = {
                label: action
                for label, action in actions.items()
                if label in model_body["questions"][question_id]["criteria"]
            }
            stage_request = None
        else:
            routed = lodging_stage_request(body, task)
            if routed is None:
                raise ValueError("No semantic lodging-stage action available; no action executed.")
            model_body, stage_labels = routed
            question_id = next(iter(model_body["questions"]))
            available_actions = {
                label: actions[source_label] for label, source_label in stage_labels.items() if source_label in actions
            }
            model_body["questions"][question_id]["criteria"] = {
                label: description
                for label, description in model_body["questions"][question_id]["criteria"].items()
                if label in available_actions
            }
            answer_to_action = {label: stage_labels[label] for label in available_actions}
            stage_request = model_body
            record_body = with_indexed_state(model_body, indexed_body)
        started = time.perf_counter()
        result = _post_json(config, model_body)
        answer = _validate_choice(result["answers"].get(question_id, {}), available_actions)
        answer_label = answer["choice"]
        source_label = answer_to_action[answer_label]
        if model_body.get("state", {}).get("retry_primary_city") and source_label.startswith("TYPE_TEXT:"):
            task["_retry_location_primary"] = True
        operation, target = actions[source_label]
        choice = (
            targets[operation][target]["id"]
            if target is not None
            else controls[operation]["id"]
            if operation in controls
            else operation
        )
        latency_ms = round((time.perf_counter() - started) * 1000)
        server_latency_ms = result.get("_transport", {}).get("server_latency_ms")
        return {
            "choice": choice,
            "operation": operation,
            "target": target,
            "confidence": answer["confidence"],
            "probabilities": {
                (
                    targets[candidate_operation][candidate_target]["id"]
                    if candidate_target is not None
                    else controls[candidate_operation]["id"]
                    if candidate_operation in controls
                    else candidate_operation
                ): probability
                for candidate_label, probability in answer["probabilities"].items()
                for candidate_operation, candidate_target in [available_actions[candidate_label]]
            },
            "operation_probabilities": {
                candidate_operation: sum(
                    probability
                    for candidate_label, probability in answer["probabilities"].items()
                    if available_actions[candidate_label][0] == candidate_operation
                )
                for candidate_operation in {value[0] for value in available_actions.values()}
            },
            "target_probabilities": {
                candidate_target: probability
                for candidate_label, probability in answer["probabilities"].items()
                if available_actions[candidate_label][0] == operation
                and (candidate_target := available_actions[candidate_label][1]) is not None
            },
            "target_confidence": answer["confidence"],
            "raw_answers": result["answers"],
            "model": result.get("model", config.name),
            "usage": result.get("usage", {}),
            "latency_ms": latency_ms,
            "server_latency_ms": server_latency_ms,
            "transport_overhead_ms": (
                max(0, latency_ms - server_latency_ms) if server_latency_ms is not None else None
            ),
            "request": record_body,
            "model_request": model_body,
            "joint_action_label": source_label,
            "lodging_stage": answer_label if stage_request is not None else None,
            "google_lodging_transfer": True,
        }

    return choose


def make_location_text_helper(task: dict):
    """Supply the location only after the model selects the location field."""

    def field_text(context):
        label = str(context["field"].get("label", "")).strip().casefold()
        if "search for places" not in label:
            raise ValueError(f"No exact task text for lodging field: {label}")
        city, _, region = task["location"].partition(",")
        retry_primary = bool(task.get("_retry_location_primary", False))
        style = "raw-city" if retry_primary else task.get("location_query_style", "city")
        if style == "full":
            value = task["location"]
        elif style == "raw-city":
            value = city.strip()
        elif style == "city-in-region":
            value = f"{city.strip()} City in {region.strip()}"
        else:
            value = f"{city.strip()} City"
        return value, {
            "model": "exact-task-location-helper",
            "latency_ms": 0,
            "usage": {},
        }

    return field_text


def _start_continuous_recording(agent, folder: Path):
    """Record Chrome frames without adding screenshots to observations.

    This is the same CDP screencast mechanism used by the Flights demos. The
    capture loop is secondary evidence: an error is reported with the result
    but cannot alter the browser policy.
    """
    from browser_harness.helpers import drain_events

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "000000.jpg").write_bytes(
        base64.b64decode(
            agent.browser.call(
                "Page.captureScreenshot",
                format="jpeg",
                quality=85,
            )["data"]
        )
    )
    stop = threading.Event()
    errors: list[str] = []
    epoch = time.time()

    def capture() -> None:
        try:
            while not stop.is_set():
                for event in drain_events():
                    if event["method"] != "Page.screencastFrame" or event.get("session_id") != agent.browser.session:
                        continue
                    params = event["params"]
                    timestamp = max(
                        0,
                        round((params["metadata"]["timestamp"] - epoch) * 1000),
                    )
                    (folder / f"{timestamp:06d}.jpg").write_bytes(base64.b64decode(params["data"]))
                    agent.browser.call(
                        "Page.screencastFrameAck",
                        sessionId=params["sessionId"],
                    )
                stop.wait(0.015)
        except Exception as exc:  # recording must not change agent behavior
            errors.append(f"{type(exc).__name__}: {exc}")

    agent.browser.call(
        "Page.startScreencast",
        format="jpeg",
        quality=80,
        maxWidth=1280,
        maxHeight=780,
        everyNthFrame=2,
    )
    worker = threading.Thread(target=capture, daemon=True)
    worker.start()
    epoch = time.time()

    def finish() -> list[str]:
        time.sleep(0.08)
        stop.set()
        worker.join(timeout=3)
        try:
            agent.browser.call("Page.stopScreencast")
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
        return errors

    return finish, errors


def _observe_usable(agent, *, timeout: float = 15) -> dict:
    from jev_ultrafast.browser import StalePage

    deadline = time.monotonic() + timeout
    page = agent.state["page"]
    while time.monotonic() < deadline:
        labels = "\n".join(str(action.get("label", "")) for action in page.get("actions", []))
        if "Search for places, hotels and more" in labels and "Open Check-in" in labels:
            agent.state["page"] = page
            return page
        time.sleep(0.25)
        try:
            page = agent.browser.observe(screenshot=False)
        except StalePage:
            continue
    raise RuntimeError("Google lodging form did not become observable")


def prepare_surface(agent, task: dict) -> dict:
    """Select the requested Google surface without performing task actions."""
    page = _observe_usable(agent)
    controls = {
        "surface": "Hotels",
        "google_defaults_retained": True,
        "note": "location, dates, and guests remain for the model to correct",
    }
    if task["surface"] == "vacation_rentals":
        from jev_ultrafast.browser import StalePage

        deadline = time.monotonic() + 8
        while True:
            action = next(item for item in page["actions"] if str(item.get("label", "")).strip() == "Vacation rentals")
            try:
                marker = _location_refresh_marker(agent.browser)
                agent.browser.act(action, page)
                break
            except StalePage:
                if time.monotonic() >= deadline:
                    raise
                page = _observe_usable(agent)
        # The old surface also has a search box. Wait for the surface
        # transition, then take a new snapshot instead of reusing that box.
        _wait_for_location_refresh(agent.browser, marker, timeout=2.0)
        deadline = time.monotonic() + 2.0
        while True:
            try:
                agent.state["page"] = agent.browser.observe(screenshot=False)
                break
            except StalePage:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
        page = _observe_usable(agent)
        controls["surface"] = "Vacation rentals"
    agent.state["page"] = page
    return controls


def restore_rental_surface_preserving_query(agent, task: dict | None = None) -> dict:
    """Restore Vacation Rentals without clearing a completed learned form.

    Google may redirect a geographic autocomplete entity to the Hotels surface
    after the model has filled the rest of the lodging form. Clicking the
    Vacation Rentals tab at that point creates a new empty search. Reuse the
    current result URL instead and change only Google's surface parameter so
    its opaque ``ts`` query (location, dates, and guests) stays intact.
    """
    current = str(agent.state["page"].get("url", ""))
    parsed = urlparse(current)
    if parsed.hostname != "www.google.com" or parsed.path != "/travel/search":
        raise RuntimeError("Cannot preserve lodging query outside Google Travel search")
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if not query.get("ts"):
        raise RuntimeError("Cannot preserve lodging form without Google's ts query")
    if task is not None:
        # A hotel/resort autocomplete suggestion can preserve ``ictx=3`` while
        # visibly switching the selected tab to Hotels.  The explicit surface
        # query is the generic Google Travel equivalent of selecting a rental
        # suggestion; the opaque ``ts`` value retains location, dates, guests.
        query["q"] = f"{task['location']} vacation rentals"
    query["ictx"] = "3"
    target = urlunparse(parsed._replace(query=urlencode(query)))
    agent.browser.call("Page.navigate", url=target)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            if agent.browser.evaluate("document.readyState") == "complete":
                break
        except Exception:
            pass
        time.sleep(0.02)
    page = _observe_usable(agent)
    agent.state["page"] = page
    observation = annotate_live_surface(agent)
    return {
        "surface": "Vacation rentals",
        "restoration": "preserved Google ts query; made Vacation rentals explicit in q and ictx=3",
        "selected_surface": observation.get("selected_surface"),
    }


def observe_live_surface(agent) -> dict:
    """Capture the actually selected lodging tab, not only Google's URL hint."""
    return agent.browser.evaluate(
        r"""(() => {
          const fold=value=>String(value||'').replace(/\s+/g,' ').trim();
          const tabs=[...document.querySelectorAll('a,button,[role="link"],[role="tab"]')]
            .filter(element=>['Hotels','Vacation rentals'].includes(fold(
              element.getAttribute('aria-label')||element.textContent)));
          const rows=tabs.map(element=>({
            label:fold(element.getAttribute('aria-label')||element.textContent),
            ariaCurrent:element.getAttribute('aria-current'),
          }));
          const selected=rows.find(row=>row.ariaCurrent==='true');
          return {url:location.href,selected_surface:selected?.label||null,tabs:rows};
        })()"""
    )


def observe_filter_dialog(agent) -> dict:
    """Capture a compact accessibility diagnostic for Google's filter sheet."""
    return agent.browser.evaluate(
        r"""(() => {
          const fold=value=>String(value||'').replace(/\s+/g,' ').trim();
          const name=element=>fold(element.getAttribute('aria-label')||
            element.getAttribute('title')||element.textContent);
          const nodes=[...document.querySelectorAll(
            'button,input,[role="button"],[role="checkbox"],[role="radio"],[role="dialog"]')];
          return {
            dialogs:[...document.querySelectorAll('dialog,[role="dialog"]')].filter(element=>
              /filter|amenit|guest rating|property type/i.test(name(element))
            ).map(element=>({
              name:name(element).slice(0,500),
              ariaHidden:element.getAttribute('aria-hidden'),
              visible:element.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}),
              rect:Object.fromEntries(['x','y','width','height'].map(key=>[
                key,Math.round(element.getBoundingClientRect()[key])])),
            })),
            controls:nodes.map(element=>({
              tag:element.tagName,
              role:element.getAttribute('role'),
              type:element.getAttribute('type'),
              name:name(element).slice(0,200),
              ariaHidden:element.closest('[aria-hidden="true"]')?.getAttribute('aria-hidden')||null,
              checked:element.getAttribute('aria-checked')??
                (element.matches('input[type="checkbox"],input[type="radio"]') ? String(element.checked) : null),
              visible:element.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}),
              rect:Object.fromEntries(['x','y','width','height'].map(key=>[
                key,Math.round(element.getBoundingClientRect()[key])])),
            })).filter(row=>row.name && /clear all|pool|amenit|property type|rating|apply|done/i.test(row.name)),
            scrollables:[...document.querySelectorAll('*')].filter(element=>
              element.scrollHeight>element.clientHeight+8 &&
              element.getBoundingClientRect().width>200 &&
              element.getBoundingClientRect().height>200 &&
              element.getBoundingClientRect().left<500 &&
              /property type|amenit/i.test(name(element))
            ).map(element=>({
              tag:element.tagName,
              role:element.getAttribute('role'),
              name:name(element).slice(0,160),
              scrollTop:element.scrollTop,
              scrollHeight:element.scrollHeight,
              clientHeight:element.clientHeight,
              overflow:getComputedStyle(element).overflowY,
              rect:Object.fromEntries(['x','y','width','height'].map(key=>[
                key,Math.round(element.getBoundingClientRect()[key])])),
            })).slice(0,20),
          };
        })()"""
    )


def annotate_live_surface(agent) -> dict:
    observation = observe_live_surface(agent)
    agent.state["page"]["selected_surface"] = observation.get("selected_surface")
    return observation


def wait_for_verified_results(agent, task: dict, *, timeout: float = 12) -> bool:
    """Observe result loading without repeatedly rebuilding the full page state."""
    from jev_ultrafast.browser import StalePage

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        annotate_live_surface(agent)
        if verify(agent.state["page"], task, agent.state["history"])["passed"]:
            return True
        visible = agent.browser.evaluate(
            r"""(() => {
              const fold=value=>String(value||'').replace(/\s+/g,' ').trim().toLowerCase();
              const onTop=element=>{
                const r=element.getBoundingClientRect();
                const x=r.x+r.width/2, y=r.y+r.height/2;
                return r.width>0 && r.height>0 && x>=0 && y>=0 &&
                  x<innerWidth && y<innerHeight &&
                  element.contains(document.elementFromPoint(x,y));
              };
              const listingLike=[...document.querySelectorAll('a,[role="link"]')]
                .filter(onTop)
                .filter(element=>/(per night|reviews|stars|view prices)/i.test(fold(
                  element.getAttribute('aria-label')||element.textContent)));
              return listingLike.length>=2 ||
                /\b\d+\s+(?:properties?|results?|hotels?|vacation rentals?)\b/i.test(
                  fold(document.body?.innerText));
            })()"""
        )
        if not visible:
            time.sleep(0.05)
            continue
        try:
            agent.state["page"] = agent.browser.observe(screenshot=False)
            annotate_live_surface(agent)
            if verify(agent.state["page"], task, agent.state["history"])["passed"]:
                return True
        except StalePage:
            continue
    try:
        agent.state["page"] = agent.browser.observe(screenshot=False)
        annotate_live_surface(agent)
    except StalePage:
        pass
    return verify(agent.state["page"], task, agent.state["history"])["passed"]


def _fold(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _field_value(actions: list[dict], label: str) -> str:
    return next(
        (
            str(action.get("value") or "")
            for action in actions
            if action.get("kind") == "fill" and str(action.get("label", "")).strip() == label
        ),
        "",
    )


def _date_matches(value: str, expected: str) -> bool:
    wanted = date.fromisoformat(expected)
    folded = _fold(value)
    return any(
        marker in folded
        for marker in (
            _fold(f"{wanted:%a, %b} {wanted.day}"),
            _fold(f"{wanted:%b} {wanted.day}"),
            _fold(f"{wanted:%B} {wanted.day}"),
        )
    )


def verify(page: dict, task: dict, history: list[dict]) -> dict:
    """Verify surface, fields, exact clicked dates, guest count, and results."""
    actions = page.get("actions", [])
    parsed = urlparse(str(page.get("url", "")))
    evidence = _fold(page.get("text", "")) + "\n" + _fold("\n".join(str(action.get("label", "")) for action in actions))
    location_value = _field_value(actions, "Search for places, hotels and more")
    check_in_value = _field_value(actions, "Check-in")
    check_out_value = _field_value(actions, "Check-out")
    clicked_dates = {candidate for item in history if (candidate := _history_date(item.get("action"))) is not None}
    traveler = next(
        (
            str(action.get("label", ""))
            for action in actions
            if "Current number of travelers is" in str(action.get("label", ""))
        ),
        "",
    )
    listing_actions = [
        action
        for action in actions
        if action.get("role") == "link"
        and any(marker in _fold(action.get("label")) for marker in ("per night", "reviews", "stars", "view prices"))
    ]
    visible_results = len(listing_actions) >= 2 or bool(
        re.search(
            r"\b\d+\s+(?:properties?|results?|hotels?|vacation rentals?)\b",
            evidence,
        )
    )
    selected_surface = page.get("selected_surface")
    selected_filters = lodging_filter_checks(actions, task)
    executed_filters = lodging_filter_checks([], task, history)
    selected_categories = {
        kind
        for kind, marker in FILTER_CATEGORY_MARKERS.items()
        if any(
            marker in _fold(action.get("label"))
            and "selected" in _fold(action.get("label"))
            and "not selected" not in _fold(action.get("label"))
            for action in actions
        )
    }
    requested_categories = {spec["kind"] for spec in task.get("filters", [])}
    collapsed_count = max(
        (
            int(match.group(1))
            for action in actions
            if (match := re.search(r"all filters\s*\((\d+)\)", _fold(action.get("label"))))
        ),
        default=0,
    )
    collapsed_categories_verified = collapsed_count >= len(requested_categories)
    for spec in task.get("filters", []):
        key = _filter_key(spec)
        selected_filters[key] = selected_filters[key] or (
            executed_filters[key]
            and (spec["kind"] in selected_categories or collapsed_categories_verified)
        )
    location_kind = lodging_location_candidate_kind(
        task["location"],
        location_value,
        task["surface"],
    )
    checks = {
        "result_page": parsed.hostname == "www.google.com" and parsed.path == "/travel/search",
        "surface": selected_surface == ("Vacation rentals" if task["surface"] == "vacation_rentals" else "Hotels"),
        "location": location_kind
        in {
            "geographic place entity",
            "primary location query fallback",
            "vacation-rental query fallback",
        }
        or location_primary_matches(task["location"], location_value),
        "check_in": _date_matches(check_in_value, task["check_in"]),
        "check_out": _date_matches(check_out_value, task["check_out"]),
        "exact_date_years": {task["check_in"], task["check_out"]}.issubset(clicked_dates),
        "adults": f"current number of travelers is {task['adults']}" in _fold(traveler),
        "filters": all(selected_filters.values()),
        "visible_results": visible_results,
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "observed": {
            "location": location_value,
            "location_kind": location_kind,
            "check_in": check_in_value,
            "check_out": check_out_value,
            "traveler_control": traveler,
            "filters": selected_filters,
            "clicked_dates": sorted(clicked_dates),
        },
        "url": page.get("url", ""),
    }


def _history_date(value: object) -> str | None:
    from experiments.browser_eval.calendar_composite import _candidate_date

    return _candidate_date(str(value or ""))


def _trajectory(snapshot: dict) -> list[dict]:
    rows = []
    for index, decision in enumerate(snapshot.get("decisions", [])):
        request = decision.get("request")
        if not request:
            continue
        target = decision.get("target")
        target_index = target.split(":", 1)[0] if target else None
        target_element = next(
            (element for element in request["state"].get("elements", []) if str(element.get("index")) == target_index),
            None,
        )
        questions = request.get("questions", {})
        if "operation" in questions:
            available = candidate_actions(request)
        else:
            question_id, question = next(iter(questions.items()))
            available = [
                {
                    "operation": (str(label).split(":", 1)[0] if ":" in str(label) else question_id.upper()),
                    "target": str(label),
                    "description": description,
                }
                for label, description in question.get("criteria", {}).items()
            ]
        rows.append(
            {
                "step": index,
                "browser_state": request["state"],
                "available_candidate_actions": available,
                "selected_discrete_action": {
                    "browser_action_id": decision["choice"],
                    "operation": decision["operation"],
                    "target": target,
                },
                "operation_type": decision["operation"],
                "target_browser_element": target_element,
                "confidence": decision.get("confidence"),
                "latency_ms": decision.get("latency_ms"),
                "server_latency_ms": decision.get("server_latency_ms"),
                "decision_model": decision.get("model"),
                "model_request": decision.get("model_request"),
            }
        )
    return rows


def diagnose_failure(snapshot: dict, verification: dict, error: str | None) -> list[str]:
    """Assign evidence-based failure categories without changing the outcome."""
    if verification["passed"]:
        return []
    labels = [_fold(item.get("action")) for item in snapshot.get("history", [])]
    checks = verification["checks"]
    categories = []
    if error and "fully observed filter panel does not expose" in error:
        return ["requested_filter_unavailable"]
    if error and "No exact task text for lodging field: check-out" in error:
        return ["typed_date_field_instead_of_opening_calendar"]
    if error and "No exact task text for lodging field: check-in" in error:
        return ["typed_date_field_instead_of_opening_calendar"]
    if error and "did not become observable" in error:
        categories.append("surface_setup_or_accessibility")
    if labels and labels[0] in {"blocked", "done"}:
        categories.append("immediate_terminal_decision")
    if not checks["location"]:
        categories.append(
            "autocomplete_or_location"
            if any("search for places" in label for label in labels)
            else "location_field_not_reached"
        )
    elif not checks["check_in"] or not checks["check_out"]:
        categories.append(
            "calendar_navigation_or_selection"
            if any("check-" in label or _history_date(label) for label in labels)
            else "calendar_not_reached"
        )
    elif not checks["adults"]:
        categories.append("guest_count")
    elif not checks["filters"]:
        categories.append("filter_selection")
    core_and_filters = all(checks[key] for key in ("location", "check_in", "check_out", "adults", "filters"))
    if core_and_filters and not checks["visible_results"]:
        categories.append("results_loading_or_completion")
    if snapshot.get("status") == "blocked":
        categories.append("policy_blocked")
    return list(dict.fromkeys(categories)) or ["unclassified"]


def run_task(
    task: dict,
    config: ModelConfig,
    output: Path,
    max_seconds: float,
    max_actions: int,
    *,
    chooser_override=None,
    policy_description: str | None = None,
    record: bool = False,
    fast_calendar_settle: bool = True,
) -> dict:
    from jev_ultrafast import agent as agent_module

    is_jev = config.name.startswith("jev")
    if is_jev:
        chooser = chooser_override or make_chooser(config, LODGING_PROMPTS)
    else:
        base = make_lodging_chooser(config, task)
        chooser = chooser_override or make_lodging_calendar_chooser(
            config,
            config.name,
            LODGING_PROMPTS,
            base_choose=base,
        )
    original_choose = agent_module.choose
    original_field_text = agent_module.field_text
    agent_module.choose = chooser
    agent_module.field_text = make_location_text_helper(task)
    cleanup_context = None
    cleanup_snapshot = None
    agent = None
    error = None
    setup = None
    record_dir = None
    finish_recording = None
    recording_errors: list[str] = []
    wall_started = time.perf_counter()
    try:
        cleanup_snapshot = _install_lodging_snapshot(
            task,
            fast_calendar_settle=fast_calendar_settle,
        )
        cleanup_context = _install_isolated_browser_context()
        record_dir = output.parent / f"{output.stem}-frames" if record else None
        agent = agent_module.Agent(START_URL, task_goal(task))
        setup = prepare_surface(agent, task)
        if record_dir:
            try:
                finish_recording, recording_errors = _start_continuous_recording(agent, record_dir)
            except Exception as exc:
                recording_errors.append(f"{type(exc).__name__}: {exc}")
        setup["restored_after_entity_redirect"] = False
        for state in agent.run():
            last = state["history"][-1] if state["history"] else {}
            print(task["id"], state["elapsed_ms"], state["status"], last.get("action", ""), flush=True)
            annotate_live_surface(agent)
            progress = verify(agent.state["page"], task, agent.state["history"])
            if task["surface"] == "vacation_rentals" and not progress["checks"]["surface"]:
                restored = restore_rental_surface_preserving_query(agent, task)
                setup.update(restored)
                setup["restored_after_entity_redirect"] = True
                restored_progress = verify(agent.state["page"], task, agent.state["history"])
                if all(
                    restored_progress["checks"][key]
                    for key in (
                        "result_page",
                        "surface",
                        "location",
                        "check_in",
                        "check_out",
                        "exact_date_years",
                        "adults",
                        "filters",
                    )
                ):
                    setup["restored_result_verified"] = wait_for_verified_results(agent, task)
                    if setup["restored_result_verified"]:
                        break
                continue
            if all(
                progress["checks"][key]
                for key in (
                    "result_page",
                    "surface",
                    "location",
                    "check_in",
                    "check_out",
                    "exact_date_years",
                    "adults",
                    "filters",
                )
            ):
                # All learned choices are complete. Listings may render a few
                # seconds later; observe that transition instead of allowing
                # redundant model actions to reopen completed controls.
                setup["result_wait_verified"] = wait_for_verified_results(agent, task)
                if setup["result_wait_verified"]:
                    break
            if state["elapsed_ms"] >= max_seconds * 1000:
                error = f"TimeBudgetExceeded: {max_seconds * 1000:.0f} ms"
                break
            if len(state["history"]) >= max_actions:
                error = f"ActionBudgetExceeded: {max_actions} actions"
                break
            if last.get("kind") == "wait":
                time.sleep(0.1)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        agent_module.choose = original_choose
        agent_module.field_text = original_field_text

    # The verifier may wait for Google's listing cards after the final learned
    # action. Save that verified settled page as the recording's last frame;
    # otherwise a successful demo can end on Google's transient white loader.
    if agent and record_dir and verify(agent.state["page"], task, agent.state["history"])["passed"]:
        try:
            agent.state["page"] = agent.browser.observe(screenshot=True)
            final_ms = round((time.perf_counter() - agent.state["started_at"]) * 1000)
            (record_dir / f"{final_ms:06d}.jpg").write_bytes(base64.b64decode(agent.state["page"]["screenshot"]))
        except Exception:
            # Recording is secondary evidence; it must not change task status.
            pass

    if finish_recording:
        try:
            finish_recording()
        except Exception as exc:
            recording_errors.append(f"{type(exc).__name__}: {exc}")

    surface_observation = annotate_live_surface(agent) if agent else None
    snapshot = (
        agent.snapshot()
        if agent
        else {
            "status": "error",
            "page": {"url": "", "actions": [], "text": ""},
            "history": [],
            "decisions": [],
        }
    )
    verification = verify(snapshot["page"], task, snapshot.get("history", []))
    task_end_to_end_ms = round((time.perf_counter() - wall_started) * 1000)
    # The detailed dialog dump scans the whole results DOM. It is useful when
    # diagnosing a filter failure but must not inflate successful task latency.
    filter_dialog_observation = (
        observe_filter_dialog(agent)
        if agent and task.get("filters") and not verification["passed"]
        else None
    )
    latencies = [float(row["latency_ms"]) for row in snapshot.get("decisions", []) if row.get("latency_ms") is not None]
    server_latencies = [
        float(row["server_latency_ms"])
        for row in snapshot.get("decisions", [])
        if row.get("server_latency_ms") is not None
    ]
    result = {
        "task": task,
        "goal": task_goal(task),
        "model": {"name": config.name, "endpoint": config.endpoint},
        "success": verification["passed"],
        "verification": verification,
        "failure_categories": diagnose_failure(snapshot, verification, error),
        "error": error,
        "controls": {
            "surface_setup": setup,
            "surface_observation": surface_observation,
            "filter_dialog_observation": filter_dialog_observation,
            "text_helper": "exact task location after model-selected location field",
            "dates": (
                "Model selects observed calendar actions"
                if is_jev or chooser_override is not None
                else "CLM selects calendar actions from visible options labeled for requested date matches"
            ),
            "guests": "model controlled; no deterministic guest controller",
            "browser": "fresh isolated context per trial",
            "representation": "lodging form only; sponsored/listing cards removed from candidates",
            "policy": policy_description or "matched learned CLM lodging policy",
        },
        "metrics": {
            "decision_count": len(latencies),
            "action_count": len(snapshot.get("history", [])),
            "mean_decision_latency_ms": statistics.fmean(latencies) if latencies else None,
            "median_decision_latency_ms": statistics.median(latencies) if latencies else None,
            "mean_server_latency_ms": statistics.fmean(server_latencies) if server_latencies else None,
            "agent_elapsed_ms": snapshot.get("elapsed_ms"),
            "end_to_end_ms": task_end_to_end_ms,
        },
        "recording": {
            "mode": "continuous_cdp_screencast" if record else None,
            "frame_count": len(list(record_dir.glob("*.jpg"))) if record_dir and record_dir.exists() else 0,
            "errors": recording_errors,
        },
        "trajectory": _trajectory(snapshot),
        "snapshot": snapshot,
        "prompt": LODGING_PROMPTS,
        "prompt_sha256": hashlib.sha256(json.dumps(LODGING_PROMPTS, sort_keys=True).encode()).hexdigest(),
        "harness_hashes": _core_hashes(),
    }
    cleanup_errors = []
    if agent:
        try:
            agent.close()
        except Exception as exc:
            cleanup_errors.append(f"agent.close: {type(exc).__name__}: {exc}")
    if cleanup_context:
        try:
            cleanup_context()
        except Exception as exc:
            cleanup_errors.append(f"browser context: {type(exc).__name__}: {exc}")
    if cleanup_snapshot:
        cleanup_snapshot()
    result["cleanup_errors"] = cleanup_errors
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model",
        choices=("clm", "jev", "qwen", "openai-decisions"),
        default="clm",
    )
    parser.add_argument(
        "--split",
        choices=("train", "dev", "eval", "probe"),
        default="dev",
    )
    parser.add_argument("--tasks-path", type=Path, default=TASKS_PATH)
    parser.add_argument(
        "--location-query-style",
        choices=("city", "raw-city", "full", "city-in-region"),
        default="full",
        help=(
            "Generic text normalization used after CLM selects the location field; full is the selected robust default."
        ),
    )
    parser.add_argument("--surface", choices=("hotels", "vacation_rentals"), action="append")
    parser.add_argument("--task-id", action="append")
    parser.add_argument("--allow-eval", action="store_true")
    parser.add_argument("--clm-url", default=TRAVEL_URL)
    parser.add_argument("--clm-model", default=TRAVEL_MODEL)
    parser.add_argument("--qwen-url", default="https://openrouter.ai/api/v1")
    parser.add_argument(
        "--qwen-model",
        default="qwen/qwen3-30b-a3b",
    )
    parser.add_argument("--qwen-api-key-env", default="OPENROUTER_API_KEY")
    parser.add_argument("--qwen-reasoning-effort", default="medium")
    parser.add_argument("--qwen-max-tokens", type=int, default=192)
    parser.add_argument("--openai-url", default="https://api.openai.com/v1/decisions")
    parser.add_argument("--openai-model", default="gpt-6-luna")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--max-seconds", type=float, default=75)
    parser.add_argument("--max-actions", type=int, default=45)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--record", action="store_true")
    parser.add_argument(
        "--legacy-calendar-settle",
        action="store_true",
        help="Ablation: use the core broad page-mutation settle for plain lodging calendar navigation.",
    )
    args = parser.parse_args()
    if args.split == "eval" and not args.allow_eval:
        parser.error("eval is sealed; pass --allow-eval only after checkpoint selection")
    load_env(args.env_file)
    tasks = [task for task in load_tasks(args.tasks_path) if task["split"] == args.split]
    tasks = [{**task, "location_query_style": args.location_query_style} for task in tasks]
    if args.surface:
        tasks = [task for task in tasks if task["surface"] in set(args.surface)]
    if args.task_id:
        tasks = [task for task in tasks if task["id"] in set(args.task_id)]
    if not tasks:
        parser.error("no matching tasks")
    qwen_config = None
    if args.model == "qwen":
        from experiments.browser_eval.qwen_teacher import QwenTeacherConfig

        api_key = os.getenv(args.qwen_api_key_env, "")
        local_qwen = args.qwen_url.startswith(("http://127.0.0.1", "http://localhost"))
        if not api_key and not local_qwen:
            parser.error(f"Qwen requires {args.qwen_api_key_env}")
        qwen_config = QwenTeacherConfig(
            endpoint=args.qwen_url,
            model=args.qwen_model,
            api_key=api_key,
            reasoning_effort=args.qwen_reasoning_effort,
            max_tokens=args.qwen_max_tokens,
        )
        config = ModelConfig(
            name=args.qwen_model,
            endpoint=args.qwen_url.rstrip("/") + "/chat/completions",
        )
    else:
        config = model_config(
            args.model,
            args.clm_url,
            args.clm_model,
            args.openai_url,
            args.openai_model,
        )
    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    for task in tasks:
        chooser_override = None
        if qwen_config is not None:
            from experiments.browser_eval.qwen_teacher import make_qwen_chooser

            chooser_override = make_qwen_chooser(qwen_config, LODGING_PROMPTS)
        elif args.model == "openai-decisions":
            from experiments.browser_eval.openai_decisions import (
                make_openai_decisions_chooser,
            )

            chooser_override = make_openai_decisions_chooser(config, LODGING_PROMPTS)
        results.append(
            run_task(
                task,
                config,
                args.output / f"{task['id']}.json",
                args.max_seconds,
                args.max_actions,
                chooser_override=chooser_override,
                policy_description=f"matched lodging evaluation with {config.name}",
                record=args.record,
                fast_calendar_settle=not args.legacy_calendar_settle,
            )
        )
    successful = sum(result["success"] for result in results)
    summary = {
        "checkpoint": config.name,
        "split": args.split,
        "protocol": (
            f"matched lodging evaluation (split={args.split}); same observed candidate actions, "
            "helper, browser setup, verifier, and timing boundary; provider-native request "
            "representation; all scored form/calendar choices are learned"
        ),
        "trials": len(results),
        "successes": successful,
        "task_success_rate": successful / len(results),
        "mean_decision_latency_ms": mean_decision_latency_ms(results),
        "mean_end_to_end_ms": statistics.fmean(r["metrics"]["end_to_end_ms"] for r in results),
        "failure_counts": {
            category: sum(category in result["failure_categories"] for result in results)
            for category in sorted({category for result in results for category in result["failure_categories"]})
        },
        "results": [
            {
                "task_id": result["task"]["id"],
                "success": result["success"],
                "checks": result["verification"]["checks"],
                "failure_categories": result["failure_categories"],
                "metrics": result["metrics"],
                "error": result["error"],
            }
            for result in results
        ],
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
