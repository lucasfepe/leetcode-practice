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
  rating?: number | null; // 1-10, from difficulty + acceptance rate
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
  kind: "chat" | "check" | "look" | "quiz_answers";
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
  file: PracticeFile | null;
}

export interface PracticeFile {
  filename: string;
  content: string;
  updated_at: string;
}

export interface User {
  id: number;
  username: string;
  email: string;
  is_admin: boolean;
  disabled: boolean;
  has_password: boolean;
  created_at: string;
  password_set_at: string | null;
  last_login_at: string | null;
}

export interface AdminUser extends User {
  started: number;
  solved: number;
  invite_pending: boolean;
}

export interface InviteResult {
  user: User;
  invite_token: string;
  invite_days: number;
}

export interface CheckRun {
  events: unknown[];
  stderr: string;
  timed_out: boolean;
}

export interface MyProblem extends Progress {
  title: string;
  number: string | null;
  difficulty: string | null;
  rating?: number | null;
  tags: Tag[];
}

export interface Suggestion {
  slug: string;
  number: string | null;
  title: string;
  difficulty: string | null;
  rating?: number | null;
  tags: Tag[];
  score: number;
  reasons: string[];
}

export interface LeaderRow {
  user_id: number;
  username: string;
  points: number;
  points_week: number;
  solved: number;
  solved_week: number;
  started: number;
  first_try: number;
  hardest: number | null;
  checks: number;
  checks_week: number;
  messages: number;
  messages_week: number;
  streak: number;
  last_active: string | null;
}

export interface Leaderboard {
  week_start: string;
  today: string;
  rows: LeaderRow[];
  me: number;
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

// Called when the server says the session is gone (401), so the app can show the sign-in page.
let onSignedOut: () => void = () => undefined;
export function setSignedOutHandler(fn: () => void) {
  onSignedOut = fn;
}

// Views with unsaved work register a flusher; signing out waits for them first.
const flushers = new Set<() => Promise<void>>();
export function registerFlusher(fn: () => Promise<void>) {
  flushers.add(fn);
  return () => {
    flushers.delete(fn);
  };
}
export async function flushAll() {
  await Promise.allSettled([...flushers].map((fn) => fn()));
}

async function request<T>(method: string, url: string, body?: unknown): Promise<T> {
  let resp: Response;
  const headers: Record<string, string> = { "X-Requested-With": "coach" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  try {
    resp = await fetch(url, {
      method,
      headers,
      credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again.");
  }
  const data = await resp.json().catch(() => null);
  if (!resp.ok) {
    let msg = `Request failed (${resp.status})`;
    if (data && typeof data.detail === "string") msg = data.detail;
    else if (data && Array.isArray(data.detail)) msg = data.detail.map((d: { msg: string }) => d.msg).join("; ");
    if (resp.status === 401 && !url.startsWith("/api/auth/")) onSignedOut();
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
  authStatus: () => request<{ has_users: boolean }>("GET", "/api/auth/status"),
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
  saveFile: (slug: string, content: string) =>
    request<{ file: PracticeFile }>("PUT", `/api/practice/${encodeURIComponent(slug)}/file`, { content }),
  practice: (slug: string) => request<PracticeState>("GET", `/api/practice/${encodeURIComponent(slug)}`),
  updatePractice: (slug: string, body: { stage?: number; status?: string; pattern?: string }) =>
    request<PracticeState>("PATCH", `/api/practice/${encodeURIComponent(slug)}`, body),
  chat: (slug: string, text: string, look = false) =>
    request<PracticeState>("POST", `/api/practice/${encodeURIComponent(slug)}/chat`, { text, look }),
  check: (slug: string, content: string, run: CheckRun, review = true) =>
    request<PracticeState>("POST", `/api/practice/${encodeURIComponent(slug)}/check`, { content, ...run, review }),
  answerQuiz: (id: number, question: number, option: number) =>
    request<{ answers: Record<string, number> }>("POST", `/api/quiz/${id}/answer`, { question, option }),
  submitQuiz: (id: number) => request<PracticeState>("POST", `/api/quiz/${id}/submit`),
  dashboard: () => request<Dashboard>("GET", "/api/dashboard"),
  leaderboard: () => request<Leaderboard>("GET", "/api/leaderboard"),
  suggest: (refresh = false) =>
    request<{ suggestions: Suggestion[]; error: string | null; learned_patterns: string[] }>(
      "GET",
      `/api/suggest${q({ refresh })}`,
    ),
  setLearned: (patterns: string[]) =>
    request<{ learned_patterns: string[] }>("PUT", "/api/settings/learned_patterns", { patterns }),

  // accounts
  me: () => request<{ user: User }>("GET", "/api/auth/me"),
  login: (username: string, password: string) =>
    request<{ user: User }>("POST", "/api/auth/login", { username, password }),
  logout: () => request<{ ok: boolean }>("POST", "/api/auth/logout"),
  inviteInfo: (token: string) =>
    request<{ username: string; email: string; has_password: boolean }>("POST", "/api/auth/invite/check", { token }),
  acceptInvite: (token: string, password: string) =>
    request<{ user: User }>("POST", "/api/auth/invite/accept", { token, password }),

  // admin
  users: () => request<{ users: AdminUser[]; invite_days: number }>("GET", "/api/admin/users"),
  createUser: (username: string, email: string, is_admin: boolean) =>
    request<InviteResult>("POST", "/api/admin/users", { username, email, is_admin }),
  newInvite: (id: number) => request<InviteResult>("POST", `/api/admin/users/${id}/invite`),
  updateUser: (id: number, body: { disabled?: boolean; is_admin?: boolean }) =>
    request<{ user: User }>("PATCH", `/api/admin/users/${id}`, body),
};

export const inviteLink = (token: string) => `${window.location.origin}/set-password#token=${token}`;
