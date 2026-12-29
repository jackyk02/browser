(action=>{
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
            })