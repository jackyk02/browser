(() => {
                  const dialog=[...document.querySelectorAll('[role="dialog"]')]
                    .find(candidate=>/^Airlines\b/.test(candidate.innerText.trim()));
                  const control=dialog?.querySelector(
                    'button[role="switch"][aria-label="Select all airlines"]');
                  if (!control) return false;
                  if (control.getAttribute('aria-checked')==='true') control.click();
                  return true;
                })()