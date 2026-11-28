import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AiReviewPanel } from '../AiReviewPanel';
import type { AiReviewConfigDto, AiReviewResponseDto } from '../../types/domain';

describe('AiReviewPanel', () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    window.history.pushState({}, '', '/'); // Ensure mock mode is not enabled via query
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it('renders config, runs AI review and displays side-by-side baseline and model comparison cards', async () => {
    const mockConfig: AiReviewConfigDto = {
      configured: true,
      default_models: ['claude-3-5-sonnet', 'gpt-4o'],
      max_models: 4,
      note_cs: 'AI poskytovatel je plně dostupný.',
    };

    const mockResponse: AiReviewResponseDto = {
      case_id: 'SYN-0004',
      generated_at: '2026-11-29T10:00:00Z',
      provider_configured: true,
      note_cs: 'Paralelní vyhodnocení modelů dokončeno.',
      models: [
        {
          model: 'deterministic-rule-engine',
          source: 'baseline',
          summary_cs: 'Baseline pravidlový engine zachytil 1 komplikaci.',
          findings: [
            {
              finding_id: 'f_base_1',
              doc_id: 'doc_51',
              day_offset: 7,
              quote: 'CT navigovaná perkutánní drenáž v LA, ATB',
              label: 'CT drenáž abscesu v LA',
              proposed_grade: 'IIIa',
              confidence: 1.0,
              rationale_cs: 'Perkutánní drenáž v LA bez celkové anestezie.',
              char_start: 350,
              char_end: 410,
              grounded: true,
              matched_event_id: 'evt_abscess',
            },
          ],
          rejected_ungrounded: 0,
          duration_ms: 15,
          matched_event_ids: ['evt_abscess'],
          usage: null,
          error: null,
        },
        {
          model: 'gpt-4o',
          source: 'llm',
          summary_cs: 'Model gpt-4o potvrdil subhepatický absces.',
          findings: [
            {
              finding_id: 'f_gpt_1',
              doc_id: 'doc_51',
              day_offset: 7,
              quote: 'CT navigovaná perkutánní drenáž v LA',
              label: 'Subhepatický absces s drenáží',
              proposed_grade: 'IIIa',
              confidence: 0.95,
              rationale_cs: 'Intervence v lokální anestézii odpovídá stupni IIIa.',
              char_start: 372,
              char_end: 410,
              grounded: true,
              matched_event_id: 'evt_abscess',
            },
          ],
          rejected_ungrounded: 1,
          duration_ms: 1250,
          matched_event_ids: ['evt_abscess'],
          usage: { prompt_tokens: 1100 },
          error: null,
        },
      ],
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/api/v1/ai/config')) {
        return new Response(JSON.stringify(mockConfig), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/api/v1/cases/SYN-0004/ai-review') && init?.method === 'POST') {
        return new Response(JSON.stringify(mockResponse), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({ detail: 'Not found' }), { status: 404 });
    });

    globalThis.fetch = fetchMock;

    const onOpenDocMock = vi.fn();
    render(<AiReviewPanel caseId="SYN-0004" onOpenDoc={onOpenDocMock} />);

    // Check title and default input populated from config
    expect(screen.getByText('Paralelní revize modelů a komparativní analýza')).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByDisplayValue('claude-3-5-sonnet, gpt-4o')).toBeInTheDocument();
    });

    // Run AI review
    const runButton = screen.getByRole('button', { name: 'Spustit porovnání modelů' });
    fireEvent.click(runButton);

    // Results container should render
    await screen.findByTestId('ai-review-results');

    // Both baseline and GPT-4o cards are rendered side by side
    const baselineCard = screen.getByTestId('model-card-deterministic-rule-engine');
    const gptCard = screen.getByTestId('model-card-gpt-4o');
    expect(baselineCard).toBeInTheDocument();
    expect(gptCard).toBeInTheDocument();

    // Check metrics in baseline card
    expect(baselineCard).toHaveTextContent('Deterministická pravidla (Baseline)');
    expect(baselineCard).toHaveTextContent('15 ms');
    expect(baselineCard).toHaveTextContent('CT drenáž abscesu v LA');
    expect(baselineCard).toHaveTextContent('Stupeň CD: IIIa');
    expect(baselineCard).toHaveTextContent('Jistota: 100 %');
    expect(baselineCard).toHaveTextContent('Podloženo textem');

    // Check metrics in gpt card
    expect(gptCard).toHaveTextContent('gpt-4o');
    expect(gptCard).toHaveTextContent('1.25 s');
    expect(gptCard).toHaveTextContent('Odmítnuté halucinace');
    expect(gptCard).toHaveTextContent('1');
    expect(gptCard).toHaveTextContent('Subhepatický absces s drenáží');
    expect(gptCard).toHaveTextContent('Jistota: 95 %');

    // Clicking document jump button calls onOpenDoc
    const jumpBtn = screen.getByTestId('jump-btn-f_gpt_1');
    fireEvent.click(jumpBtn);
    expect(onOpenDocMock).toHaveBeenCalledWith('doc_51');
  });

  it('displays error per model without hiding baseline card', async () => {
    const mockConfig: AiReviewConfigDto = {
      configured: true,
      default_models: ['gpt-4o'],
      max_models: 4,
      note_cs: '',
    };

    const mockResponseWithError: AiReviewResponseDto = {
      case_id: 'SYN-0004',
      generated_at: '2026-11-29T10:05:00Z',
      provider_configured: true,
      note_cs: 'Vyhodnocení dokončeno s částečnou chybou.',
      models: [
        {
          model: 'deterministic-rule-engine',
          source: 'baseline',
          summary_cs: 'Deterministická baseline je k dispozici.',
          findings: [
            {
              finding_id: 'base_1',
              doc_id: 'doc_51',
              day_offset: 7,
              quote: 'CT navigovaná perkutánní drenáž v LA',
              label: 'CT drenáž v LA',
              proposed_grade: 'IIIa',
              confidence: 1.0,
              rationale_cs: 'Baseline intervence v LA.',
              char_start: 350,
              char_end: 410,
              grounded: true,
              matched_event_id: 'evt_abscess',
            },
          ],
          rejected_ungrounded: 0,
          duration_ms: 20,
          matched_event_ids: ['evt_abscess'],
          usage: null,
          error: null,
        },
        {
          model: 'anthropic/claude-3-5-sonnet',
          source: 'llm',
          summary_cs: '',
          findings: [],
          rejected_ungrounded: 0,
          duration_ms: 450,
          matched_event_ids: [],
          usage: null,
          error: 'Rate limit exceeded on Anthropic API (HTTP 429).',
        },
      ],
    };

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/api/v1/ai/config')) {
        return new Response(JSON.stringify(mockConfig), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/api/v1/cases/SYN-0004/ai-review') && init?.method === 'POST') {
        return new Response(JSON.stringify(mockResponseWithError), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({ detail: 'Not found' }), { status: 404 });
    });

    const onOpenDocMock = vi.fn();
    render(<AiReviewPanel caseId="SYN-0004" onOpenDoc={onOpenDocMock} />);

    const runButton = screen.getByRole('button', { name: 'Spustit porovnání modelů' });
    fireEvent.click(runButton);

    await screen.findByTestId('ai-review-results');

    // Baseline is STILL visible and functional
    const baselineCard = screen.getByTestId('model-card-deterministic-rule-engine');
    expect(baselineCard).toBeInTheDocument();
    expect(baselineCard).toHaveTextContent('Deterministická pravidla (Baseline)');
    expect(baselineCard).toHaveTextContent('CT drenáž v LA');

    // Errored model card renders its error banner
    const errorCard = screen.getByTestId('model-card-anthropic/claude-3-5-sonnet');
    expect(errorCard).toBeInTheDocument();
    const errorBanner = screen.getByTestId('model-error-anthropic/claude-3-5-sonnet');
    expect(errorBanner).toHaveTextContent('Chyba modelu: Rate limit exceeded on Anthropic API (HTTP 429).');
  });

  it('renders provider-not-configured guidance when config has configured=false', async () => {
    const unconfiguredConfig: AiReviewConfigDto = {
      configured: false,
      default_models: [],
      max_models: 4,
      note_cs: 'Chybí OPENAI_API_KEY a ANTHROPIC_API_KEY v prostředí serveru.',
    };

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/ai/config')) {
        return new Response(JSON.stringify(unconfiguredConfig), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({ detail: 'Not found' }), { status: 404 });
    });

    render(<AiReviewPanel caseId="SYN-0004" onOpenDoc={vi.fn()} />);

    const guidance = await screen.findByTestId('provider-not-configured-guidance');
    expect(guidance).toBeInTheDocument();
    expect(guidance).toHaveTextContent('Poskytovatel AI není nakonfigurován');
    expect(guidance).toHaveTextContent('Chybí OPENAI_API_KEY a ANTHROPIC_API_KEY v prostředí serveru.');
  });

  it('calls onOpenDoc when clicking on the finding card container', async () => {
    const mockConfig: AiReviewConfigDto = {
      configured: true,
      default_models: ['gpt-4o'],
      max_models: 4,
      note_cs: '',
    };

    const mockResponse: AiReviewResponseDto = {
      case_id: 'SYN-0004',
      generated_at: '2026-11-29T10:00:00Z',
      provider_configured: true,
      note_cs: '',
      models: [
        {
          model: 'deterministic-rule-engine',
          source: 'baseline',
          summary_cs: 'Pravidlová baseline.',
          findings: [
            {
              finding_id: 'f_test_click',
              doc_id: 'doc_46',
              day_offset: 23,
              quote: 'Subj. cítí se dobře',
              label: 'Kontrolní nález',
              proposed_grade: null,
              confidence: 0.88,
              rationale_cs: 'Běžný pooperační průběh.',
              char_start: 10,
              char_end: 30,
              grounded: true,
              matched_event_id: null,
            },
          ],
          rejected_ungrounded: 0,
          duration_ms: 10,
          matched_event_ids: [],
          usage: null,
          error: null,
        },
      ],
    };

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/api/v1/ai/config')) {
        return new Response(JSON.stringify(mockConfig), { status: 200 });
      }
      if (url.includes('/api/v1/cases/SYN-0004/ai-review') && init?.method === 'POST') {
        return new Response(JSON.stringify(mockResponse), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: 'Not found' }), { status: 404 });
    });

    const onOpenDocMock = vi.fn();
    render(<AiReviewPanel caseId="SYN-0004" onOpenDoc={onOpenDocMock} />);

    const runBtn = screen.getByRole('button', { name: 'Spustit porovnání modelů' });
    fireEvent.click(runBtn);

    const findingCard = await screen.findByTestId('finding-f_test_click');
    expect(findingCard).toBeInTheDocument();

    // Clicking anywhere on the card invokes onOpenDoc
    fireEvent.click(findingCard);
    expect(onOpenDocMock).toHaveBeenCalledWith('doc_46');
  });

  it('validates maximum number of models and disables run button when exceeded', async () => {
    const mockConfig: AiReviewConfigDto = {
      configured: true,
      default_models: ['model1', 'model2'],
      max_models: 4,
      note_cs: '',
    };

    globalThis.fetch = vi.fn(async () => {
      return new Response(JSON.stringify(mockConfig), { status: 200 });
    });

    render(<AiReviewPanel caseId="SYN-0004" onOpenDoc={vi.fn()} />);

    const input = await screen.findByDisplayValue('model1, model2');
    const runBtn = screen.getByRole('button', { name: 'Spustit porovnání modelů' });
    expect(runBtn).toBeEnabled();

    // Enter 5 models (max is 4)
    fireEvent.change(input, { target: { value: 'm1, m2, m3, m4, m5' } });

    expect(screen.getByText(/Lze zvolit nejvýše 4 modely/i)).toBeInTheDocument();
    expect(runBtn).toBeDisabled();
  });
});
