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

function renderRail(draft?: ReviewDraft, overrides: Partial<EventAssessment> = {}) {
  const onChangeDraft = vi.fn();
  const onCommit = vi.fn();
  const { container } = render(
    <FindingRail
      events={[openEvent(overrides)]}
      anchor={null}
      reviews={draft ? { E1: draft } : {}}
      activeEventId="E1"
      activeFindingId={null}
      grade="Neurčeno"
      owned={false}
      onSelectEvent={vi.fn()}
      onToggleEvent={vi.fn()}
      onSelectFinding={vi.fn()}
      onChangeDraft={onChangeDraft}
      onCommit={onCommit}
      onSignOff={vi.fn()}
    />,
  );
  return { onChangeDraft, onCommit, container };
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

  it('uses red for a resolved high-grade event', () => {
    const { container } = renderRail(undefined, {
      grade: 'IVb',
      candidate_grades: ['IVb'],
      why: 'Septický šok s multiorgánovým selháním.',
      missing_information: [],
    });

    const card = container.querySelector('.finding-card');
    expect(card).toHaveAttribute('data-state', 'clear');
    expect(card).toHaveAttribute('data-tone', 'bad');
    expect(container.querySelector('.finding-card__verdict')).toHaveAttribute(
      'data-grade',
      'IVb',
    );
  });

  it('uses green for a resolved minor event', () => {
    const { container } = renderRail(undefined, {
      grade: 'II',
      candidate_grades: ['II'],
      why: 'Pneumonie léčená antibiotiky.',
      missing_information: [],
    });

    expect(container.querySelector('.finding-card')).toHaveAttribute('data-tone', 'good');
  });

  it('uses yellow while the event still needs a choice', () => {
    const { container } = renderRail();

    expect(container.querySelector('.finding-card')).toHaveAttribute('data-tone', 'choice');
  });

  it('treats a dismissed event as good even without a grade', () => {
    const { container } = renderRail({ decision: 'dismissed', comment: 'Není komplikace.' });

    const card = container.querySelector('.finding-card');
    expect(card).toHaveAttribute('data-state', 'dismissed');
    expect(card).toHaveAttribute('data-tone', 'good');
  });
});
