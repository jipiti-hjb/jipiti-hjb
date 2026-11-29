import { useEffect, useMemo, useState } from 'react';
import { ApiError, fetchCase, submitSignOff } from '../api/client';
import type { CaseContext, QualityAssessment, SignOffRequest } from '../api/types';
import { CaseHeader } from '../components/CaseHeader';
import { DocumentStream } from '../components/DocumentStream';
import { FindingRail } from '../components/FindingRail';
import { SignOffDialog } from '../components/SignOffDialog';
import { ErrorState, LoadingState } from '../components/StatusStates';
import { compareDocuments, findDateAnchor } from '../domain/dates';
import { gradeLabel } from '../domain/labels';
import {
  eventForFinding,
  groupFindingsIntoEvents,
  initialReviewDrafts,
  isReviewComplete,
  orderFindingsByDocument,
  reviewState,
  unresolvedEvents,
  type ReviewDraft,
  type ReviewState,
} from '../domain/review';
import { AppLink } from '../router';

interface CaseData {
  assessment: QualityAssessment;
  context: CaseContext;
}

function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Server neodpověděl. Zkuste to znovu.';
}

function scrollBehavior(): ScrollBehavior {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
}

function focusRailCard(eventId: string) {
  window.requestAnimationFrame(() => {
    document
      .querySelector<HTMLButtonElement>(`#finding-card-${eventId} .finding-card__summary`)
      ?.focus({ preventScroll: true });
  });
}

function revealRailFinding(findingId: string) {
  window.requestAnimationFrame(() => {
    document
      .querySelector<HTMLElement>(`[data-finding-id="${findingId}"]`)
      ?.scrollIntoView({ block: 'nearest', behavior: scrollBehavior() });
  });
}

function isNarrowScreen(): boolean {
  return window.matchMedia('(max-width: 960px)').matches;
}

export function CasePage({ caseId }: { caseId: string }) {
  const [data, setData] = useState<CaseData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const [reviews, setReviews] = useState<Record<string, ReviewDraft>>({});
  const [activeEventId, setActiveEventId] = useState<string | null>(null);
  const [activeFindingId, setActiveFindingId] = useState<string | null>(null);
  const [signOffOpen, setSignOffOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [signOffError, setSignOffError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    fetchCase(caseId, controller.signal)
      .then((response) => {
        const initialReviews = initialReviewDrafts(response.assessment);
        const orderedDocuments = [...response.context.documents].sort(compareDocuments);
        const events = groupFindingsIntoEvents(
          response.assessment.findings,
          response.assessment.events,
          orderedDocuments,
        );
        const unresolved = unresolvedEvents(events, initialReviews);
        const firstEvent = unresolved[0] ?? events[0];
        setData(response);
        setReviews(initialReviews);
        setActiveEventId(firstEvent?.event_id ?? null);
        setError(null);
        setSignOffError(null);
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(errorText(reason));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [caseId, reload]);

  const anchor = useMemo(
    () => (data ? findDateAnchor(data.context.documents) : null),
    [data],
  );
  const documents = useMemo(
    () => (data ? [...data.context.documents].sort(compareDocuments) : []),
    [data],
  );
  const findings = useMemo(
    () => (data ? orderFindingsByDocument(data.assessment.findings, documents) : []),
    [data, documents],
  );
  const reviewFindings = useMemo(
    () => findings.filter((finding) => finding.kind !== 'context'),
    [findings],
  );
  const events = useMemo(
    () =>
      data
        ? groupFindingsIntoEvents(
            data.assessment.findings,
            data.assessment.events,
            documents,
          )
        : [],
    [data, documents],
  );
  const activeEvent =
    events.find((event) => event.event_id === activeEventId) ?? null;
  const findingStates = useMemo(() => {
    const states = new Map<string, ReviewState>();
    for (const event of events) {
      const state = reviewState(event, reviews[event.event_id]);
      for (const findingId of event.finding_ids) states.set(findingId, state);
    }
    return states;
  }, [events, reviews]);

  function selectEvent(eventId: string) {
    setActiveEventId(eventId);
    setActiveFindingId(null);
    const event = events.find((item) => item.event_id === eventId);
    if (!isNarrowScreen() && event?.finding_ids[0]) {
      scrollToEvidence(event.finding_ids[0]);
    }
  }

  function toggleEvent(eventId: string) {
    setActiveEventId((current) => (current === eventId ? null : eventId));
    setActiveFindingId(null);
  }

  function openFinding(findingId: string) {
    const event = eventForFinding(events, findingId);
    if (!event) return;
    setActiveEventId(event.event_id);
    setActiveFindingId(findingId);
    revealRailFinding(findingId);
    focusRailCard(event.event_id);
    if (!isNarrowScreen()) scrollToEvidence(findingId);
  }

  function selectFinding(findingId: string) {
    const event = eventForFinding(events, findingId);
    if (!event) return;
    setActiveEventId(event.event_id);
    setActiveFindingId(findingId);
    if (!isNarrowScreen()) scrollToEvidence(findingId);
  }

  function scrollToEvidence(findingId: string) {
    window.requestAnimationFrame(() => {
      const target = document.querySelector<HTMLElement>(
        `[data-finding-ids~="${findingId}"]`,
      );
      if (target) {
        const topbar = document.querySelector('.case-topbar');
        const top = topbar?.getBoundingClientRect().bottom ?? 0;
        const rect = target.getBoundingClientRect();
        if (rect.top >= top && rect.bottom <= window.innerHeight) return;
        const behavior =
          Math.abs(rect.top) > window.innerHeight * 2 ? 'auto' : scrollBehavior();
        target.scrollIntoView({ behavior, block: 'center' });
        return;
      }
      const finding = reviewFindings.find((item) => item.finding_id === findingId);
      const documentId = finding?.evidence[0]?.doc_id;
      if (documentId) {
        document
          .getElementById(`doc-${documentId}`)
          ?.scrollIntoView({ behavior: 'auto', block: 'start' });
      }
    });
  }

  function changeReview(eventId: string, draft: ReviewDraft) {
    setReviews((current) => ({ ...current, [eventId]: draft }));
  }

  function commitReview(eventId: string, draft: ReviewDraft) {
    const nextReviews = { ...reviews, [eventId]: draft };
    setReviews(nextReviews);
    if (!isReviewComplete(draft)) return;

    const next = unresolvedEvents(events, nextReviews)[0];
    if (!next) return;
    setActiveEventId(next.event_id);
    setActiveFindingId(next.finding_ids[0] ?? null);
    if (next.finding_ids[0]) revealRailFinding(next.finding_ids[0]);
    focusRailCard(next.event_id);
    if (!isNarrowScreen() && next.finding_ids[0]) scrollToEvidence(next.finding_ids[0]);
  }

  async function handleSignOff(payload: SignOffRequest) {
    setSubmitting(true);
    setSignOffError(null);
    try {
      const updated = await submitSignOff(caseId, payload);
      setData((current) => (current ? { ...current, assessment: updated } : current));
      setReviews(initialReviewDrafts(updated));
      setSignOffOpen(false);
    } catch (reason: unknown) {
      setSignOffError(errorText(reason));
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) {
    return (
      <main className="app-main">
        <LoadingState label="Načítám případ…" />
      </main>
    );
  }

  if (error || !data) {
    return (
      <main className="app-main">
        <ErrorState
          message={error ?? 'Případ nebyl nalezen.'}
          onRetry={() => setReload((value) => value + 1)}
        />
      </main>
    );
  }

  const { assessment, context } = data;
  const owned = assessment.status !== 'preliminary';

  return (
    <>
      <div className="case-scale">
        <CaseTopBar />
        <main className="case-workspace">
          <div className="case-canvas">
            <article className="case-page case-cover">
              <CaseHeader context={context} anchor={anchor} />
            </article>
            <DocumentStream
              documents={documents}
              findings={reviewFindings}
              anchor={anchor}
              activeFindingIds={activeEvent?.finding_ids ?? []}
              findingStates={findingStates}
              onOpenFinding={openFinding}
            />
          </div>

          <FindingRail
            events={events}
            anchor={anchor}
            reviews={reviews}
            activeEventId={activeEvent?.event_id ?? null}
            activeFindingId={activeFindingId}
            grade={gradeLabel(assessment.grade)}
            candidates={assessment.candidate_set}
            owned={owned}
            onSelectEvent={selectEvent}
            onToggleEvent={toggleEvent}
            onSelectFinding={selectFinding}
            onChangeDraft={changeReview}
            onCommit={commitReview}
            onSignOff={() => {
              setSignOffError(null);
              setSignOffOpen(true);
            }}
          />
        </main>
      </div>

      <SignOffDialog
        open={signOffOpen}
        assessment={assessment}
        events={events}
        reviews={reviews}
        submitting={submitting}
        error={signOffError}
        onSubmit={handleSignOff}
        onClose={() => {
          if (!submitting) {
            setSignOffOpen(false);
            setSignOffError(null);
          }
        }}
      />
    </>
  );
}

function CaseTopBar() {
  return (
    <header className="case-topbar">
      <div className="case-topbar__inner">
        <AppLink href="/" className="case-topbar__back">
          <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
            <path
              d="M10 3L5 8l5 5"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          Moje případy
        </AppLink>
        <div className="case-topbar__actions">
          <button
            type="button"
            className="case-topbar__findings"
            onClick={() => {
              const rail = document.getElementById('findings-rail');
              if (!rail) return;
              rail.scrollIntoView({ behavior: 'auto', block: 'start' });
              const target =
                rail.querySelector<HTMLButtonElement>(
                  '.finding-card--active .finding-card__summary',
                ) ?? rail.querySelector<HTMLButtonElement>('.finding-card__summary');
              target?.focus();
            }}
          >
            Návrhy
          </button>
        </div>
      </div>
    </header>
  );
}
