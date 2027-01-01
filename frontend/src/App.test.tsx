import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { api, saveToken } from './api';
import type { AlgorithmReview, Analysis } from './types';
import App from './App';

vi.mock('@monaco-editor/react', () => ({
  default: ({ value, onChange }: { value: string; onChange: (value: string) => void }) =>
    <textarea aria-label="Source editor" value={value} onChange={event => onChange(event.target.value)} />,
}));

afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks(); });

function renderApp(initialPath = '/') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[initialPath]}><App /></MemoryRouter></QueryClientProvider>);
}

function renderWorkspace(initialPath = '/') {
  saveToken('test-token');
  vi.spyOn(api, 'overview').mockResolvedValue({
    analysis_count: 0,
    severity_distribution: {},
    recent_analyses: [],
    snapshot_note: 'Test snapshot',
  });
  vi.spyOn(api, 'analyses').mockResolvedValue([]);
  vi.spyOn(api, 'health').mockResolvedValue({ llm_configured: false });
  return renderApp(initialPath);
}

describe('authentication screen', () => {
  it('shows login fields and switches to account registration', () => {
    renderApp();
    expect(screen.getByRole('heading', { name: 'Welcome back' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }));
    expect(screen.getByRole('heading', { name: 'Create your workspace' })).toBeInTheDocument();
  });
});

describe('universal input workflow', () => {
  it('explains that a clean repository scan is bounded and offers no recommendations', async () => {
    const report: Analysis = {
      id: 'repository-report',
      status: 'completed',
      language: 'mixed',
      source_name: 'owner/repository',
      mode: 'repository',
      gate_threshold: 'high',
      summary: {
        syntax_valid: true,
        analyzers: ['python-ast', 'source-validator'],
        repository: {
          url: 'https://github.com/owner/repository',
          default_branch: 'main',
          files_analyzed: 8,
          files_available: 9,
          truncated: true,
          analyzer_note: 'Repository configuration is not executed.',
        },
      },
      quality_gate: { passed: true, threshold: 'high', reasons: [], note: 'Static checks are limited.' },
      error_message: null,
      created_at: '2027-01-01T00:00:00Z',
      completed_at: '2027-01-01T00:00:01Z',
      findings: [],
      patch_suggestions: [],
    };
    vi.spyOn(api, 'analysis').mockResolvedValue(report);
    renderWorkspace(`/report/${report.id}`);

    expect(await screen.findByText('No findings in scanned files')).toBeInTheDocument();
    expect(screen.getByText(/No changes are recommended based on this bounded static scan/)).toBeInTheDocument();
    expect(screen.getByText('8 / 9')).toBeInTheDocument();
  });

  it('loads public GitHub repository metadata and offers a source scan', async () => {
    const url = 'https://github.com/Nishant-Karn2003/northstar-productivity';
    vi.spyOn(api, 'classify').mockResolvedValue({
      category: 'github', engine: 'repository', confidence: 0.99, metadata: {}, needs_clarification: false,
    });
    const repository = vi.spyOn(api, 'githubRepository').mockResolvedValue({
      name: 'northstar-productivity',
      full_name: 'Nishant-Karn2003/northstar-productivity',
      description: 'A productivity app',
      primary_language: 'TypeScript',
      private: false,
      default_branch: 'main',
      html_url: url,
      archived: false,
      open_issues: 0,
    });
    renderWorkspace();

    fireEvent.change(screen.getByRole('textbox', { name: 'Universal analysis input' }), { target: { value: url } });
    fireEvent.click(screen.getByRole('button', { name: 'Analyze submission' }));

    expect(await screen.findByRole('heading', { name: 'Nishant-Karn2003/northstar-productivity' })).toBeInTheDocument();
    expect(repository).toHaveBeenCalledWith(url);
    expect(screen.getByRole('button', { name: 'Analyze public source' })).toBeInTheDocument();
    expect(screen.getByText(/up to 12 supported Python\/JavaScript\/TypeScript files/)).toBeInTheDocument();
  });

  it('recognizes LeetCode and routes users to single-solution and comparison analysis', async () => {
    const url = 'https://leetcode.com/problems/two-sum/';
    vi.spyOn(api, 'classify').mockResolvedValue({
      category: 'competitive_programming', engine: 'leetcode', confidence: 0.99, metadata: { url }, needs_clarification: false,
    });
    const resolveProblem = vi.spyOn(api, 'resolveProblem').mockResolvedValue({
      platform: 'leetcode',
      manual_input_required: true,
      message: 'Automatic problem metadata is unavailable for this platform. Open the problem on its source site and paste supported solution source into DevPilot for static checks.',
    });
    renderWorkspace();

    fireEvent.change(screen.getByRole('textbox', { name: 'Universal analysis input' }), { target: { value: url } });
    fireEvent.click(screen.getByRole('button', { name: 'Analyze submission' }));

    expect(await screen.findByRole('heading', { name: 'leetcode problem link detected' })).toBeInTheDocument();
    expect(screen.getByText(/does not fetch problem statements/)).toBeInTheDocument();
    expect(resolveProblem).toHaveBeenCalledWith(url);
    expect(screen.getByRole('link', { name: 'Compare two solutions' })).toHaveAttribute('href', '/compare');
    fireEvent.click(screen.getByRole('link', { name: 'Review one solution' }));
    expect(await screen.findByRole('textbox', { name: 'Source editor' })).toHaveValue('');
    expect(screen.getByText(/Submit a solution for https:\/\/leetcode.com\/problems\/two-sum/)).toBeInTheDocument();
  });

  it('generates and compares two solution reports for the same problem', async () => {
    const url = 'https://leetcode.com/problems/two-sum/';
    vi.spyOn(api, 'classify').mockResolvedValue({
      category: 'competitive_programming', engine: 'leetcode', confidence: 0.99, metadata: { url }, needs_clarification: false,
    });
    vi.spyOn(api, 'resolveProblem').mockResolvedValue({
      platform: 'leetcode',
      manual_input_required: true,
      message: 'Paste supported solution source for static analysis.',
    });
    const makeReport = (id: string, review: AlgorithmReview): Analysis => ({
      id,
      status: 'completed',
      language: 'python',
      source_name: `${id}.py`,
      mode: 'source',
      gate_threshold: 'high',
      summary: { algorithm_review: review, problem_url: url, syntax_valid: true },
      quality_gate: { passed: true },
      error_message: null,
      created_at: '2027-01-01T00:00:00Z',
      completed_at: '2027-01-01T00:00:01Z',
      findings: [],
      patch_suggestions: [],
    });
    const submit = vi.spyOn(api, 'submit')
      .mockResolvedValueOnce(makeReport('solution-a', {
        status: 'analyzed',
        problem_slug: 'two-sum',
        strategy: 'Pairwise search',
        time_complexity: 'O(n^2)',
        space_complexity: 'O(1) auxiliary',
        confidence: 'high',
        assessment: 'Simple but quadratic.',
        recommendation: 'Use a hash map.',
        recommended_time_complexity: 'O(n) expected',
        recommended_space_complexity: 'O(n)',
        recommended_code: 'def two_sum():\n    return []',
      }))
      .mockResolvedValueOnce(makeReport('solution-b', {
        status: 'analyzed',
        problem_slug: 'two-sum',
        strategy: 'Single-pass hash map',
        time_complexity: 'O(n) expected',
        space_complexity: 'O(n) auxiliary',
        confidence: 'high',
        assessment: 'Expected linear time.',
        recommendation: 'Keep lookup before insertion.',
        recommended_time_complexity: 'O(n) expected',
        recommended_space_complexity: 'O(n)',
        recommended_code: null,
      }));
    renderWorkspace();

    fireEvent.change(screen.getByRole('textbox', { name: 'Universal analysis input' }), { target: { value: url } });
    fireEvent.click(screen.getByRole('button', { name: 'Analyze submission' }));
    fireEvent.click(await screen.findByRole('link', { name: 'Compare two solutions' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'LeetCode problem URL' }), { target: { value: url } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Solution A' }), { target: { value: 'def two_sum(nums, target): pass' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Solution B' }), { target: { value: 'def two_sum(nums, target): pass' } });
    fireEvent.click(screen.getByRole('button', { name: 'Analyze and compare' }));

    expect(await screen.findByRole('heading', { name: 'Pairwise search' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Single-pass hash map' })).toBeInTheDocument();
    expect(screen.getByText(/more suitable; the O\(n²\) pairwise solution/)).toBeInTheDocument();
    expect(submit).toHaveBeenCalledTimes(2);
    expect(submit).toHaveBeenNthCalledWith(1, expect.objectContaining({ problem_url: url, file_name: 'solution-a.py' }));
  });

  it('displays official Codeforces metadata and exposes static source review', async () => {
    const url = 'https://codeforces.com/contest/4/problem/A';
    vi.spyOn(api, 'classify').mockResolvedValue({
      category: 'competitive_programming', engine: 'codeforces', confidence: 0.99, metadata: { url }, needs_clarification: false,
    });
    vi.spyOn(api, 'resolveProblem').mockResolvedValue({
      platform: 'Codeforces',
      title: 'Watermelon',
      problem_id: '4A',
      difficulty: 800,
      tags: ['brute force', 'math'],
      official: true,
      rating_source: 'official_codeforces',
    });
    renderWorkspace();

    fireEvent.change(screen.getByRole('textbox', { name: 'Universal analysis input' }), { target: { value: url } });
    fireEvent.click(screen.getByRole('button', { name: 'Analyze submission' }));

    expect(await screen.findByRole('heading', { name: 'Watermelon' })).toBeInTheDocument();
    expect(screen.getByText(/ID 4A · Rating 800/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Review my solution source' })).toBeInTheDocument();
  });

  it('passes pasted Python source into the analyzer instead of replacing it with sample code', async () => {
    const source = 'def add(left, right):\n    return left + right\n';
    vi.spyOn(api, 'classify').mockResolvedValue({
      category: 'source_code', engine: 'code_inspector', confidence: 0.92, metadata: { language: 'python' }, needs_clarification: false,
    });
    renderWorkspace();

    fireEvent.change(screen.getByRole('textbox', { name: 'Universal analysis input' }), { target: { value: source } });
    fireEvent.click(screen.getByRole('button', { name: 'Analyze submission' }));

    const editor = await screen.findByRole('textbox', { name: 'Source editor' });
    expect((editor as HTMLTextAreaElement).value.replace(/\r\n/g, '\n')).toBe(source);
  });
});
