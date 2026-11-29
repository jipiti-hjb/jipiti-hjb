import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { EventAssessment, Finding } from '../../api/types';
import type { ReviewDraft, ReviewEvent } from '../../domain/review';
import { FindingRail } from '../FindingRail';

const finding: Finding = {
  finding_id: 'F1',
  kind: 'deviation',
  content: 'Febrilní stav s bolestmi břicha.',
  why: 'Odchylka od normálního průběhu.',
  day_offset: 5,
  evidence: [{ doc_id: 'DOC-1', text: 'Febrilní stav', char_start: 0, char_end: 13 }],
  target_finding_ids: [],
};

function openEvent(overrides: Partial<EventAssessment> = {}): ReviewEvent {
  return {
    event_id: 'E1',
    finding_ids: ['F1'],
    findings: [finding],
    assessment: {
      grade: null,
      candidate_grades: ['I', 'II'],
      why: 'Bez dokumentované léčby nelze stupeň uzavřít.',
      missing_information: ['Není dokumentována antibiotická léčba.'],
      ...overrides,
    },
  };
}

function renderRail(draft?: ReviewDraft, candidates: readonly string[] = []) {
  const onChangeDraft = vi.fn();
  const onCommit = vi.fn();
  render(
    <FindingRail
      events={[openEvent()]}
      anchor={null}
      reviews={draft ? { E1: draft } : {}}
      activeEventId="E1"
      activeFindingId={null}
      grade="Neurčeno"
      candidates={candidates}
      owned={false}
      onSelectEvent={vi.fn()}
      onToggleEvent={vi.fn()}
      onSelectFinding={vi.fn()}
      onChangeDraft={onChangeDraft}
      onCommit={onCommit}
      onSignOff={vi.fn()}
    />,
  );
  return { onChangeDraft, onCommit };
}

describe('FindingRail event review', () => {
  it('shows the candidate set and asks for a reason before committing a rejection', () => {
    const { onChangeDraft } = renderRail();

    expect(screen.getByText('Kandidátní stupně:')).toBeInTheDocument();
    expect(screen.getByText('I / II')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Zamítnout' }));

    expect(onChangeDraft).toHaveBeenCalledWith('E1', {
      decision: 'dismissed',
      comment: '',
    });
  });

  it('surfaces the case-level candidate set in the rail header', () => {
    renderRail(undefined, ['I', 'II']);

    expect(screen.getByText('(I / II)')).toBeInTheDocument();
  });

  it('requires a grade choice for an ambiguous event', () => {
    const { onChangeDraft } = renderRail();

    expect(screen.getByRole('button', { name: 'Potvrdit' })).toBeDisabled();

    fireEvent.change(screen.getByLabelText('Stupeň události'), {
      target: { value: 'II' },
    });

    expect(onChangeDraft).toHaveBeenCalledWith('E1', { grade: 'II', comment: '' });
  });

  it('commits a confirmation with the selected grade', () => {
    const { onCommit } = renderRail({ grade: 'II', comment: '' });

    fireEvent.click(screen.getByRole('button', { name: 'Potvrdit' }));

    expect(onCommit).toHaveBeenCalledWith('E1', {
      grade: 'II',
      decision: 'confirmed',
      comment: '',
    });
  });

  it('hides the action buttons once a review is committed', () => {
    renderRail({ decision: 'confirmed', comment: '' });

    expect(screen.getByText('Potvrzeno')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Změnit' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Potvrdit' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Zamítnout' })).not.toBeInTheDocument();
  });
});
