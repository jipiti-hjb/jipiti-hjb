import { useEffect, useMemo, useState } from 'react';
import { ApiError, fetchCase, submitSignOff } from '../api/client';
import type { CaseContext, QualityAssessment, SignOffRequest } from '../api/types';
import { CaseHeader } from '../components/CaseHeader';
import { DocumentStream } from '../components/DocumentStream';
import { FindingRail } from '../components/FindingRail';
import { SignOffDialog } from '../components/SignOffDialog';
import { ErrorState, LoadingState } from '../components/StatusStates';
import { compareDocuments, findDateAnchor } from '../domain/dates';
import { gradeLabel, statusLabel } from '../domain/labels';
import {
  initialReviewDrafts,
  isReviewComplete,
  orderFindingsByDocument,
  unresolvedYellowFindings,
  type ReviewDraft,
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

function scrollToRailCard(findingId: string) {
  window.requestAnimationFrame(() => {
    const card = document.getElementById(`finding-card-${findingId}`);
    if (!card) return;
    const behavior =
      Math.abs(card.getBoundingClientRect().top) > window.innerHeight * 2
        ? 'auto'
        : scrollBehavior();
    card.scrollIntoView({ behavior, block: 'center' });
  });
}

function focusRailCard(findingId: string) {
  window.requestAnimationFrame(() => {
    document
      .querySelector<HTMLButtonElement>(
        `#finding-card-${findingId} .finding-card__summary`,
      )
      ?.focus({ preventScroll: true });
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
        const orderedFindings = orderFindingsByDocument(
          response.assessment.findings,
          orderedDocuments,
        );
        const reviewFindings = orderedFindings.filter(
          (finding) => finding.kind !== 'context',
        );
        const unresolved = unresolvedYellowFindings(reviewFindings, initialReviews);
        const firstFinding = unresolved[0] ?? reviewFindings[0];
        setData(response);
        setReviews(initialReviews);
        setActiveFindingId(firstFinding?.finding_id ?? null);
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
  const activeId =
    activeFindingId &&
    reviewFindings.some((finding) => finding.finding_id === activeFindingId)
      ? activeFindingId
      : null;

  function selectFinding(findingId: string) {
    setActiveFindingId(findingId);
    scrollToRailCard(findingId);
    if (!isNarrowScreen()) scrollToEvidence(findingId);
  }

  function toggleFinding(findingId: string) {
    setActiveFindingId((current) => (current === findingId ? null : findingId));
  }

  function openFinding(findingId: string) {
    setActiveFindingId(findingId);
    scrollToRailCard(findingId);
    focusRailCard(findingId);
  }

  function scrollToEvidence(findingId: string) {
    window.requestAnimationFrame(() => {
      const target = document.querySelector<HTMLElement>(
        `[data-finding-ids~="${findingId}"]`,
      );
      if (target) {
        const behavior =
          Math.abs(target.getBoundingClientRect().top) > window.innerHeight * 2
            ? 'auto'
            : scrollBehavior();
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

  function changeReview(findingId: string, draft: ReviewDraft) {
    setReviews((current) => ({ ...current, [findingId]: draft }));
  }

  function commitReview(findingId: string, draft: ReviewDraft) {
    const nextReviews = { ...reviews, [findingId]: draft };
    setReviews(nextReviews);
    if (!isReviewComplete(draft)) return;

    const next = unresolvedYellowFindings(reviewFindings, nextReviews)[0];
    if (!next) return;
    setActiveFindingId(next.finding_id);
    scrollToRailCard(next.finding_id);
    focusRailCard(next.finding_id);
    if (!isNarrowScreen()) scrollToEvidence(next.finding_id);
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
        <CaseTopBar assessment={assessment} />
        <main className="case-workspace">
          <div className="case-canvas">
            <article className="case-page case-cover">
              <CaseHeader context={context} anchor={anchor} />
            </article>
            <DocumentStream
              documents={documents}
              findings={reviewFindings}
              anchor={anchor}
              activeFindingIds={activeId ? [activeId] : []}
              reviews={reviews}
              onOpenFinding={openFinding}
            />
          </div>

          <FindingRail
            findings={reviewFindings}
            anchor={anchor}
            reviews={reviews}
            activeFindingId={activeId}
            owned={owned}
            missingInformation={assessment.missing_information}
            onSelectFinding={selectFinding}
            onToggleFinding={toggleFinding}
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

function CaseTopBar({ assessment }: { assessment: QualityAssessment }) {
  const prefix = assessment.status === 'preliminary' ? 'Návrh' : statusLabel(assessment.status);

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
          <p className="case-topbar__grade">
            <span>{prefix}</span>
            <strong>{gradeLabel(assessment.grade)}</strong>
          </p>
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
            Zjištění
          </button>
        </div>
      </div>
    </header>
  );
}
