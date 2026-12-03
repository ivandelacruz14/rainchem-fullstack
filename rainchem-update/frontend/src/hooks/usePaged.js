import { useEffect, useMemo, useState } from "react";

export const PAGE_SIZE = 10;

/** Newest first. Uses the date when the rows have one, otherwise the id (a higher id was added later). */
export function newestFirst(items, dateKey, idKey = "id") {
  const list = Array.isArray(items) ? [...items] : [];
  const stamp = (row) => {
    const value = dateKey ? row?.[dateKey] : null;
    const time = value ? Date.parse(value) : NaN;
    return Number.isNaN(time) ? null : time;
  };
  return list.sort((a, b) => {
    const ta = stamp(a);
    const tb = stamp(b);
    if (ta !== null && tb !== null && ta !== tb) return tb - ta;
    const ia = Number(a?.[idKey]);
    const ib = Number(b?.[idKey]);
    if (!Number.isNaN(ia) && !Number.isNaN(ib) && ia !== ib) return ib - ia;
    return 0;
  });
}

/** Shows a long list ten rows at a time. Goes back to page 1 when the list is replaced by a different one
 *  (a new search, filter or tab), and stays on the current page when a row is edited or removed. */
export default function usePaged(items, { size = PAGE_SIZE, resetKey = "" } = {}) {
  const list = Array.isArray(items) ? items : [];
  const [page, setPage] = useState(1);
  const total = list.length;
  const pages = Math.max(1, Math.ceil(total / size));

  useEffect(() => { setPage(1); }, [resetKey]);
  useEffect(() => { if (page > pages) setPage(pages); }, [page, pages]);

  const rows = useMemo(() => list.slice((page - 1) * size, page * size), [list, page, size]);
  return { rows, page, pages, total, setPage, size };
}
