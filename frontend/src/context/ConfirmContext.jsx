import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

const ConfirmContext = createContext(null);

/** Replaces window.confirm with a dialog that matches the admin. Usage:
 *    const confirm = useConfirm();
 *    if (!(await confirm({ title: "Delete product?", message: "...", confirmLabel: "Delete", danger: true }))) return; */
export function ConfirmProvider({ children }) {
  const [dialog, setDialog] = useState(null);
  const cancelRef = useRef(null);
  const returnFocus = useRef(null);

  const confirm = useCallback((options) => new Promise((resolve) => {
    returnFocus.current = document.activeElement;
    setDialog({ ...options, resolve });
  }), []);

  const close = useCallback((answer) => {
    setDialog((current) => {
      if (current) current.resolve(answer);
      return null;
    });
    if (returnFocus.current && typeof returnFocus.current.focus === "function") returnFocus.current.focus();
  }, []);

  useEffect(() => {
    if (!dialog) return undefined;
    cancelRef.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") close(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [dialog, close]);

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {dialog && (
        <div className="overlay" onClick={() => close(false)}>
          <div className="modal confirm-dialog" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title" aria-describedby="confirm-msg"
            onClick={(e) => e.stopPropagation()}>
            <div className="modal-head"><h3 id="confirm-title" style={{ margin: 0, fontSize: 18 }}>{dialog.title || "Are you sure?"}</h3></div>
            <div className="modal-body">
              <p id="confirm-msg" style={{ marginTop: 0 }}>{dialog.message}</p>
              <div className="form-actions">
                <button type="button" ref={cancelRef} className="btn btn-outline" onClick={() => close(false)}>{dialog.cancelLabel || "Cancel"}</button>
                <button type="button" className={`btn ${dialog.danger ? "btn-danger" : "btn-primary"}`} onClick={() => close(true)}>{dialog.confirmLabel || "Confirm"}</button>
              </div>
            </div>
          </div>
        </div>
      )}
    </ConfirmContext.Provider>
  );
}

export function useConfirm() {
  const confirm = useContext(ConfirmContext);
  // Outside the admin layout (for example in a test) fall back to the browser's own dialog.
  return confirm || (async (options) => window.confirm(options.message));
}
