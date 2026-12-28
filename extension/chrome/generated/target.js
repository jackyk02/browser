(action => {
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
                  '\\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),'+
                  '\\s*(?:'+monthNames+')\\s+\\d{1,2},\\s+\\d{4}\\b','i');
                const date=(raw.match(datePattern)||[])[0];
                const nav=/^(next|previous|done\.?\s*)$/i.test(raw);
                if (date || nav) {
                  const matches=[...document.querySelectorAll('button,[role="button"]')].filter(candidate=>{
                    const guard=c.guard(candidate);
                    if (!guard) return false;
                    const candidateName=String(guard[2]||'');
                    if (date) return candidateName.toLowerCase().includes(date.toLowerCase());
                    if (!point(candidate)) return false;
                    const scope=String(guard[guard.length-1]||'');
                    const monthPattern=new RegExp(
                      '\\b(?:'+monthNames+')(?:\\s+\\d{4})?\\b','gi');
                    const months=new Set((scope.match(monthPattern)||[])
                      .map(value=>value.split(/\s+/)[0].toLowerCase()));
                    return candidateName.trim().replace(/[.\s]+$/,'').toLowerCase()===
                      raw.replace(/[.\s]+$/,'').toLowerCase() &&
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
            })