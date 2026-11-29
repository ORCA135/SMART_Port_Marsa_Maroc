import { useState, type FormEvent } from "react";
import { useAccess, verifyOperatorToken } from "../../hooks/useAccess";
import { canSendToken } from "../../services/apiClient";
import { useAccessStore } from "../../store/accessStore";
import { Icon } from "../common/Icon";
import { ErrorBanner, Field, Modal, Spinner, btn, inputCls } from "../common/ui";

/**
 * Operator sign-in, shown only when the deployment protects writes. The token is checked with
 * GET /auth/session, then kept in memory only (accessStore). It is never written to storage,
 * the URL or the console. "Sign out" (or reloading the page) forgets it.
 */
export function OperatorAccess() {
  const access = useAccess();
  const token = useAccessStore((s) => s.token);
  const setToken = useAccessStore((s) => s.setToken);
  const [open, setOpen] = useState(false);

  if (!access.write_protection) return null;
  if (token) {
    return (
      <span className="inline-flex items-center gap-1.5">
        <span className="inline-flex items-center gap-1 rounded-md bg-accent-600 px-2 py-0.5 text-xs font-semibold text-white">
          <Icon name="lock" className="h-3.5 w-3.5" strokeWidth={2} />
          Operator
        </span>
        <button type="button" className="rounded-md px-1.5 py-0.5 text-xs font-medium text-navy-800 hover:bg-navy-50"
                onClick={() => setToken(null)}>
          Sign out
        </button>
      </span>
    );
  }
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} title="The public site is read-only. Operators sign in to change data."
              className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-0.5 text-xs font-medium text-navy-800 hover:border-navy-300 hover:bg-navy-50">
        <Icon name="lock" className="h-3.5 w-3.5" />
        <span className="hidden md:inline">Read-only ·</span>
        <span className="sr-only sm:not-sr-only">Operator sign-in</span>
      </button>
      {open && <SignInDialog onClose={() => setOpen(false)} onSignedIn={(t) => { setToken(t); setOpen(false); }} />}
    </>
  );
}

function SignInDialog({ onClose, onSignedIn }: { onClose: () => void; onSignedIn: (token: string) => void }) {
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const secure = canSendToken();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const candidate = value.trim();
    if (!candidate) return;
    setBusy(true);
    setError(null);
    try {
      const session = await verifyOperatorToken(candidate);
      if (session.authenticated) onSignedIn(candidate);
      else setError(new Error("The server did not accept the token."));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
      setValue("");
    }
  };

  return (
    <Modal title="Operator sign-in" onClose={onClose}>
      <form onSubmit={(e) => void submit(e)} className="space-y-4" autoComplete="off">
        <p className="text-sm text-ink">
          The public site is read-only. Generating data, running simulations and planning, training models
          and deleting records require the operator token configured on the server.
        </p>
        <Field label="Operator token" htmlFor="operator-token"
               hint="Kept in this tab's memory only: never stored, and forgotten on sign-out or reload.">
          <input id="operator-token" type="password" className={inputCls} value={value} autoComplete="off"
                 spellCheck={false} onChange={(e) => setValue(e.target.value)} disabled={!secure} />
        </Field>
        {!secure && (
          <ErrorBanner error={new Error("This page talks to the API over plain HTTP: the token would travel unencrypted, so sign-in is disabled.")}
                       title="Sign-in needs HTTPS" />
        )}
        <ErrorBanner error={error} title="Sign-in refused" />
        <div className="flex justify-end gap-2">
          <button type="button" className={btn.secondary} onClick={onClose}>Cancel</button>
          <button type="submit" className={btn.primary} disabled={busy || !secure || !value.trim()}>
            {busy && <Spinner />} Sign in
          </button>
        </div>
      </form>
    </Modal>
  );
}
