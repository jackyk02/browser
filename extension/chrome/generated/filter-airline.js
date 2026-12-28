(action=>{
                  const element=window.__jevFast?.nodes.get(action.node);
                  if (!element?.isConnected || element.type!=='checkbox') return false;
                  if (!element.checked) element.click();
                  return element.checked;
                })