export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export interface EligibilityCriteria {
  min_turnover_lakhs: number | null;
  min_experience_years: number | null;
  msme_exemption: boolean;
  startup_exemption: boolean;
  required_certifications: string[];
  required_documents: string[];
  technical_requirements: string[];
  past_performance_clause: string | null;
}

export interface Tender {
  tender_id: string;
  title: string;
  portal_source: string;
  department: string | null;
  state: string | null;
  estimated_value_lakhs: number | null;
  emd_amount_inr: number | null;
  closing_date: string | null;
  total_pages: number;
  total_chunks: number;
  doc_type: string;
  eligibility: EligibilityCriteria;
  summary: string | null;
  created_at: string;
}

export interface BusinessProfile {
  profile_id: string;
  company_name: string;
  annual_turnover_lakhs: number;
  years_of_experience: number;
  is_msme: boolean;
  is_startup: boolean;
  certifications: string[];
  available_documents: string[];
  preferred_states: string[];
  domain_keywords: string[];
  updated_at?: string;
}

export interface Recommendation {
  tender_id: string;
  title: string;
  department: string | null;
  state: string | null;
  closing_date: string | null;
  estimated_value_lakhs: number | null;
  match_score: number;
  status: "Eligible" | "Partial Match" | "Not Eligible";
  reasons: string[];
  missing_documents: string[];
  gaps: string[];
}

export interface ChecklistItem {
  item: string;
  category: string;
  status: "Ready" | "Missing" | "Exempted (MSME)" | "Verify";
  note?: string | null;
}

export interface BidReadinessChecklist {
  tender_id: string;
  tender_title: string;
  readiness_score: number;
  overall_status: string;
  items: ChecklistItem[];
}

export interface Citation {
  tender_id: string;
  tender_title: string;
  page_number: number;
  doc_type: string;
  score: number;
  snippet: string;
}

export interface RagQueryResponse {
  answer: string;
  sub_queries: string[];
  strategy: string;
  citations: Citation[];
}

export interface AlertItem {
  alert_id: string;
  tender_id: string;
  tender_title: string;
  closing_date: string;
  days_remaining: number;
  severity: "critical" | "warning" | "info";
  message: string;
  created_at: string;
}

async function handleRes<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "API request failed");
  }
  return res.json();
}

export async function fetchHealth() {
  const res = await fetch(`${API_BASE}/api/health`);
  return handleRes<{ status: string; mongodb: string; tenders: number; indexed_chunks: number }>(res);
}

export async function fetchTenders(params?: { state?: string; msme_only?: boolean; search?: string }) {
  const q = new URLSearchParams();
  if (params?.state && params.state !== "All") q.set("state", params.state);
  if (params?.msme_only) q.set("msme_only", "true");
  if (params?.search) q.set("search", params.search);
  const res = await fetch(`${API_BASE}/api/tenders?${q.toString()}`);
  return handleRes<Tender[]>(res);
}

export async function uploadTenderPdfs(files: File[]) {
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  const res = await fetch(`${API_BASE}/api/tenders/upload`, {
    method: "POST",
    body: form,
  });
  return handleRes<Tender[]>(res);
}

export async function deleteTender(tenderId: string) {
  const res = await fetch(`${API_BASE}/api/tenders/${tenderId}`, {
    method: "DELETE",
  });
  return handleRes<{ status: string }>(res);
}

export async function seedDemoTenders() {
  const res = await fetch(`${API_BASE}/api/tenders/seed-demo`, {
    method: "POST",
  });
  return handleRes<{ status: string; inserted_tenders: number }>(res);
}

export async function syncLiveTenders(keyword = "") {
  const q = new URLSearchParams();
  if (keyword.trim()) q.set("keyword", keyword.trim());
  const res = await fetch(`${API_BASE}/api/tenders/sync-live?${q.toString()}`, {
    method: "POST",
  });
  return handleRes<{ status: string; fetched: number; inserted: number; note?: string }>(res);
}

export async function fetchRecommendations() {
  const res = await fetch(`${API_BASE}/api/recommendations`);
  return handleRes<Recommendation[]>(res);
}

export async function fetchChecklist(tenderId: string) {
  const res = await fetch(`${API_BASE}/api/tenders/${tenderId}/checklist`);
  return handleRes<BidReadinessChecklist>(res);
}

export async function compareTenders(tenderIds: string[]) {
  const res = await fetch(`${API_BASE}/api/tenders/compare`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tender_ids: tenderIds }),
  });
  return handleRes<{ tenders: Tender[] }>(res);
}

export async function fetchProfile() {
  const res = await fetch(`${API_BASE}/api/profile`);
  return handleRes<BusinessProfile>(res);
}

export async function saveProfile(profile: BusinessProfile) {
  const res = await fetch(`${API_BASE}/api/profile`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(profile),
  });
  return handleRes<BusinessProfile>(res);
}

export async function queryRag(payload: {
  query: string;
  tender_ids?: string[];
  use_decomposition?: boolean;
  use_reranker?: boolean;
}) {
  const res = await fetch(`${API_BASE}/api/rag/query`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleRes<RagQueryResponse>(res);
}

export async function fetchAlerts() {
  const res = await fetch(`${API_BASE}/api/alerts`);
  return handleRes<AlertItem[]>(res);
}
