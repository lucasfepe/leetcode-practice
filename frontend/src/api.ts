export interface Tag {
  name: string;
  slug: string;
}

export interface ProgressSummary {
  slug: string;
  status: "in_progress" | "solved";
  stage: number;
  attempts: number;
}

export interface ProblemSummary {
  slug: string;
  number: string | null;
  title: string;
  difficulty: string | null;
  paid_only: boolean;
  ac_rate: number | null;
  tags: Tag[];
  progress?: ProgressSummary | null;
}

export interface Example {
  input: string;
  output: string;
  explanation: string | null;
}

export interface Problem extends ProblemSummary {
  statement: string | null;
  examples: Example[];
  constraints: string | null;
  follow_up: string | null;
  source: "leetcode" | "manual";
  examples_raw?: string | null;
}

export interface Progress {
  slug: string;
  file: string;
  status: "in_progress" | "solved";
  stage: number;
  attempts: number;
  pattern: string | null;
  started_at: string;
  solved_at: string | null;
  updated_at: string;
}

export interface QuizOption {
  text: string;
  explanation: string;
}

export interface QuizQuestion {
  question: string;
  options: QuizOption[];
  correct_index: number;
}

export interface Quiz {
  id: number;
  payload: { title: string; questions: QuizQuestion[] };
  answers: Record<string, number>;
}

export interface Message {
  id: number;
  role: "user" | "assistant";
  kind: "chat" | "check" | "quiz_answers";
  text: string;
  stage: number | null;
  created_at: string;
  quiz: Quiz | null;
}

export interface AssertResult {
  line: number;
  source: string;
  status: "passed" | "failed" | "error";
  actual?: string;
  expected?: string;
  message?: string;
  error?: string;
}

export interface Slip {
  kind: string;
  line: number;
  detail: string;
}

export interface CheckResult {
  asserts: AssertResult[];
  passed: number;
  failed: number;
  errored: number;
  syntax_error: { line: number; offset: number; msg: string; text: string } | null;
  setup_error: { error: string } | null;
  statement_error: { line: number; source: string; error: string } | null;
  no_main: boolean;
  stdout: string;
  stderr: string;
  timed_out: boolean;
  timeout_seconds: number;
  running_line: number | null;
  all_passed: boolean;
  slips: Slip[];
}

export interface PracticeState {
  problem: Problem;
  progress: Progress;
  messages: Message[];
  last_check: { id: number; created_at: string; result: CheckResult } | null;
  slips: { kind: string; detail: string; source: string; created_at: string }[];
  stages: Record<string, string>;
  slip_kinds: Record<string, string>;
  coach_error?: string | null;
  file_created?: boolean;
  opened_in_vscode?: boolean;
}

export interface MyProblem extends Progress {
  title: string;
  number: string | null;
  difficulty: string | null;
  tags: Tag[];
}

export interface Suggestion {
  slug: string;
  number: string | null;
  title: string;
  difficulty: string | null;
  tags: Tag[];
  score: number;
  reasons: string[];
}

export interface Dashboard {
  totals: { started: number; solved: number; checks: number };
  topics: { topic: string; solved: number; started: number }[];
  slips: { kind: string; label: string; count: number }[];
  recent_slips: { kind: string; detail: string; source: string; created_at: string; title: string }[];
  patterns: { pattern: string; count: number }[];
  learned_patterns: string[];
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(method: string, url: string, body?: unknown): Promise<T> {
  let resp: Response;
  try {
    resp = await fetch(url, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "The app server is not running. Start it with start.ps1 or start.sh.");
  }
  const data = await resp.json().catch(() => null);
  if (!resp.ok) {
    let msg = `Request failed (${resp.status})`;
    if (data && typeof data.detail === "string") msg = data.detail;
    else if (data && Array.isArray(data.detail)) msg = data.detail.map((d: { msg: string }) => d.msg).join("; ");
    throw new ApiError(resp.status, msg);
  }
  return data as T;
}

const q = (params: Record<string, string | number | boolean | undefined | null>) => {
  const s = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") s.set(k, String(v));
  const str = s.toString();
  return str ? `?${str}` : "";
};

export const api = {
  health: () => request<{ coach_available: boolean; model: string; run_timeout: number }>("GET", "/api/health"),
  tags: () => request<{ tags: Tag[]; source: string; error?: string }>("GET", "/api/tags"),
  problems: (p: { difficulty?: string; tag?: string; search?: string; skip?: number; limit?: number }) =>
    request<{ source: string; error: string | null; total: number; hidden_paid: number; questions: ProblemSummary[] }>(
      "GET",
      `/api/problems${q(p)}`,
    ),
  fetchProblem: (query: string, refresh = false) =>
    request<{ problem: Problem; progress: Progress | null }>("POST", "/api/problems/fetch", { query, refresh }),
  manualProblem: (body: {
    title: string;
    number?: string;
    difficulty?: string;
    statement: string;
    examples: string;
    method: string;
    params: string;
    tags: string[];
  }) => request<PracticeState>("POST", "/api/problems/manual", body),
  myProblems: () => request<{ problems: MyProblem[] }>("GET", "/api/practice"),
  start: (slug: string) => request<PracticeState>("POST", `/api/practice/${encodeURIComponent(slug)}/start`),
  open: (slug: string) =>
    request<{ opened_in_vscode: boolean }>("POST", `/api/practice/${encodeURIComponent(slug)}/open`),
  practice: (slug: string) => request<PracticeState>("GET", `/api/practice/${encodeURIComponent(slug)}`),
  updatePractice: (slug: string, body: { stage?: number; status?: string; pattern?: string }) =>
    request<PracticeState>("PATCH", `/api/practice/${encodeURIComponent(slug)}`, body),
  chat: (slug: string, text: string) =>
    request<PracticeState>("POST", `/api/practice/${encodeURIComponent(slug)}/chat`, { text }),
  check: (slug: string) => request<PracticeState>("POST", `/api/practice/${encodeURIComponent(slug)}/check`),
  answerQuiz: (id: number, question: number, option: number) =>
    request<{ answers: Record<string, number> }>("POST", `/api/quiz/${id}/answer`, { question, option }),
  submitQuiz: (id: number) => request<PracticeState>("POST", `/api/quiz/${id}/submit`),
  dashboard: () => request<Dashboard>("GET", "/api/dashboard"),
  suggest: (refresh = false) =>
    request<{ suggestions: Suggestion[]; error: string | null; learned_patterns: string[] }>(
      "GET",
      `/api/suggest${q({ refresh })}`,
    ),
  setLearned: (patterns: string[]) =>
    request<{ learned_patterns: string[] }>("PUT", "/api/settings/learned_patterns", { patterns }),
};
