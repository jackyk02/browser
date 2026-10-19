"""Observed actions through Browser Harness; one CDP session, no per-step subprocess."""

import hashlib
import json
import re
import sys
import time
from pathlib import Path

from browser_harness.admin import ensure_daemon
from browser_harness.helpers import cdp

# Atomically read visible content and controls, preserving actual DOM node identity.
READ_STATE = Path(__file__).with_name("snapshot.js").read_text()
MARKER = f"(() => {{ const state={READ_STATE}; return state?.marker ?? null; }})()"

CALENDAR_DATE = re.compile(
    r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s*"
    r"(January|February|March|April|May|June|July|August|September|October|"
    r"November|December)\s+\d{1,2},\s+\d{4}\b",
    re.IGNORECASE,
)
CALENDAR_MONTH = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|"
    r"November|December)(?:\s+\d{4})?\b",
    re.IGNORECASE,
)
CALENDAR_DAY = re.compile(r"(?m)^\s*(?:[1-9]|[12]\d|3[01])\s*$")
CALENDAR_NAVIGATION = {"next", "next month", "previous", "previous month", "done"}

class StalePage(ValueError):
    """A decision no longer refers to the observed page."""


def _calendar_date_key(value):
    """Return the stable date portion of a Google calendar-cell label."""
    match = CALENDAR_DATE.search(str(value or ""))
    return match.group(0).casefold() if match else None


def _calendar_scope(value):
    """Whether surrounding text is recognizably a dense date-picker dialog."""
    text = str(value or "")
    months = {match.group(1).casefold() for match in CALENDAR_MONTH.finditer(text)}
    days = CALENDAR_DAY.findall(text)
    return (
        "underlined prices indicate cheapest" in text.casefold()
        or (len(months) >= 2 and "done" in text.casefold())
        or (len(months) >= 2 and len(days) >= 14)
    )


def _calendar_guard_matches(action, expected, current):
    """Ignore volatile sibling prices while retaining date-cell identity checks.

    Google updates the price text surrounding a date after the date was
    observed.  The core guard includes that surrounding text, so an otherwise
    identical date button can be rejected between prediction and execution.
    The node identity, role, date label, state attributes, and live visibility
    are still checked here; only the volatile surrounding text is excluded.
    """
    if not isinstance(expected, list) or not isinstance(current, list):
        return False
    if len(expected) < 2 or len(current) != len(expected):
        return False
    label = str(action.get("label") or "").strip().casefold().rstrip(". ")
    date_key = _calendar_date_key(action.get("label"))
    calendar_navigation = (
        label in CALENDAR_NAVIGATION
        and _calendar_scope(expected[-1])
        and _calendar_scope(current[-1])
    )
    if not date_key and not calendar_navigation:
        return False
    if date_key and (
        _calendar_date_key(expected[2]) != date_key
        or _calendar_date_key(current[2]) != date_key
    ):
        return False
    return current[:-1] == expected[:-1]


def _calendar_replacement_matches(action, expected, current):
    """Match a uniquely re-rendered calendar control by stable semantics."""
    if not isinstance(expected, list) or not isinstance(current, list):
        return False
    if len(expected) < 3 or len(current) != len(expected):
        return False
    label = str(action.get("label") or "").strip().casefold().rstrip(". ")
    date_key = _calendar_date_key(action.get("label"))
    if date_key:
        same_semantics = _calendar_date_key(current[2]) == date_key
    else:
        same_semantics = (
            label in CALENDAR_NAVIGATION
            and str(current[2] or "").strip().casefold().rstrip(". ") == label
            and _calendar_scope(expected[-1])
            and _calendar_scope(current[-1])
        )
    # Node identity is expected to differ after a React re-render. Preserve
    # role, value, enabled/selected state, href, and every other semantic guard.
    return same_semantics and current[1:2] + current[3:-1] == expected[1:2] + expected[3:-1]


def _post_input_settle_context(action, page):
    """Describe the observable effect that should settle after one input.

    Calendar prices are deliberately absent from this context.  Navigation is
    ready when the visible date set changes, selecting a date is ready when the
    calendar's confirmation label reflects it, and confirmation is ready when
    the calendar closes.
    """
    context = {"action": action}
    if action.get("kind") != "click" or type(action.get("node")) is not int:
        return context
    if action.get("role") == "option":
        # Fast cached decisions can otherwise observe and choose an option
        # again before Google's menu-closing animation commits the selection.
        context["option"] = {"label": str(action.get("label") or "").strip()}
        return context
    guard = page.get("guards", {}).get(str(action["node"]))
    if not isinstance(guard, list) or not guard or not _calendar_scope(guard[-1]):
        return context

    raw_label = str(action.get("label") or "").strip()
    label = raw_label.casefold().rstrip(". ")
    date_key = _calendar_date_key(raw_label)
    if date_key:
        kind = "select_date"
    elif label in {"next", "next month", "previous", "previous month"}:
        kind = "navigate"
    elif label.startswith("done"):
        kind = "confirm"
    else:
        return context

    before_dates = sorted({
        key
        for candidate in page.get("actions", [])
        if (key := _calendar_date_key(candidate.get("label")))
    })
    context["calendar"] = {
        "kind": kind,
        "date": date_key,
        "before_dates": before_dates,
    }
    return context


class Browser:
    def __init__(self, url):
        ensure_daemon()
        self.target = cdp("Target.createTarget", url="about:blank", background=True)["targetId"]
        self.session = cdp("Target.attachToTarget", targetId=self.target, flatten=True)["sessionId"]
        self.call("Emulation.setDeviceMetricsOverride", width=1120, height=780, deviceScaleFactor=1, mobile=False)
        # Keep rAF/menus rendering in an owned background tab, without activating the user's Chrome tab.
        self.call("Emulation.setFocusEmulationEnabled", enabled=True)
        self.call("Page.navigate", url=url)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self.evaluate("document.readyState") == "complete":
                break
            time.sleep(0.02)

    def call(self, method, **params):
        return cdp(method, session_id=self.session, **params)

    def evaluate(self, expression):
        response = self.call("Runtime.evaluate", expression=expression, returnByValue=True)
        if response.get("exceptionDetails"):
            raise StalePage("Document changed during evaluation")
        return response.get("result", {}).get("value")

    def observe(self, screenshot=True):
        if getattr(self, "after_input", None):
            context, self.after_input = self.after_input, None
            # This is read-only and happens after execution was logged, even if navigation interrupts it.
            try:
                self.call(
                    "Runtime.evaluate",
                    expression="""(context => new Promise(resolve => {
                      const action=context.action;
                      const calendar=context.calendar;
                      const option=context.option;
                      const field=window.__jevFast?.nodes.get(action.node);
                      const autocomplete=action.kind==='fill' && field?.getAttribute('role')==='combobox';
                      const calendarClick=!!calendar;
                      const optionClick=!!option;
                      const effectClick=calendarClick||optionClick;
                      const datePattern=new RegExp(
                        '\\\\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),'+
                        '\\\\s*(?:January|February|March|April|May|June|July|August|'+
                        'September|October|November|December)\\\\s+\\\\d{1,2},\\\\s+\\\\d{4}\\\\b','i');
                      const visible=e=>{
                        if (!e?.isConnected) return false;
                        const r=e.getBoundingClientRect();
                        return !!(r.width && r.height && r.bottom>0 && r.top<innerHeight &&
                          e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));
                      };
                      const calendarControls=()=>[...document.querySelectorAll(
                        'button,[role="button"],[role="gridcell"],[role="checkbox"]')];
                      const buttonLabels=()=>calendarControls()
                        .filter(visible)
                        .map(e=>String(window.__jevFast?.guard(e)?.[2]||e.getAttribute('aria-label')||e.textContent||'').trim());
                      const dateLayout=()=>calendarControls()
                        .filter(visible)
                        .map(button=>{
                          const label=String(window.__jevFast?.guard(button)?.[2]||
                            button.getAttribute('aria-label')||'');
                          const match=label.match(datePattern);
                          if (!match) return null;
                          const rect=button.getBoundingClientRect();
                          return [match[0].toLowerCase(),Math.round(rect.x),Math.round(rect.y)];
                        }).filter(Boolean).sort();
                      const visibleDates=()=>[...new Set(dateLayout().map(item=>item[0]))].sort();
                      const calendarOpen=()=>[...document.querySelectorAll('dialog,[role="dialog"]')]
                        .filter(visible)
                          .some(dialog=>[...dialog.querySelectorAll(
                            'button,[role="button"],[role="gridcell"],[role="checkbox"]')]
                          .filter(visible)
                          .some(button=>datePattern.test(String(
                            window.__jevFast?.guard(button)?.[2]||button.getAttribute('aria-label')||''
                          ))));
                      let frames=0, stableFrames=0, previousEffect=null, stopped=false;
                      const finish=()=>{stopped=true;resolve()};
                      setTimeout(finish,calendarClick ? 800 : optionClick ? 300 : autocomplete ? 200 : 50);
                      const ready=()=>{
                        if (stopped) return;
                        const ids=(field?.getAttribute('aria-controls')||field?.getAttribute('aria-owns')||'')
                          .split(/\\s+/).filter(Boolean);
                        const roots=ids.length ? ids.map(id=>document.getElementById(id)).filter(Boolean) : [document];
                        const options=roots.flatMap(root=>[...root.querySelectorAll('[role="option"]')]);
                        let effect=null;
                        if (calendar?.kind==='navigate') {
                          const dates=visibleDates();
                          const changed=JSON.stringify(dates)!==JSON.stringify(calendar.before_dates||[]);
                          if (changed && dates.length) effect=`layout:${JSON.stringify(dateLayout())}`;
                        } else if (calendar?.kind==='select_date') {
                          const requested=String(calendar.date||'').toLowerCase();
                          const requestedWithoutWeekday=requested.replace(/^[^,]+,\\s*/, '');
                          const confirmed=buttonLabels().some(label=>
                            /^done(?:\\.|\\s|$)/i.test(label) &&
                            label.toLowerCase().includes(requestedWithoutWeekday));
                          const selected=calendarControls().filter(visible).some(control=>{
                            const label=String(window.__jevFast?.guard(control)?.[2]||
                              control.getAttribute('aria-label')||control.textContent||'').toLowerCase();
                            const sameDate=label.includes(requested) ||
                              label.includes(requestedWithoutWeekday);
                            return sameDate && (
                              control.getAttribute('aria-selected')==='true' ||
                              control.getAttribute('aria-checked')==='true' ||
                              control.checked===true);
                          });
                          if (confirmed || selected || !calendarOpen()) effect=`selected:${requested}`;
                        } else if (calendar?.kind==='confirm') {
                          if (!calendarOpen()) effect='calendar-closed';
                        } else if (optionClick && !visible(field)) {
                          effect='option-dismissed';
                        }
                        if (effect && effect===previousEffect) stableFrames++;
                        else stableFrames=0;
                        previousEffect=effect;
                        if (effectClick && stableFrames>=3) finish();
                        else if (++frames>=2 && !effectClick && (!autocomplete || options.some(visible))) finish();
                        else requestAnimationFrame(ready);
                      };
                      requestAnimationFrame(ready);
                    }))(""" + json.dumps(context) + ")",
                    awaitPromise=True,
                    returnByValue=True,
                )
            except RuntimeError:
                pass
        for attempt in range(10):
            try:
                return browser_operation(
                    {"operation": "observe", "session": self.session, "screenshot": screenshot}
                )
            except StalePage:
                if attempt == 9:
                    raise
                time.sleep(0.02)
        raise StalePage("Page did not settle")

    def fresh(self, page, action=None):
        if action is not None and action["kind"] in {"click", "select"}:
            node = action["node"]
            if type(node) is not int:
                return False
            current = self.evaluate(
                "(() => { const c=window.__jevFast; "
                f"return c ? [c.pageKey(),c.guard(c.nodes.get({node}))] : null; }})()"
            )
            expected_guard = page["guards"].get(str(node))
            if current == [page["page_key"], expected_guard]:
                return True
            if (
                isinstance(current, list)
                and len(current) == 2
                and _calendar_guard_matches(action, expected_guard, current[1])
            ):
                return True
            if not (
                _calendar_date_key(action.get("label"))
                or (
                    str(action.get("label") or "").strip().casefold().rstrip(". ")
                    in CALENDAR_NAVIGATION
                    and isinstance(expected_guard, list)
                    and _calendar_scope(expected_guard[-1])
                )
            ):
                return False
            replacements = self.evaluate("""(() => {
              const c=window.__jevFast;
              if (!c) return [];
              const identity=e=>{
                if (!c.ids.has(e)) c.ids.set(e,c.next++);
                const id=c.ids.get(e); c.nodes.set(id,e); return id;
              };
              return [...document.querySelectorAll(
                'button,[role="button"],[role="gridcell"],[role="checkbox"]')]
                .map(e=>{ const guard=c.guard(e); return guard ? [identity(e),guard] : null; })
                .filter(Boolean);
            })()""") or []
            matches = [
                (item[0], item[1])
                for item in replacements
                if isinstance(item, list)
                and len(item) == 2
                and _calendar_replacement_matches(action, expected_guard, item[1])
            ]
            if len(matches) != 1:
                return False
            action["node"] = matches[0][0]
            return True
        return self.evaluate(MARKER) == page["marker"]

    def act(self, action, page, text=None):
        if not self.fresh(page, action):
            raise StalePage("Page changed since this decision. Observe again.")
        if action["kind"] == "wait":
            time.sleep(0.1)
        settle_context = _post_input_settle_context(action, page)
        result = browser_operation({"operation": "act", "session": self.session, "action": action, "text": text})
        self.after_input = settle_context if action["kind"] != "wait" else None
        return result

    def close(self):
        if self.target:
            cdp("Target.closeTarget", targetId=self.target)
            self.target = None


def fingerprint(state):
    content = {k: state[k] for k in ("url", "text", "actions", "scroll")}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def browser_operation(request):
    operation = request["operation"]
    session = request["session"]

    def call(method, **params):
        return cdp(method, session_id=session, **params)

    def evaluate(expression):
        result = call("Runtime.evaluate", expression=expression, returnByValue=True)
        if result.get("exceptionDetails"):
            if operation == "act" and request["action"]["kind"] == "select":
                raise RuntimeError("Dropdown execution was interrupted; inspect before retrying.")
            raise StalePage("Document changed during evaluation")
        return result.get("result", {}).get("value")

    if operation == "act":
        action = request["action"]
        kind = action["kind"]
        if kind == "scroll":
            call("Input.dispatchMouseEvent", type="mouseWheel", x=550, y=650, deltaX=0, deltaY=action["delta"])
        elif kind != "wait":
            if type(action["node"]) is not int:
                raise ValueError("Invalid observed node")
            # Code-owned node IDs refer to actual observed elements, never model-generated selectors.
            target = evaluate("""(action => {
              const c=window.__jevFast;
              let e=c?.nodes.get(action.node);
              const point=e=>{
                if (!e?.isConnected || e.matches(':disabled') ||
                    e.closest('[aria-disabled="true"],[inert]') ||
                    !e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})) return null;
                if (action.kind==='fill' &&
                    (e.readOnly || e.getAttribute('aria-readonly')==='true')) return null;
                const r=e.getBoundingClientRect(), x=r.x+r.width/2, y=r.y+r.height/2;
                if (!r.width || !r.height || x<0 || y<0 || x>=innerWidth || y>=innerHeight)
                  return null;
                if (!e.contains(document.elementFromPoint(x,y))) return null;
                return {x,y};
              };
              let position=point(e);
              let calendarDebug=null;
              if (!position && action.kind==='click' && c) {
                const raw=String(action.label||'').trim();
                const monthNames='January|February|March|April|May|June|July|August|'+
                  'September|October|November|December';
                const datePattern=new RegExp(
                  '\\\\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),'+
                  '\\\\s*(?:'+monthNames+')\\\\s+\\\\d{1,2},\\\\s+\\\\d{4}\\\\b','i');
                const date=(raw.match(datePattern)||[])[0];
                const nav=/^(next|previous|done\\.?\\s*)$/i.test(raw);
                if (date || nav) {
                  const matches=[...document.querySelectorAll('button,[role="button"]')].filter(candidate=>{
                    const guard=c.guard(candidate);
                    if (!guard) return false;
                    const candidateName=String(guard[2]||'');
                    if (date) return candidateName.toLowerCase().includes(date.toLowerCase());
                    if (!point(candidate)) return false;
                    const scope=String(guard[guard.length-1]||'');
                    const monthPattern=new RegExp(
                      '\\\\b(?:'+monthNames+')(?:\\\\s+\\\\d{4})?\\\\b','gi');
                    const months=new Set((scope.match(monthPattern)||[])
                      .map(value=>value.split(/\\s+/)[0].toLowerCase()));
                    return candidateName.trim().replace(/[.\\s]+$/,'').toLowerCase()===
                      raw.replace(/[.\\s]+$/,'').toLowerCase() &&
                      (scope.toLowerCase().includes('underlined prices indicate cheapest') ||
                       (months.size>=2 && scope.toLowerCase().includes('done')));
                  });
                  calendarDebug={
                    raw,date,nav,matchCount:matches.length,
                    matchNames:matches.map(candidate=>String(c.guard(candidate)?.[2]||'')),
                  };
                  if (matches.length===1) {
                    e=matches[0];
                    position=point(e);
                    if (!position && date) {
                      e.scrollIntoView({block:'center',inline:'center'});
                      position=point(e);
                    }
                  }
                }
              }
              if (!position) return calendarDebug ? {calendarDebug} : null;
              if (action.kind==='select') {
                if (e.tagName!=='SELECT' || ![...e.options].some(o=>o.value===action.value &&
                    !o.disabled && !o.closest('optgroup[disabled]'))) return null;
                e.value=action.value;
                e.dispatchEvent(new Event('input',{bubbles:true}));
                e.dispatchEvent(new Event('change',{bubbles:true}));
              }
              if (!c.ids.has(e)) c.ids.set(e,c.next++);
              const node=c.ids.get(e); c.nodes.set(node,e);
              return {...position,node};
            })(""" + json.dumps(action) + ")")
            if target and target.get("calendarDebug"):
                target = None
            if target is None:
                if kind == "select":
                    raise RuntimeError("Dropdown execution was not confirmed; inspect before retrying.")
                raise StalePage("Target changed or is covered. Observe again.")
            if kind != "select":
                x, y = target["x"], target["y"]
                action["node"] = target["node"]
                for event in ("mousePressed", "mouseReleased"):
                    call("Input.dispatchMouseEvent", type=event, x=x, y=y, button="left", clickCount=1)
                if kind == "fill":
                    call(
                        "Input.dispatchKeyEvent",
                        type="keyDown",
                        key="a",
                        code="KeyA",
                        modifiers=4 if sys.platform == "darwin" else 2,
                        commands=["selectAll"],
                    )
                    call(
                        "Input.dispatchKeyEvent",
                        type="keyUp",
                        key="a",
                        code="KeyA",
                        modifiers=4 if sys.platform == "darwin" else 2,
                    )
                    call("Input.insertText", text=request["text"])
        return {"executed": action["id"]}

    info = evaluate(READ_STATE)
    if info is None:
        raise StalePage("Document is navigating")
    info["fingerprint"] = fingerprint(info)
    if request.get("screenshot", True):
        info["screenshot"] = call("Page.captureScreenshot", format="jpeg", quality=72)["data"]
    return info
