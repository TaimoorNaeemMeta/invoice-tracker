// Small pieces shared by the pages: the red error line, the pager and a
// hook that loads data and reloads it after a change.

import { useEffect, useState } from "react";

import { errorMessage } from "./api";

// An error in red (SPEC.md section 11). Shows nothing when there is none.
export function ErrorText({ message }: { message: string }) {
  if (!message) {
    return null;
  }
  return (
    <p className="error" role="alert">
      {message}
    </p>
  );
}

// "Previous  Page 2 of 3  Next" under every list.
export function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (page: number) => void }) {
  const last = Math.max(pages, 1);
  return (
    <div className="pager">
      <button type="button" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Previous
      </button>
      <span>
        Page {page} of {last}
      </span>
      <button type="button" disabled={page >= last} onClick={() => onPage(page + 1)}>
        Next
      </button>
    </div>
  );
}

// Run load() whenever key changes or reload() is called. An answer that
// arrives after a newer request has started is ignored, so typing in a
// search box can't show the results of an older search.
export function useLoad<T>(load: () => Promise<T>, key: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let current = true;
    setError("");
    load()
      .then((result) => {
        if (current) setData(result);
      })
      .catch((err) => {
        if (current) setError(errorMessage(err));
      });
    return () => {
      current = false;
    };
    // load is a new function on every render; key says when to reload.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, version]);

  return { data, error, reload: () => setVersion((v) => v + 1) };
}

// "2026-12-08T14:03:11Z" -> the reader's local date and time.
export function dateTime(iso: string): string {
  return new Date(iso).toLocaleString();
}
