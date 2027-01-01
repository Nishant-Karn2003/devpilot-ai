import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { api, saveToken } from './api';
import App from './App';

vi.mock('@monaco-editor/react', () => ({
  default: ({ value, onChange }: { value: string; onChange: (value: string) => void }) =>
    <textarea aria-label="Source editor" value={value} onChange={event => onChange(event.target.value)} />,
}));

afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks(); });

function renderApp() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><MemoryRouter><App /></MemoryRouter></QueryClientProvider>);
}

function renderWorkspace() {
  saveToken('test-token');
  vi.spyOn(api, 'overview').mockResolvedValue({
    analysis_count: 0,
    severity_distribution: {},
    recent_analyses: [],
    snapshot_note: 'Test snapshot',
  });
  vi.spyOn(api, 'analyses').mockResolvedValue([]);
  vi.spyOn(api, 'health').mockResolvedValue({ llm_configured: false });
  return renderApp();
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
  it('loads and displays public GitHub repository metadata', async () => {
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
    expect(screen.getByText(/does not download repository files/)).toBeInTheDocument();
  });

  it('shows the LeetCode manual-input limitation and opens the source analyzer', async () => {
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
    expect(screen.getByText(/does not fetch or reproduce problem statements/)).toBeInTheDocument();
    expect(resolveProblem).toHaveBeenCalledWith(url);
    fireEvent.click(screen.getByRole('link', { name: 'Review my solution source' }));
    expect(await screen.findByRole('textbox', { name: 'Source editor' })).toHaveValue('');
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
