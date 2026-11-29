import { useEffect, useMemo, useRef, useState, type MouseEvent } from 'react';
import { ApiError, fetchCaseList } from '../api/client';
import type { AssessmentStatus, CaseSummary } from '../api/types';
import { gradeLabel, statusLabel } from '../domain/labels';
import {
  sortCases,
  type SortDirection,
  type WorklistSortKey,
} from '../domain/worklist';
import { AppLink, navigate } from '../router';
import { EmptyState, ErrorState, LoadingState } from '../components/StatusStates';

type StatusFilter = 'all' | AssessmentStatus;

const STATUS_OPTIONS: Array<{ value: StatusFilter; label: string }> = [
  { value: 'all', label: 'Vše' },
  { value: 'preliminary', label: 'Ke kontrole' },
  { value: 'final', label: 'Převzaté' },
  { value: 'amended', label: 'Upravené' },
];

interface SortState {
  key: WorklistSortKey;
  direction: SortDirection;
}

const SORT_LABELS: Record<WorklistSortKey, string> = {
  case_id: 'Případ',
  status: 'Stav',
  grade: 'Klasifikace',
  open_review_count: 'K rozhodnutí',
};

function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Server neodpověděl. Zkuste to znovu.';
}

function reviewText(count: number): string {
  if (count === 0) return '0';
  if (count === 1) return '1 k rozhodnutí';
  return `${count} k rozhodnutí`;
}

function SortHeader({
  label,
  sortKey,
  sort,
  onSort,
}: {
  label: string;
  sortKey: WorklistSortKey;
  sort: SortState;
  onSort: (key: WorklistSortKey) => void;
}) {
  const active = sort.key === sortKey;
  return (
    <th scope="col" aria-sort={active ? sort.direction : undefined}>
      <button type="button" className="worklist-sort" onClick={() => onSort(sortKey)}>
        {label}
        <span className="worklist-sort__icon" aria-hidden="true" />
      </button>
    </th>
  );
}

function StatusSelect({
  value,
  onChange,
}: {
  value: StatusFilter;
  onChange: (value: StatusFilter) => void;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const selectedLabel = STATUS_OPTIONS.find((option) => option.value === value)?.label ?? 'Vše';

  useEffect(() => {
    if (!open) return;

    function closeOnOutsidePointer(event: PointerEvent) {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    }

    document.addEventListener('pointerdown', closeOnOutsidePointer);
    return () => document.removeEventListener('pointerdown', closeOnOutsidePointer);
  }, [open]);

  function focusOption(direction: 1 | -1) {
    const options = Array.from(
      rootRef.current?.querySelectorAll<HTMLElement>('[role="option"]') ?? [],
    );
    if (options.length === 0) return;
    const current = options.indexOf(document.activeElement as HTMLElement);
    const next =
      current < 0
        ? direction === 1
          ? 0
          : options.length - 1
        : (current + direction + options.length) % options.length;
    options[next]?.focus();
  }

  function choose(next: StatusFilter) {
    onChange(next);
    setOpen(false);
    window.requestAnimationFrame(() => triggerRef.current?.focus());
  }

  return (
    <div
      ref={rootRef}
      className="status-select"
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          event.preventDefault();
          setOpen(false);
          triggerRef.current?.focus();
        }
      }}
    >
      <button
        ref={triggerRef}
        id="case-status"
        type="button"
        className="status-select__trigger"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls="case-status-menu"
        aria-labelledby="case-status-label case-status-value"
        onClick={() => setOpen((current) => !current)}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown') {
            event.preventDefault();
            setOpen(true);
            window.requestAnimationFrame(() => focusOption(1));
          }
        }}
      >
        <span id="case-status-value">{selectedLabel}</span>
        <svg
          className={`status-select__chevron${open ? ' is-open' : ''}`}
          viewBox="0 0 16 16"
          width="16"
          height="16"
          aria-hidden="true"
        >
          <path
            d="M4 6l4 4 4-4"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </button>

      {open ? (
        <ul
          id="case-status-menu"
          className="status-select__menu"
          role="listbox"
          aria-labelledby="case-status-label"
        >
          {STATUS_OPTIONS.map((option) => (
            <li
              key={option.value}
              role="option"
              tabIndex={0}
              aria-selected={option.value === value}
              className="status-select__option"
              onClick={() => choose(option.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault();
                  choose(option.value);
                }
                if (event.key === 'ArrowDown') {
                  event.preventDefault();
                  focusOption(1);
                }
                if (event.key === 'ArrowUp') {
                  event.preventDefault();
                  focusOption(-1);
                }
              }}
            >
              {option.label}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function DashboardPage() {
  const [items, setItems] = useState<CaseSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState<StatusFilter>('all');
  const [sort, setSort] = useState<SortState>({ key: 'status', direction: 'ascending' });
  const [sortAnnouncement, setSortAnnouncement] = useState('');
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    fetchCaseList(controller.signal)
      .then((response) => {
        setItems(response.items);
        setError(null);
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(errorText(reason));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [reload]);

  const visibleItems = useMemo(() => {
    const normalized = query.trim().toLowerCase();
    const filtered = items
      .filter((item) => status === 'all' || item.status === status)
      .filter((item) => !normalized || item.case_id.toLowerCase().includes(normalized));
    return sortCases(filtered, sort.key, sort.direction);
  }, [items, query, status, sort]);

  function changeSort(key: WorklistSortKey) {
    const direction: SortDirection =
      sort.key === key && sort.direction === 'ascending' ? 'descending' : 'ascending';
    setSort({ key, direction });
    setSortAnnouncement(
      `Seřazeno podle sloupce ${SORT_LABELS[key].toLocaleLowerCase('cs-CZ')}, ${
        direction === 'ascending' ? 'vzestupně' : 'sestupně'
      }.`,
    );
  }

  function openCase(event: MouseEvent<HTMLTableRowElement>, caseId: string) {
    if (
      event.defaultPrevented ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey
    ) {
      return;
    }
    navigate(`/cases/${caseId}`);
  }

  return (
    <main className="app-main">
      <div className="worklist-header">
        <h1 id="worklist-title">Moje případy</h1>
        <div className="worklist-tools">
          <div className="field">
            <label htmlFor="case-search">Hledat</label>
            <input
              id="case-search"
              type="search"
              placeholder="SYN-0010"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </div>
          <div className="field">
            <label id="case-status-label" htmlFor="case-status">
              Stav
            </label>
            <StatusSelect value={status} onChange={setStatus} />
          </div>
        </div>
      </div>

      {loading ? <LoadingState label="Načítám případy…" /> : null}
      {!loading && error ? (
        <ErrorState message={error} onRetry={() => setReload((value) => value + 1)} />
      ) : null}
      {!loading && !error && items.length === 0 ? (
        <EmptyState>Zatím tu nejsou žádné případy.</EmptyState>
      ) : null}
      {!loading && !error && items.length > 0 && visibleItems.length === 0 ? (
        <div className="state">
          <p>Žádný případ neodpovídá filtru.</p>
          <button
            type="button"
            className="button button--secondary"
            onClick={() => {
              setQuery('');
              setStatus('all');
            }}
          >
            Zrušit filtr
          </button>
        </div>
      ) : null}

      {!loading && !error && visibleItems.length > 0 ? (
        <div
          className="worklist-scroll"
          role="region"
          aria-labelledby="worklist-title"
          tabIndex={0}
        >
          <table className="worklist">
            <caption className="sr-only">Moje případy</caption>
            <thead>
              <tr>
                <SortHeader
                  label="Případ"
                  sortKey="case_id"
                  sort={sort}
                  onSort={changeSort}
                />
                <SortHeader label="Stav" sortKey="status" sort={sort} onSort={changeSort} />
                <SortHeader
                  label="Klasifikace"
                  sortKey="grade"
                  sort={sort}
                  onSort={changeSort}
                />
                <SortHeader
                  label="K rozhodnutí"
                  sortKey="open_review_count"
                  sort={sort}
                  onSort={changeSort}
                />
              </tr>
            </thead>
            <tbody>
              {visibleItems.map((item) => (
                <tr
                  key={item.case_id}
                  className="worklist-row"
                  onClick={(event) => openCase(event, item.case_id)}
                >
                  <td>
                    <AppLink href={`/cases/${item.case_id}`} className="case-link">
                      {item.case_id}
                    </AppLink>
                  </td>
                  <td>
                    <span className={`worklist-status worklist-status--${item.status}`}>
                      {statusLabel(item.status)}
                    </span>
                  </td>
                  <td>
                    <span className="grade-text">{gradeLabel(item.grade)}</span>
                    {item.candidate_set.length > 1 ? (
                      <span className="muted"> ({item.candidate_set.join(' / ')})</span>
                    ) : null}
                  </td>
                  <td>{reviewText(item.open_review_count)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      <p className="sr-only" role="status">
        {sortAnnouncement}
      </p>
    </main>
  );
}
