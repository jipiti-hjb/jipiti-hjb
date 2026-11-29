import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

describe('Komplikace mezi řádky clinical review UI', () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    window.history.pushState({}, '', '/');
  });

  it('renders clean header without practitioner switcher or preliminary badge and keeps resolved report open', async () => {
    window.history.pushState({}, '', '/?mock=1');
    render(<App initialCaseId="SYN-0004" />);

    expect(await screen.findByText('SYN-0004, 56 let, muž')).toBeInTheDocument();
    expect(screen.getByText('Pylorus šetřící pankreatoduodenektomie, D+0')).toBeInTheDocument();

    // Forbidden header chrome must not exist
    expect(screen.queryByText(/Návrh AI/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Historie/i)).not.toBeInTheDocument();

    // Approve the first green finding on Závěrečná zpráva (Den +24)
    const approveButtons = screen.getAllByRole('button', { name: 'Schválit' });
    expect(approveButtons.length).toBeGreaterThan(0);
    fireEvent.click(approveButtons[0]!);

    // Report stays OPEN (not auto-collapsed), showing resolved panel and manual Sbalit link
    expect(screen.getByRole('button', { name: 'Upravit rozhodnutí' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sbalit' })).toBeInTheDocument();

    // Overall header grade updates live to IIIa and CCI to 26,2
    expect(document.getElementById('overallCdc')?.textContent).toBe('IIIa');
    expect(document.getElementById('overallCci')?.textContent).toBe('26,2');

    // Manual Sbalit collapses the report into a resolved tile
    fireEvent.click(screen.getByRole('button', { name: 'Sbalit' }));
    expect(screen.getByText('Vyřešeno')).toBeInTheDocument();
  });

  it('applies bidirectional traffic-light hover between paper highlight and margin card', async () => {
    window.history.pushState({}, '', '/?mock=1');
    render(<App initialCaseId="SYN-0004" />);

    await screen.findByText('SYN-0004, 56 let, muž');

    const redMark = document.querySelector('mark.kmr-hl.red[data-ann="ann_d7_red"]');
    const redCard = document.querySelector('.kmr-mcard[data-ann="ann_d7_red"]');
    expect(redMark).not.toBeNull();
    expect(redCard).not.toBeNull();

    fireEvent.mouseEnter(redMark!);
    expect(redMark).toHaveClass('tl-hover');
    expect(redCard).toHaveClass('tl-hover');

    fireEvent.mouseLeave(redMark!);
    expect(redMark).not.toHaveClass('tl-hover');
    expect(redCard).not.toHaveClass('tl-hover');
  });

  it('loads from backend API, resolves findings, and submits ClinicianSignOff via native dialog', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/api/v1/cases/SYN-DEMO') && (!init?.method || init.method === 'GET')) {
        return new Response(
          JSON.stringify({
            assessment_id: 'SYN-DEMO-qa-v1-preliminary',
            case_id: 'SYN-DEMO',
            version: 1,
            status: 'preliminary',
            traffic_light: 'Red',
            explanation_cs: 'Vyžadována klinická kontrola.',
            grade: 'IIIb',
            candidate_set: ['IIIb'],
            cci: 33.7,
            findings: [
              {
                finding_id: 'F1',
                kind: 'deviation',
                content: 'Relaparotomie v celkové anestézii.',
                why: 'Intervence v celkové anestezii (CA).',
                day_offset: 5,
                evidence: [
                  {
                    doc_id: 'SYN-DEMO-D002',
                    text: 'Relaparotomie v celkové anestézii.',
                    char_start: 0,
                    char_end: 34,
                  },
                ],
                target_finding_ids: [],
              },
              {
                finding_id: 'F2',
                kind: 'intervention',
                content: 'Relaparotomie v celkové anestezii.',
                why: 'Terapeutická eskalace v celkové anestezii.',
                day_offset: 5,
                evidence: [
                  {
                    doc_id: 'SYN-DEMO-D002',
                    text: 'Relaparotomie v celkové anestezii.',
                    char_start: 0,
                    char_end: 34,
                  },
                ],
                target_finding_ids: ['F1'],
              },
            ],
            why: 'Relaparotomie v celkové anestezii odpovídá stupni IIIb.',
            missing_information: [],
            ungrounded_evidence: false,
            signed_by: null,
            original_ai_draft_id: null,
            replaces_assessment_id: null,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith('/api/v1/cases/SYN-DEMO/context')) {
        return new Response(
          JSON.stringify({
            case_id: 'SYN-DEMO',
            sex: 'muž',
            age: 64,
            diagnosis_code: 'D136',
            admit_day: -1,
            discharge_day: 7,
            operation_titles: ['Pankreatoduodenektomie'],
            documents: [
              {
                doc_id: 'SYN-DEMO-D002',
                doc_type: 'INP.Epikriza',
                day_offset: 5,
                time_label: '14:00',
                date_raw: '2024-01-06T14:00:00Z',
                description: 'INP.Epikriza D+5',
                content: 'Relaparotomie v celkové anestézii.',
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith('/api/v1/cases/SYN-DEMO/sign-off') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body)) as { action: string; grade: string };
        return new Response(
          JSON.stringify({
            assessment_id: 'SYN-DEMO-qa-v2-final',
            case_id: 'SYN-DEMO',
            version: 2,
            status: 'final',
            traffic_light: 'Green',
            explanation_cs: 'Klinická revize dokončena.',
            grade: body.grade,
            candidate_set: [body.grade],
            cci: 33.7,
            findings: [],
            why: 'Klinická revize dokončena.',
            missing_information: [],
            ungrounded_evidence: false,
            signed_by: 'Practitioner/surgeon',
            original_ai_draft_id: 'SYN-DEMO-qa-v1-preliminary',
            replaces_assessment_id: 'SYN-DEMO-qa-v1-preliminary',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response(JSON.stringify({ detail: 'Not found' }), { status: 404 });
    });

    vi.stubGlobal('fetch', fetchMock);
    try {
      render(<App initialCaseId="SYN-DEMO" />);

      expect(await screen.findByText('SYN-DEMO, 64 let, muž')).toBeInTheDocument();
      expect(screen.getByText('Pankreatoduodenektomie, D+0')).toBeInTheDocument();

      // Confirm the red finding (pre-selected option 0 -> IIIb)
      fireEvent.click(screen.getByRole('button', { name: 'Potvrdit' }));

      // Bottom floating bar unlocks to Dokončit klasifikaci
      const finishBtn = screen.getByRole('button', { name: 'Dokončit klasifikaci' });
      fireEvent.click(finishBtn);

      // Native <dialog> opens with Sign-Off summary
      const dialog = document.querySelector('dialog.kmr-dialog');
      expect(dialog).toHaveAttribute('open');
      expect(screen.getByText('Potvrzení klasifikace')).toBeInTheDocument();

      // Submit to FHIR
      fireEvent.click(screen.getByRole('button', { name: 'Uložit do FHIR' }));

      expect(await screen.findByText('Klasifikace uložena do FHIR')).toBeInTheDocument();
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/v1/cases/SYN-DEMO/sign-off',
        expect.objectContaining({ method: 'POST' }),
      );
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
