import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { buildSignOffRequest } from './api/adapter';
import { fetchCase, resolveInitialCaseId, submitClinicianSignOff } from './api/client';
import { AiReviewPanel } from './components/AiReviewPanel';
import { CaseCheckBanner } from './components/CaseCheckBanner';
import { CaseHeader } from './components/CaseHeader';
import { ClosedScreen } from './components/ClosedScreen';
import { DocumentTile } from './components/DocumentTile';
import { FloatingGateBar } from './components/FloatingGateBar';
import type { DocumentUiState } from './components/MarginCard';
import { ReportCard } from './components/ReportCard';
import { SignOffDialog } from './components/SignOffDialog';
import { EmptyCaseState, ErrorState, LoadingState } from './components/StatusStates';
import {
  computeOverallGradeAndCci,
  getDocumentGrade,
  isDocumentResolved,
  isDocumentUnresolved,
} from './domain/scoring';
import type {
  AssessmentStatus,
  Case,
  CaseLevelCheck,
  ClavienDindoGrade,
  ClinicalDocument,
  DocumentFinding,
} from './types/domain';

function createInitialDocUiState(documents: readonly ClinicalDocument[]): Record<string, DocumentUiState> {
  const map: Record<string, DocumentUiState> = {};
  for (const doc of documents) {
    const selectedOptIdx: Record<string, number> = {};
    for (const finding of doc.findings) {
      if (finding.trafficLight === 'red' && finding.options && finding.options.length > 0) {
        selectedOptIdx[finding.id] = 0;
      }
    }
    map[doc.docId] = {
      expanded: doc.findings.length > 0,
      editingFindingId: null,
      selectedOptIdx,
      manualGrade: {},
      manualNote: {},
      focusedFindingId: null,
    };
  }
  return map;
}

function createInitialCheckSelection(checks: readonly CaseLevelCheck[]): Record<string, number> {
  const map: Record<string, number> = {};
  for (const check of checks) {
    map[check.id] = 0;
  }
  return map;
}

interface SavedConfirmation {
  gradeLabel: string;
  cci: number;
  status: AssessmentStatus;
}

export function App({ initialCaseId }: { initialCaseId?: string }) {
  const caseId = useMemo(() => initialCaseId ?? resolveInitialCaseId(), [initialCaseId]);

  const [caseData, setCaseData] = useState<Case | null>(null);
  const [documents, setDocuments] = useState<ClinicalDocument[]>([]);
  const [caseChecks, setCaseChecks] = useState<CaseLevelCheck[]>([]);
  const [assessmentStatus, setAssessmentStatus] = useState<AssessmentStatus>('preliminary');

  const [docUiState, setDocUiState] = useState<Record<string, DocumentUiState>>({});
  const [checkSelectedOpt, setCheckSelectedOpt] = useState<Record<string, number>>({});
  const [hoveredPair, setHoveredPair] = useState<{ docId: string; findingId: string } | null>(null);
  const [pulsingId, setPulsingId] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  const [dialogOpen, setDialogOpen] = useState(false);
  const [suffixD, setSuffixD] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [savedConfirmation, setSavedConfirmation] = useState<SavedConfirmation | null>(null);

  const jumpIndexRef = useRef(0);
  const pulseTimerRef = useRef<number | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setLoadError(null);
    setSavedConfirmation(null);
    setDialogOpen(false);
    setSuffixD(false);

    fetchCase(caseId, controller.signal)
      .then((loaded) => {
        if (controller.signal.aborted) return;
        setCaseData(loaded);
        setDocuments(loaded.documents);
        setCaseChecks(loaded.caseChecks);
        setAssessmentStatus(loaded.assessment.status);
        setDocUiState(createInitialDocUiState(loaded.documents));
        setCheckSelectedOpt(createInitialCheckSelection(loaded.caseChecks));
        jumpIndexRef.current = 0;
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        const message =
          err instanceof Error && err.message
            ? err.message
            : 'Nepodařilo se spojit se serverem FHIR.';
        setLoadError(message);
        setLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [caseId, reloadNonce]);

  useEffect(() => {
    return () => {
      if (pulseTimerRef.current !== null) {
        window.clearTimeout(pulseTimerRef.current);
      }
    };
  }, []);

  const triggerPulse = useCallback((elementKey: string) => {
    setPulsingId(elementKey);
    if (pulseTimerRef.current !== null) {
      window.clearTimeout(pulseTimerRef.current);
    }
    pulseTimerRef.current = window.setTimeout(() => {
      setPulsingId((current) => (current === elementKey ? null : current));
    }, 1100);
  }, []);

  const scrollToElement = useCallback(
    (domId: string, pulseKey: string) => {
      window.requestAnimationFrame(() => {
        const el = document.getElementById(domId);
        if (el && typeof el.scrollIntoView === 'function') {
          el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
        triggerPulse(pulseKey);
      });
    },
    [triggerPulse],
  );

  const handleJumpToDoc = useCallback(
    (docId: string) => {
      setDocUiState((prev) => {
        const existing = prev[docId];
        if (!existing) return prev;
        return {
          ...prev,
          [docId]: { ...existing, expanded: true },
        };
      });
      scrollToElement(`card_${docId}`, `doc:${docId}`);
    },
    [scrollToElement],
  );

  const handleHoverFinding = useCallback((docId: string, findingId: string | null) => {
    setHoveredPair((prev) => {
      if (findingId === null) {
        return prev?.docId === docId ? null : prev;
      }
      if (prev?.docId === docId && prev.findingId === findingId) {
        return prev;
      }
      return { docId, findingId };
    });
  }, []);

  const handleClickHighlight = useCallback((docId: string, finding: DocumentFinding) => {
    setDocUiState((prev) => {
      const current = prev[docId];
      if (!current) return prev;
      if (finding.resolved) {
        return {
          ...prev,
          [docId]: {
            ...current,
            focusedFindingId: finding.id,
            editingFindingId: finding.id,
            manualGrade: {
              ...current.manualGrade,
              [finding.id]: finding.finalGrade ?? '0',
            },
            manualNote: {
              ...current.manualNote,
              [finding.id]: finding.finalSummary ?? finding.title,
            },
          },
        };
      }
      return {
        ...prev,
        [docId]: {
          ...current,
          focusedFindingId: finding.id,
        },
      };
    });
  }, []);

  const updateDocumentFinding = useCallback(
    (docId: string, findingId: string, updater: (f: DocumentFinding) => DocumentFinding) => {
      setDocuments((prevDocs) => {
        const nextDocs = prevDocs.map((doc) => {
          if (doc.docId !== docId) return doc;
          const nextFindings = doc.findings.map((f) => (f.id === findingId ? updater(f) : f));
          return { ...doc, findings: nextFindings };
        });

        // Keep resolved report OPEN (no auto-collapse); only clear focus/editing state
        const updatedDoc = nextDocs.find((d) => d.docId === docId);
        if (updatedDoc && isDocumentResolved(updatedDoc)) {
          setDocUiState((prevUi) => {
            const current = prevUi[docId];
            if (!current) return prevUi;
            return {
              ...prevUi,
              [docId]: {
                ...current,
                editingFindingId: null,
                focusedFindingId: null,
              },
            };
          });
        }
        return nextDocs;
      });
    },
    [],
  );

  const handleExpand = useCallback((docId: string) => {
    setDocUiState((prev) => {
      const current = prev[docId];
      if (!current) return prev;
      return { ...prev, [docId]: { ...current, expanded: true } };
    });
  }, []);

  const handleCollapse = useCallback((docId: string) => {
    setDocUiState((prev) => {
      const current = prev[docId];
      if (!current) return prev;
      return { ...prev, [docId]: { ...current, expanded: false, editingFindingId: null } };
    });
  }, []);

  const handleApproveGreen = useCallback(
    (docId: string, findingId: string) => {
      updateDocumentFinding(docId, findingId, (f) => ({
        ...f,
        resolved: true,
        finalGrade: f.proposedGrade ?? '0',
        finalSummary: f.proposedSummary ?? f.title,
        forceSeparate: false,
      }));
    },
    [updateDocumentFinding],
  );

  const handleSelectOption = useCallback((docId: string, findingId: string, idx: number) => {
    setDocUiState((prev) => {
      const current = prev[docId];
      if (!current) return prev;
      return {
        ...prev,
        [docId]: {
          ...current,
          selectedOptIdx: { ...current.selectedOptIdx, [findingId]: idx },
        },
      };
    });
  }, []);

  const handleConfirmOption = useCallback(
    (docId: string, findingId: string) => {
      const selectedIdx = docUiState[docId]?.selectedOptIdx[findingId];
      if (selectedIdx === undefined) return;
      updateDocumentFinding(docId, findingId, (f) => {
        const option = f.options?.[selectedIdx];
        if (!option) return f;
        return {
          ...f,
          resolved: true,
          finalGrade: option.grade,
          finalSummary: option.summary,
          forceSeparate: option.sameEvent === false,
        };
      });
    },
    [docUiState, updateDocumentFinding],
  );

  const handleOpenManual = useCallback(
    (docId: string, findingId: string) => {
      const doc = documents.find((d) => d.docId === docId);
      const finding = doc?.findings.find((f) => f.id === findingId);
      if (!finding) return;
      setDocUiState((prev) => {
        const current = prev[docId];
        if (!current) return prev;
        return {
          ...prev,
          [docId]: {
            ...current,
            editingFindingId: findingId,
            manualGrade: {
              ...current.manualGrade,
              [findingId]: finding.finalGrade ?? finding.proposedGrade ?? 'II',
            },
            manualNote: {
              ...current.manualNote,
              [findingId]: finding.finalSummary ?? finding.proposedSummary ?? finding.title,
            },
          },
        };
      });
    },
    [documents],
  );

  const handleReopenFirst = useCallback(
    (docId: string) => {
      const doc = documents.find((d) => d.docId === docId);
      const first = doc?.findings[0];
      if (!doc || !first) return;
      setDocUiState((prev) => {
        const current = prev[docId];
        if (!current) return prev;
        return {
          ...prev,
          [docId]: {
            ...current,
            editingFindingId: first.id,
            manualGrade: {
              ...current.manualGrade,
              [first.id]: getDocumentGrade(doc),
            },
            manualNote: {
              ...current.manualNote,
              [first.id]: first.finalSummary ?? first.title,
            },
          },
        };
      });
    },
    [documents],
  );

  const handlePickManualGrade = useCallback(
    (docId: string, findingId: string, grade: ClavienDindoGrade) => {
      setDocUiState((prev) => {
        const current = prev[docId];
        if (!current) return prev;
        return {
          ...prev,
          [docId]: {
            ...current,
            manualGrade: { ...current.manualGrade, [findingId]: grade },
          },
        };
      });
    },
    [],
  );

  const handleChangeManualNote = useCallback((docId: string, findingId: string, note: string) => {
    setDocUiState((prev) => {
      const current = prev[docId];
      if (!current) return prev;
      return {
        ...prev,
        [docId]: {
          ...current,
          manualNote: { ...current.manualNote, [findingId]: note },
        },
      };
    });
  }, []);

  const handleSaveManual = useCallback(
    (docId: string, findingId: string) => {
      const currentUi = docUiState[docId];
      const grade = currentUi?.manualGrade[findingId] ?? '0';
      const note = currentUi?.manualNote[findingId];

      updateDocumentFinding(docId, findingId, (f) => ({
        ...f,
        resolved: true,
        finalGrade: grade,
        finalSummary: note?.trim() ? note : f.title,
      }));

      setDocUiState((prev) => {
        const cur = prev[docId];
        if (!cur) return prev;
        const nextManualGrade = { ...cur.manualGrade };
        delete nextManualGrade[findingId];
        return {
          ...prev,
          [docId]: {
            ...cur,
            editingFindingId: null,
            manualGrade: nextManualGrade,
          },
        };
      });
    },
    [docUiState, updateDocumentFinding],
  );

  const handleCancelManual = useCallback((docId: string, findingId: string) => {
    setDocUiState((prev) => {
      const cur = prev[docId];
      if (!cur) return prev;
      const nextManualGrade = { ...cur.manualGrade };
      delete nextManualGrade[findingId];
      return {
        ...prev,
        [docId]: {
          ...cur,
          editingFindingId: null,
          manualGrade: nextManualGrade,
        },
      };
    });
  }, []);

  const handleSelectCheckOption = useCallback((checkId: string, idx: number) => {
    setCheckSelectedOpt((prev) => ({ ...prev, [checkId]: idx }));
  }, []);

  const handleConfirmCheck = useCallback(
    (checkId: string) => {
      const selIdx = checkSelectedOpt[checkId] ?? 0;
      setCaseChecks((prev) =>
        prev.map((c) => {
          if (c.id !== checkId) return c;
          const opt = c.options[selIdx];
          if (!opt) return c;
          return {
            ...c,
            resolved: true,
            finalGrade: opt.grade,
            finalSummary: opt.summary,
            separateEvent: Boolean(opt.separateEvent),
          };
        }),
      );
    },
    [checkSelectedOpt],
  );

  const handleReopenCheck = useCallback((checkId: string) => {
    setCaseChecks((prev) => prev.map((c) => (c.id === checkId ? { ...c, resolved: false } : c)));
  }, []);

  const summary = useMemo(() => {
    const flaggedDocs = documents.filter((d) => d.findings.length > 0);
    const resolvedDocsCount = flaggedDocs.filter(isDocumentResolved).length;
    const resolvedChecksCount = caseChecks.filter((c) => c.resolved).length;
    const totalOpenItems = flaggedDocs.length + caseChecks.length;
    const totalResolvedItems = resolvedDocsCount + resolvedChecksCount;
    const unresolvedDocs = flaggedDocs.filter(isDocumentUnresolved);
    const unresolvedChecks = caseChecks.filter((c) => !c.resolved);
    const unresolvedCount = unresolvedDocs.length + unresolvedChecks.length;
    const { grade, cci, events } = computeOverallGradeAndCci(documents, caseChecks);

    return {
      totalOpenItems,
      totalResolvedItems,
      unresolvedDocs,
      unresolvedChecks,
      unresolvedCount,
      overallGrade: grade,
      overallCci: cci,
      complicationEvents: events,
    };
  }, [documents, caseChecks]);

  const handleJumpNext = useCallback(() => {
    const targets: Array<{ type: 'check' | 'doc'; id: string }> = [
      ...summary.unresolvedChecks.map((c) => ({ type: 'check' as const, id: c.id })),
      ...summary.unresolvedDocs.map((d) => ({ type: 'doc' as const, id: d.docId })),
    ];
    if (targets.length === 0) return;

    const target = targets[jumpIndexRef.current % targets.length];
    jumpIndexRef.current += 1;
    if (!target) return;

    if (target.type === 'check') {
      scrollToElement(`check_${target.id}`, `check:${target.id}`);
    } else {
      handleJumpToDoc(target.id);
    }
  }, [summary.unresolvedChecks, summary.unresolvedDocs, scrollToElement, handleJumpToDoc]);

  const handleConfirmSave = useCallback(async () => {
    if (!caseData) return;
    setSubmitting(true);
    setSubmitError(null);

    try {
      const requestPayload = buildSignOffRequest(
        {
          ...caseData,
          assessment: { ...caseData.assessment, status: assessmentStatus },
        },
        documents,
        caseChecks,
        suffixD,
      );

      const response = await submitClinicianSignOff(caseData.caseId, requestPayload, caseData.source);

      const nextStatus: AssessmentStatus =
        response?.status ?? (assessmentStatus === 'preliminary' ? 'final' : 'amended');
      const finalGradeBase = response?.grade ?? summary.overallGrade;
      const finalGradeLabel =
        suffixD && finalGradeBase !== '0' ? `${finalGradeBase}d` : finalGradeBase;
      const finalCci = response?.cci ?? summary.overallCci;

      setAssessmentStatus(nextStatus);
      setCaseData((prev) =>
        prev
          ? {
              ...prev,
              assessment: {
                ...prev.assessment,
                status: nextStatus,
                version: response?.version ?? prev.assessment.version + 1,
                grade: finalGradeBase,
                cci: finalCci,
                signedBy: response?.signed_by ?? 'Practitioner/surgeon',
              },
            }
          : prev,
      );
      setDialogOpen(false);
      setSavedConfirmation({
        gradeLabel: finalGradeLabel,
        cci: finalCci,
        status: nextStatus,
      });
    } catch (err: unknown) {
      const msg =
        err instanceof Error && err.message
          ? err.message
          : 'Nepodařilo se uložit klasifikaci do FHIR. Zkuste to prosím znovu.';
      setSubmitError(msg);
    } finally {
      setSubmitting(false);
    }
  }, [caseData, assessmentStatus, documents, caseChecks, suffixD, summary]);

  if (loading) {
    return <LoadingState caseId={caseId} />;
  }

  if (loadError) {
    return (
      <ErrorState
        caseId={caseId}
        message={loadError}
        onRetry={() => setReloadNonce((n) => n + 1)}
      />
    );
  }

  if (!caseData || (documents.length === 0 && caseChecks.length === 0)) {
    return <EmptyCaseState caseId={caseId} onRetry={() => setReloadNonce((n) => n + 1)} />;
  }

  if (savedConfirmation) {
    return (
      <ClosedScreen
        caseId={caseData.caseId}
        finalGradeLabel={savedConfirmation.gradeLabel}
        finalCci={savedConfirmation.cci}
        status={savedConfirmation.status}
        onReopenAmend={() => setSavedConfirmation(null)}
        onReload={() => setReloadNonce((n) => n + 1)}
      />
    );
  }

  return (
    <>
      <CaseHeader
        caseId={caseData.caseId}
        age={caseData.age}
        sex={caseData.sex}
        primaryProcedure={caseData.primaryProcedure}
        resolvedCount={summary.totalResolvedItems}
        totalFlaggedCount={summary.totalOpenItems}
        totalDocumentsCount={documents.length}
        overallGrade={summary.overallGrade}
        overallCci={summary.overallCci}
      />

      <div className="kmr-feed-shell">
        <main className="kmr-feed" id="feed">
          <AiReviewPanel caseId={caseData.caseId} onOpenDoc={handleJumpToDoc} />

          {caseChecks.map((check) => (
            <CaseCheckBanner
              key={check.id}
              check={check}
              selectedOptIdx={checkSelectedOpt[check.id] ?? 0}
              pulsing={pulsingId === `check:${check.id}`}
              onSelectOption={handleSelectCheckOption}
              onConfirm={handleConfirmCheck}
              onReopen={handleReopenCheck}
              onJumpToDoc={handleJumpToDoc}
            />
          ))}

          {documents.map((doc) => {
            const ui = docUiState[doc.docId] ?? {
              expanded: doc.findings.length > 0,
              editingFindingId: null,
              selectedOptIdx: {},
              manualGrade: {},
              manualNote: {},
              focusedFindingId: null,
            };

            if (!ui.expanded) {
              return <DocumentTile key={doc.docId} document={doc} onExpand={handleExpand} />;
            }

            return (
              <ReportCard
                key={doc.docId}
                document={doc}
                uiState={ui}
                pulsing={pulsingId === `doc:${doc.docId}`}
                hoveredFindingId={hoveredPair?.docId === doc.docId ? hoveredPair.findingId : null}
                onHoverFinding={handleHoverFinding}
                onClickHighlight={handleClickHighlight}
                onCollapse={handleCollapse}
                onApproveGreen={handleApproveGreen}
                onSelectOption={handleSelectOption}
                onConfirmOption={handleConfirmOption}
                onOpenManual={handleOpenManual}
                onReopenFirst={handleReopenFirst}
                onPickManualGrade={handlePickManualGrade}
                onChangeManualNote={handleChangeManualNote}
                onSaveManual={handleSaveManual}
                onCancelManual={handleCancelManual}
                onJumpToDoc={handleJumpToDoc}
              />
            );
          })}
        </main>
      </div>

      <FloatingGateBar
        unresolvedCount={summary.unresolvedCount}
        assessmentStatus={assessmentStatus}
        onJumpNext={handleJumpNext}
        onOpenSignOff={() => {
          setSubmitError(null);
          setDialogOpen(true);
        }}
      />

      <SignOffDialog
        open={dialogOpen}
        caseId={caseData.caseId}
        admitDay={caseData.admitDay}
        dischargeDay={caseData.dischargeDay}
        totalDocumentsCount={documents.length}
        assessmentStatus={assessmentStatus}
        overallGrade={summary.overallGrade}
        overallCci={summary.overallCci}
        events={summary.complicationEvents}
        suffixD={suffixD}
        submitting={submitting}
        submitError={submitError}
        onToggleSuffixD={setSuffixD}
        onClose={() => setDialogOpen(false)}
        onConfirmSave={() => {
          void handleConfirmSave();
        }}
      />
    </>
  );
}
