((requestedPrice, requestedDepartureBefore) => {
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
            })