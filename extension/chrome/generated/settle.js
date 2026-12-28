(context => new Promise(resolve => {
                      const action=context.action;
                      const calendar=context.calendar;
                      const option=context.option;
                      const field=window.__jevFast?.nodes.get(action.node);
                      const autocomplete=action.kind==='fill' && field?.getAttribute('role')==='combobox';
                      const calendarClick=!!calendar;
                      const optionClick=!!option;
                      const effectClick=calendarClick||optionClick;
                      const datePattern=new RegExp(
                        '\\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),'+
                        '\\s*(?:January|February|March|April|May|June|July|August|'+
                        'September|October|November|December)\\s+\\d{1,2},\\s+\\d{4}\\b','i');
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
                          .split(/\s+/).filter(Boolean);
                        const roots=ids.length ? ids.map(id=>document.getElementById(id)).filter(Boolean) : [document];
                        const options=roots.flatMap(root=>[...root.querySelectorAll('[role="option"]')]);
                        let effect=null;
                        if (calendar?.kind==='navigate') {
                          const dates=visibleDates();
                          const changed=JSON.stringify(dates)!==JSON.stringify(calendar.before_dates||[]);
                          if (changed && dates.length) effect=`layout:${JSON.stringify(dateLayout())}`;
                        } else if (calendar?.kind==='select_date') {
                          const requested=String(calendar.date||'').toLowerCase();
                          const requestedWithoutWeekday=requested.replace(/^[^,]+,\s*/, '');
                          const confirmed=buttonLabels().some(label=>
                            /^done(?:\.|\s|$)/i.test(label) &&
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
                    }))