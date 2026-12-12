"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRightLeft,
  Bell,
  Bot,
  Building2,
  CheckCircle2,
  ClipboardCheck,
  FileText,
  Filter,
  Globe,
  Loader2,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
  X,
  XCircle,
} from "lucide-react";
import {
  AlertItem,
  BidReadinessChecklist,
  BusinessProfile,
  compareTenders,
  deleteTender,
  fetchAlerts,
  fetchChecklist,
  fetchHealth,
  fetchProfile,
  fetchRecommendations,
  fetchTenders,
  queryRag,
  RagQueryResponse,
  Recommendation,
  saveProfile,
  seedDemoTenders,
  syncLiveTenders,
  Tender,
  uploadTenderPdfs,
} from "@/lib/api";

type TabId = "tenders" | "assistant" | "compare" | "profile";

interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  rag?: RagQueryResponse;
}

export default function TenderLensDashboard() {
  const [activeTab, setActiveTab] = useState<TabId>("tenders");
  const [tenders, setTenders] = useState<Tender[]>([]);
  const [recommendations, setRecommendations] = useState<Recommendation[]>([]);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [profile, setProfile] = useState<BusinessProfile | null>(null);
  const [health, setHealth] = useState<{ status: string; tenders: number; indexed_chunks: number } | null>(null);

  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [seeding, setSeeding] = useState(false);
  const [syncingLive, setSyncingLive] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  // Filters
  const [searchQuery, setSearchQuery] = useState("");
  const [msmeOnly, setMsmeOnly] = useState(false);

  // Checklist modal
  const [checklist, setChecklist] = useState<BidReadinessChecklist | null>(null);
  const [checklistLoading, setChecklistLoading] = useState(false);

  // Compare state
  const [selectedCompareIds, setSelectedCompareIds] = useState<string[]>([]);
  const [comparedTenders, setComparedTenders] = useState<Tender[]>([]);
  const [comparing, setComparing] = useState(false);

  // RAG Chat state
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([
    {
      role: "assistant",
      content:
        "Ask me anything about your uploaded government tenders—eligibility, turnover limits, EMD exemptions, required documents, or side-by-side comparisons. Every answer includes exact page-level citations.",
    },
  ]);
  const [chatInput, setChatInput] = useState("");
  const [chatLoading, setChatLoading] = useState(false);
  const [ragTenderFilter, setRagTenderFilter] = useState<string[]>([]);
  const [useDecomposition, setUseDecomposition] = useState(true);
  const [useReranker, setUseReranker] = useState(true);

  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const showToast = (msg: string) => {
    setToastMsg(msg);
    setTimeout(() => setToastMsg(null), 4000);
  };

  const loadAll = async () => {
    try {
      setErrorMsg(null);
      const [h, t, r, a, p] = await Promise.all([
        fetchHealth(),
        fetchTenders(),
        fetchRecommendations(),
        fetchAlerts(),
        fetchProfile(),
      ]);
      setHealth(h);
      setTenders(t);
      setRecommendations(r);
      setAlerts(a);
      setProfile(p);
      if (t.length >= 2 && selectedCompareIds.length === 0) {
        setSelectedCompareIds([t[0].tender_id, t[1].tender_id]);
      }
    } catch (err) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : "Cannot connect to FastAPI backend on http://localhost:8000"
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const recById = useMemo(() => {
    const map: Record<string, Recommendation> = {};
    recommendations.forEach((r) => {
      map[r.tender_id] = r;
    });
    return map;
  }, [recommendations]);

  const filteredTenders = useMemo(() => {
    return tenders
      .filter((t) => {
        if (msmeOnly && !t.eligibility?.msme_exemption) return false;
        if (searchQuery.trim()) {
          const q = searchQuery.toLowerCase();
          return (
            t.title.toLowerCase().includes(q) ||
            (t.department || "").toLowerCase().includes(q) ||
            (t.state || "").toLowerCase().includes(q) ||
            t.tender_id.toLowerCase().includes(q)
          );
        }
        return true;
      })
      .sort((a, b) => {
        const sa = recById[a.tender_id]?.match_score ?? 0;
        const sb = recById[b.tender_id]?.match_score ?? 0;
        return sb - sa;
      });
  }, [tenders, msmeOnly, searchQuery, recById]);

  const handleFileUpload = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    setErrorMsg(null);
    try {
      const created = await uploadTenderPdfs(Array.from(files));
      showToast(`Indexed ${created.length} tender PDF(s) with page-level citations.`);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to upload PDF");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleSeedDemo = async () => {
    setSeeding(true);
    setErrorMsg(null);
    try {
      const res = await seedDemoTenders();
      showToast(
        res.inserted_tenders > 0
          ? `Loaded ${res.inserted_tenders} real-style Indian GeM/CPPP demo tenders.`
          : "Demo tenders are already loaded."
      );
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load demo tenders");
    } finally {
      setSeeding(false);
    }
  };

  const handleSyncLive = async () => {
    setSyncingLive(true);
    setErrorMsg(null);
    try {
      const res = await syncLiveTenders(searchQuery);
      if (res.status === "synced") {
        showToast(`Synced ${res.inserted} new live GeM tender(s) (${res.fetched} fetched).`);
        await loadAll();
      } else {
        setErrorMsg(res.note || "No live tenders returned from GeM.");
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Live GeM sync failed");
    } finally {
      setSyncingLive(false);
    }
  };

  const handleDeleteTender = async (tenderId: string) => {
    try {
      await deleteTender(tenderId);
      showToast(`Removed tender ${tenderId}`);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed");
    }
  };

  const handleOpenChecklist = async (tenderId: string) => {
    setChecklistLoading(true);
    try {
      const data = await fetchChecklist(tenderId);
      setChecklist(data);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not load checklist");
    } finally {
      setChecklistLoading(false);
    }
  };

  const handleCompare = async () => {
    if (selectedCompareIds.length < 2) {
      setErrorMsg("Select at least 2 tenders to compare.");
      return;
    }
    setComparing(true);
    setErrorMsg(null);
    try {
      const res = await compareTenders(selectedCompareIds);
      setComparedTenders(res.tenders);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Comparison failed");
    } finally {
      setComparing(false);
    }
  };

  const handleSendChat = async (customQuery?: string) => {
    const q = (customQuery ?? chatInput).trim();
    if (!q || chatLoading) return;
    setChatInput("");
    setChatMessages((prev) => [...prev, { role: "user", content: q }]);
    setChatLoading(true);
    try {
      const res = await queryRag({
        query: q,
        tender_ids: ragTenderFilter.length > 0 ? ragTenderFilter : undefined,
        use_decomposition: useDecomposition,
        use_reranker: useReranker,
      });
      setChatMessages((prev) => [
        ...prev,
        { role: "assistant", content: res.answer, rag: res },
      ]);
    } catch (err) {
      setChatMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: `Error: ${err instanceof Error ? err.message : "RAG query failed"}`,
        },
      ]);
    } finally {
      setChatLoading(false);
    }
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!profile) return;
    try {
      const saved = await saveProfile(profile);
      setProfile(saved);
      showToast("Business profile saved! Tender match scores updated.");
      const recs = await fetchRecommendations();
      setRecommendations(recs);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save profile");
    }
  };

  const statusBadge = (status?: string) => {
    if (status === "Eligible") {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700 ring-1 ring-emerald-600/20">
          <CheckCircle2 className="h-3.5 w-3.5" /> Eligible
        </span>
      );
    }
    if (status === "Partial Match") {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-700 ring-1 ring-amber-600/20">
          <AlertTriangle className="h-3.5 w-3.5" /> Partial Match
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-700 ring-1 ring-rose-600/20">
        <XCircle className="h-3.5 w-3.5" /> Not Eligible
      </span>
    );
  };

  return (
    <div className="min-h-screen flex flex-col bg-slate-50">
      {/* Top Navbar */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-lg font-bold tracking-tight text-slate-900">
                TenderLens
              </h1>
              <p className="text-xs text-slate-500">
                AI Tender Intelligence & Bid Assistant for Indian MSMEs
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {health && (
              <div className="hidden sm:flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs text-slate-600">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                <span>{health.tenders} Tenders</span>
                <span className="text-slate-300">•</span>
                <span>{health.indexed_chunks} RAG Chunks</span>
              </div>
            )}
            <button
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
            >
              {uploading ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Upload className="h-4 w-4" />
              )}
              {uploading ? "Indexing PDF..." : "Upload Tender PDF"}
            </button>
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf"
              multiple
              className="hidden"
              onChange={(e) => handleFileUpload(e.target.files)}
            />
          </div>
        </div>

        {/* Navigation Tabs */}
        <div className="mx-auto flex max-w-7xl gap-1 px-4 sm:px-6">
          {[
            { id: "tenders", label: "Tenders & Matches", icon: FileText },
            { id: "assistant", label: "AI Bid Assistant", icon: Bot },
            { id: "compare", label: "Compare Tenders", icon: ArrowRightLeft },
            { id: "profile", label: "My MSME Profile", icon: Building2 },
          ].map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id as TabId)}
                className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition-colors cursor-pointer ${
                  active
                    ? "border-indigo-600 text-indigo-600"
                    : "border-transparent text-slate-500 hover:text-slate-800"
                }`}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
              </button>
            );
          })}
        </div>
      </header>

      {/* Alerts & Toast */}
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
        {toastMsg && (
          <div className="mb-4 flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
            <span className="flex items-center gap-2 font-medium">
              <CheckCircle2 className="h-4 w-4" /> {toastMsg}
            </span>
            <button onClick={() => setToastMsg(null)}>
              <X className="h-4 w-4" />
            </button>
          </div>
        )}

        {errorMsg && (
          <div className="mb-4 flex items-center justify-between rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            <span className="flex items-center gap-2 font-medium">
              <AlertTriangle className="h-4 w-4" /> {errorMsg}
            </span>
            <button onClick={() => setErrorMsg(null)}>
              <X className="h-4 w-4" />
            </button>
          </div>
        )}

        {/* TAB 1: TENDERS & MATCHES */}
        {activeTab === "tenders" && (
          <div className="space-y-6">
            {/* Deadline Alerts Strip */}
            {alerts.length > 0 && (
              <div className="rounded-2xl border border-amber-200 bg-gradient-to-r from-amber-50 to-orange-50 p-4">
                <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-amber-900">
                  <Bell className="h-4 w-4 text-amber-600" />
                  Upcoming Tender Deadlines ({alerts.length})
                </div>
                <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {alerts.slice(0, 3).map((a) => (
                    <div
                      key={a.alert_id}
                      className="flex items-start justify-between rounded-xl bg-white/80 px-3 py-2 text-xs shadow-xs ring-1 ring-amber-200/70"
                    >
                      <div className="pr-2">
                        <p className="font-semibold text-slate-800 line-clamp-1">
                          {a.tender_title}
                        </p>
                        <p
                          className={
                            a.severity === "critical"
                              ? "font-medium text-rose-600"
                              : "text-amber-700"
                          }
                        >
                          {a.message}
                        </p>
                      </div>
                      <span className="shrink-0 rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
                        {a.tender_id}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Search & Filter Bar */}
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex flex-1 items-center gap-3">
                <div className="relative flex-1 max-w-md">
                  <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                  <input
                    type="text"
                    placeholder="Search tenders by title, department, state, or ID..."
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    className="w-full rounded-xl border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
                  />
                </div>
                <button
                  onClick={() => setMsmeOnly(!msmeOnly)}
                  className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-sm font-medium transition cursor-pointer ${
                    msmeOnly
                      ? "border-indigo-600 bg-indigo-50 text-indigo-700"
                      : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  <Filter className="h-4 w-4" />
                  MSME Exempted
                </button>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  onClick={handleSyncLive}
                  disabled={syncingLive}
                  className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-3.5 py-2 text-sm font-medium text-white shadow-xs hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
                >
                  {syncingLive ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Globe className="h-4 w-4" />
                  )}
                  {syncingLive ? "Syncing GeM..." : "Sync Live GeM Tenders"}
                </button>
                <button
                  onClick={handleSeedDemo}
                  disabled={seeding}
                  className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
                >
                  {seeding ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Sparkles className="h-4 w-4 text-indigo-600" />
                  )}
                  Load Demo Tenders
                </button>
              </div>
            </div>

            {/* Tender Cards */}
            {loading ? (
              <div className="flex items-center justify-center py-20 text-slate-500">
                <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading tenders...
              </div>
            ) : filteredTenders.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-12 text-center">
                <FileText className="mx-auto mb-3 h-10 w-10 text-slate-400" />
                <h3 className="text-base font-semibold text-slate-800">
                  No tenders loaded yet
                </h3>
                <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">
                  Upload any government tender PDF (GeM, CPPP, or State portal) or load our 3 realistic Indian demo tenders to see eligibility matching and citations.
                </p>
                <div className="mt-5 flex justify-center gap-3">
                  <button
                    onClick={() => fileInputRef.current?.click()}
                    className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 cursor-pointer"
                  >
                    Upload Tender PDF
                  </button>
                  <button
                    onClick={handleSeedDemo}
                    className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
                  >
                    Load Demo Tenders
                  </button>
                </div>
              </div>
            ) : (
              <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
                {filteredTenders.map((t) => {
                  const rec = recById[t.tender_id];
                  return (
                    <div
                      key={t.tender_id}
                      className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-xs transition hover:shadow-md"
                    >
                      <div>
                        <div className="mb-3 flex items-start justify-between gap-2">
                          <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-xs font-medium text-slate-700">
                            {t.portal_source} · {t.tender_id}
                          </span>
                          {statusBadge(rec?.status)}
                        </div>

                        <h3 className="text-base font-semibold text-slate-900 line-clamp-2">
                          {t.title}
                        </h3>
                        <p className="mt-1 text-xs text-slate-500">
                          {t.department || "Government Dept"} • {t.state || "All India"}
                        </p>

                        {t.summary && (
                          <p className="mt-3 text-xs leading-relaxed text-slate-600 line-clamp-3">
                            {t.summary}
                          </p>
                        )}

                        {/* Key Metrics */}
                        <div className="mt-4 grid grid-cols-2 gap-2 rounded-xl bg-slate-50 p-3 text-xs">
                          <div>
                            <span className="text-slate-400">Est. Value</span>
                            <p className="font-semibold text-slate-800">
                              {t.estimated_value_lakhs
                                ? `₹${t.estimated_value_lakhs} L`
                                : "N/A"}
                            </p>
                          </div>
                          <div>
                            <span className="text-slate-400">Min Turnover</span>
                            <p className="font-semibold text-slate-800">
                              {t.eligibility?.min_turnover_lakhs
                                ? `₹${t.eligibility.min_turnover_lakhs} L`
                                : "None"}
                            </p>
                          </div>
                          <div>
                            <span className="text-slate-400">Closing Date</span>
                            <p className="font-semibold text-slate-800">
                              {t.closing_date || "Check PDF"}
                            </p>
                          </div>
                          <div>
                            <span className="text-slate-400">Match Score</span>
                            <p className="font-semibold text-indigo-600">
                              {rec ? `${rec.match_score}% Fit` : "—"}
                            </p>
                          </div>
                        </div>

                        {/* Missing Docs / Gaps */}
                        {rec && rec.gaps.length > 0 && (
                          <div className="mt-3 rounded-lg bg-rose-50/70 px-3 py-2 text-xs text-rose-700">
                            <span className="font-semibold">Gaps: </span>
                            {rec.gaps[0]}
                            {rec.gaps.length > 1 && ` (+${rec.gaps.length - 1} more)`}
                          </div>
                        )}
                        {t.eligibility?.msme_exemption && (
                          <div className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-emerald-700">
                            <ShieldCheck className="h-3.5 w-3.5" /> MSME EMD/Turnover Relaxation Available
                          </div>
                        )}
                      </div>

                      {/* Card Actions */}
                      <div className="mt-5 flex items-center justify-between gap-2 border-t border-slate-100 pt-3">
                        <button
                          onClick={() => handleOpenChecklist(t.tender_id)}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 cursor-pointer"
                        >
                          <ClipboardCheck className="h-3.5 w-3.5" />
                          Bid Checklist
                        </button>
                        <div className="flex items-center gap-1">
                          <button
                            onClick={() => {
                              setRagTenderFilter([t.tender_id]);
                              setActiveTab("assistant");
                            }}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
                          >
                            <Bot className="h-3.5 w-3.5" /> Ask AI
                          </button>
                          <button
                            onClick={() => handleDeleteTender(t.tender_id)}
                            title="Delete tender"
                            className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600 cursor-pointer"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* TAB 2: AI BID ASSISTANT (ADVANCED RAG) */}
        {activeTab === "assistant" && (
          <div className="grid gap-6 lg:grid-cols-4">
            {/* Left RAG Controls */}
            <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-4 h-fit">
              <h3 className="text-sm font-semibold text-slate-900">
                Advanced RAG Controls
              </h3>

              <div className="space-y-2 text-xs">
                <label className="flex items-center justify-between cursor-pointer">
                  <span className="text-slate-700 font-medium">Query Decomposition</span>
                  <input
                    type="checkbox"
                    checked={useDecomposition}
                    onChange={(e) => setUseDecomposition(e.target.checked)}
                    className="h-4 w-4 accent-indigo-600"
                  />
                </label>
                <label className="flex items-center justify-between cursor-pointer">
                  <span className="text-slate-700 font-medium">Cross-Encoder Reranker</span>
                  <input
                    type="checkbox"
                    checked={useReranker}
                    onChange={(e) => setUseReranker(e.target.checked)}
                    className="h-4 w-4 accent-indigo-600"
                  />
                </label>
              </div>

              <div className="border-t border-slate-100 pt-3">
                <p className="mb-2 text-xs font-semibold text-slate-700">
                  Metadata Filter (Tenders)
                </p>
                <div className="space-y-1.5 max-h-48 overflow-y-auto">
                  {tenders.map((t) => {
                    const checked = ragTenderFilter.includes(t.tender_id);
                    return (
                      <label
                        key={t.tender_id}
                        className="flex items-start gap-2 text-xs text-slate-600 cursor-pointer"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => {
                            setRagTenderFilter((prev) =>
                              checked
                                ? prev.filter((id) => id !== t.tender_id)
                                : [...prev, t.tender_id]
                            );
                          }}
                          className="mt-0.5 accent-indigo-600"
                        />
                        <span className="line-clamp-2">{t.title}</span>
                      </label>
                    );
                  })}
                </div>
                {ragTenderFilter.length > 0 && (
                  <button
                    onClick={() => setRagTenderFilter([])}
                    className="mt-2 text-xs font-medium text-indigo-600 hover:underline cursor-pointer"
                  >
                    Clear filter (search all)
                  </button>
                )}
              </div>

              <div className="border-t border-slate-100 pt-3">
                <p className="mb-2 text-xs font-semibold text-slate-700">
                  Quick Questions
                </p>
                <div className="space-y-1.5">
                  {[
                    "Which tenders offer MSME EMD exemption and what documents are needed?",
                    "Compare turnover and experience requirements across all tenders.",
                    "What are the exact technical specs for the Smart Classroom panels?",
                  ].map((q) => (
                    <button
                      key={q}
                      onClick={() => handleSendChat(q)}
                      className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 text-left text-xs text-slate-700 hover:bg-indigo-50 hover:border-indigo-200 cursor-pointer"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            {/* Right Chat Panel */}
            <div className="lg:col-span-3 flex flex-col rounded-2xl border border-slate-200 bg-white shadow-xs h-[72vh]">
              <div className="flex-1 overflow-y-auto p-5 space-y-5">
                {chatMessages.map((m, idx) => (
                  <div
                    key={idx}
                    className={`flex ${
                      m.role === "user" ? "justify-end" : "justify-start"
                    }`}
                  >
                    <div
                      className={`max-w-3xl rounded-2xl px-4 py-3 text-sm ${
                        m.role === "user"
                          ? "bg-indigo-600 text-white"
                          : "bg-slate-50 text-slate-800 border border-slate-200"
                      }`}
                    >
                      <div className="whitespace-pre-wrap leading-relaxed">
                        {m.content}
                      </div>

                      {m.rag && (
                        <div className="mt-4 space-y-3 border-t border-slate-200 pt-3">
                          <div className="flex flex-wrap items-center gap-2 text-[11px]">
                            <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-semibold text-indigo-700">
                              {m.rag.strategy}
                            </span>
                            {m.rag.sub_queries.length > 1 && (
                              <span className="text-slate-500">
                                Sub-queries: {m.rag.sub_queries.join(" | ")}
                              </span>
                            )}
                          </div>

                          {m.rag.citations.length > 0 && (
                            <div>
                              <p className="mb-1.5 text-xs font-semibold text-slate-700">
                                Page-Level Citations ({m.rag.citations.length})
                              </p>
                              <div className="grid gap-2 sm:grid-cols-2">
                                {m.rag.citations.map((c, cIdx) => (
                                  <div
                                    key={cIdx}
                                    className="rounded-xl border border-slate-200 bg-white p-2.5 text-xs"
                                  >
                                    <div className="flex items-center justify-between font-semibold text-indigo-700">
                                      <span className="truncate pr-2">
                                        {c.tender_title}
                                      </span>
                                      <span className="shrink-0 rounded bg-indigo-50 px-1.5 py-0.5 text-[10px]">
                                        Page {c.page_number}
                                      </span>
                                    </div>
                                    <p className="mt-1 text-[11px] text-slate-500 line-clamp-2">
                                      {c.snippet}
                                    </p>
                                  </div>
                                ))}
                              </div>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
                {chatLoading && (
                  <div className="flex items-center gap-2 text-sm text-slate-500">
                    <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
                    Running Hybrid Search + Reranking + Gemini...
                  </div>
                )}
              </div>

              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleSendChat();
                }}
                className="flex items-center gap-2 border-t border-slate-200 p-3"
              >
                <input
                  type="text"
                  placeholder="Ask about eligibility, EMD, turnover, or compare tenders..."
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  className="flex-1 rounded-xl border border-slate-200 px-4 py-2.5 text-sm outline-none focus:border-indigo-500"
                />
                <button
                  type="submit"
                  disabled={chatLoading || !chatInput.trim()}
                  className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
                >
                  <Send className="h-4 w-4" /> Send
                </button>
              </form>
            </div>
          </div>
        )}

        {/* TAB 3: COMPARE TENDERS */}
        {activeTab === "compare" && (
          <div className="space-y-5">
            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <h2 className="text-base font-semibold text-slate-900">
                    Compare Multiple Tenders Side-by-Side
                  </h2>
                  <p className="text-xs text-slate-500">
                    Select 2 or more tenders to compare financial, eligibility, and document requirements.
                  </p>
                </div>
                <button
                  onClick={handleCompare}
                  disabled={comparing || selectedCompareIds.length < 2}
                  className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
                >
                  {comparing ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <ArrowRightLeft className="h-4 w-4" />
                  )}
                  Compare Selected ({selectedCompareIds.length})
                </button>
              </div>

              <div className="mt-4 flex flex-wrap gap-2">
                {tenders.map((t) => {
                  const selected = selectedCompareIds.includes(t.tender_id);
                  return (
                    <button
                      key={t.tender_id}
                      onClick={() =>
                        setSelectedCompareIds((prev) =>
                          selected
                            ? prev.filter((id) => id !== t.tender_id)
                            : [...prev, t.tender_id]
                        )
                      }
                      className={`rounded-xl border px-3 py-1.5 text-xs font-medium transition cursor-pointer ${
                        selected
                          ? "border-indigo-600 bg-indigo-50 text-indigo-700"
                          : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100"
                      }`}
                    >
                      {t.tender_id} — {t.title.slice(0, 38)}...
                    </button>
                  );
                })}
              </div>
            </div>

            {comparedTenders.length >= 2 && (
              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-xs">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-3">Criteria</th>
                      {comparedTenders.map((t) => (
                        <th key={t.tender_id} className="px-4 py-3 font-semibold text-slate-900">
                          {t.title}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-xs">
                    <tr>
                      <td className="px-4 py-3 font-semibold text-slate-600">Portal / State</td>
                      {comparedTenders.map((t) => (
                        <td key={t.tender_id} className="px-4 py-3">
                          {t.portal_source} · {t.state}
                        </td>
                      ))}
                    </tr>
                    <tr>
                      <td className="px-4 py-3 font-semibold text-slate-600">Est. Value</td>
                      {comparedTenders.map((t) => (
                        <td key={t.tender_id} className="px-4 py-3 font-semibold">
                          {t.estimated_value_lakhs ? `₹${t.estimated_value_lakhs} Lakhs` : "N/A"}
                        </td>
                      ))}
                    </tr>
                    <tr>
                      <td className="px-4 py-3 font-semibold text-slate-600">EMD Amount</td>
                      {comparedTenders.map((t) => (
                        <td key={t.tender_id} className="px-4 py-3">
                          {t.emd_amount_inr ? `₹${t.emd_amount_inr.toLocaleString("en-IN")}` : "N/A"}
                        </td>
                      ))}
                    </tr>
                    <tr>
                      <td className="px-4 py-3 font-semibold text-slate-600">Min Turnover</td>
                      {comparedTenders.map((t) => (
                        <td key={t.tender_id} className="px-4 py-3">
                          {t.eligibility?.min_turnover_lakhs
                            ? `₹${t.eligibility.min_turnover_lakhs} Lakhs`
                            : "None"}
                        </td>
                      ))}
                    </tr>
                    <tr>
                      <td className="px-4 py-3 font-semibold text-slate-600">Min Experience</td>
                      {comparedTenders.map((t) => (
                        <td key={t.tender_id} className="px-4 py-3">
                          {t.eligibility?.min_experience_years
                            ? `${t.eligibility.min_experience_years} Years`
                            : "None"}
                        </td>
                      ))}
                    </tr>
                    <tr>
                      <td className="px-4 py-3 font-semibold text-slate-600">MSME Exemption</td>
                      {comparedTenders.map((t) => (
                        <td key={t.tender_id} className="px-4 py-3">
                          {t.eligibility?.msme_exemption ? (
                            <span className="font-semibold text-emerald-700">Yes</span>
                          ) : (
                            <span className="text-rose-600">No</span>
                          )}
                        </td>
                      ))}
                    </tr>
                    <tr>
                      <td className="px-4 py-3 font-semibold text-slate-600">Closing Date</td>
                      {comparedTenders.map((t) => (
                        <td key={t.tender_id} className="px-4 py-3 font-semibold">
                          {t.closing_date || "Check PDF"}
                        </td>
                      ))}
                    </tr>
                    <tr>
                      <td className="px-4 py-3 font-semibold text-slate-600">Required Docs</td>
                      {comparedTenders.map((t) => (
                        <td key={t.tender_id} className="px-4 py-3">
                          <ul className="list-disc pl-4 space-y-0.5">
                            {(t.eligibility?.required_documents || []).map((d, i) => (
                              <li key={i}>{d}</li>
                            ))}
                          </ul>
                        </td>
                      ))}
                    </tr>
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {/* TAB 4: MY MSME PROFILE */}
        {activeTab === "profile" && profile && (
          <form
            onSubmit={handleSaveProfile}
            className="mx-auto max-w-3xl space-y-5 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
          >
            <div>
              <h2 className="text-lg font-bold text-slate-900">
                My Business Qualification Profile
              </h2>
              <p className="text-xs text-slate-500">
                TenderLens uses this profile to recommend suitable tenders and detect missing documents automatically.
              </p>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  Company Name
                </label>
                <input
                  type="text"
                  value={profile.company_name}
                  onChange={(e) =>
                    setProfile({ ...profile, company_name: e.target.value })
                  }
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  Annual Turnover (INR Lakhs)
                </label>
                <input
                  type="number"
                  value={profile.annual_turnover_lakhs}
                  onChange={(e) =>
                    setProfile({
                      ...profile,
                      annual_turnover_lakhs: Number(e.target.value),
                    })
                  }
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  Years of Experience
                </label>
                <input
                  type="number"
                  value={profile.years_of_experience}
                  onChange={(e) =>
                    setProfile({
                      ...profile,
                      years_of_experience: Number(e.target.value),
                    })
                  }
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
                />
              </div>

              <div className="flex items-center gap-6 pt-5">
                <label className="flex items-center gap-2 text-sm font-medium text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={profile.is_msme}
                    onChange={(e) =>
                      setProfile({ ...profile, is_msme: e.target.checked })
                    }
                    className="h-4 w-4 accent-indigo-600"
                  />
                  MSME / Udyam Registered
                </label>
                <label className="flex items-center gap-2 text-sm font-medium text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={profile.is_startup}
                    onChange={(e) =>
                      setProfile({ ...profile, is_startup: e.target.checked })
                    }
                    className="h-4 w-4 accent-indigo-600"
                  />
                  DPIIT Startup
                </label>
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">
                Certifications (comma-separated)
              </label>
              <input
                type="text"
                value={profile.certifications.join(", ")}
                onChange={(e) =>
                  setProfile({
                    ...profile,
                    certifications: e.target.value
                      .split(",")
                      .map((s) => s.trim())
                      .filter(Boolean),
                  })
                }
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">
                Available Documents (comma-separated)
              </label>
              <input
                type="text"
                value={profile.available_documents.join(", ")}
                onChange={(e) =>
                  setProfile({
                    ...profile,
                    available_documents: e.target.value
                      .split(",")
                      .map((s) => s.trim())
                      .filter(Boolean),
                  })
                }
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
              />
            </div>

            <div className="flex justify-end">
              <button
                type="submit"
                className="rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 cursor-pointer"
              >
                Save Profile & Recalculate Matches
              </button>
            </div>
          </form>
        )}
      </main>

      {/* Bid-Readiness Checklist Modal */}
      {(checklist || checklistLoading) && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-2xl rounded-2xl bg-white p-6 shadow-xl max-h-[85vh] overflow-y-auto">
            {checklistLoading ? (
              <div className="flex items-center justify-center py-12 text-slate-500">
                <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Generating bid-readiness checklist...
              </div>
            ) : (
              checklist && (
                <>
                  <div className="flex items-start justify-between gap-4 border-b border-slate-100 pb-4">
                    <div>
                      <span className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
                        Bid-Readiness Checklist
                      </span>
                      <h3 className="mt-1 text-lg font-bold text-slate-900">
                        {checklist.tender_title}
                      </h3>
                      <p className="mt-1 text-xs text-slate-500">
                        Readiness Score:{" "}
                        <span className="font-bold text-slate-900">
                          {checklist.readiness_score}%
                        </span>{" "}
                        · {checklist.overall_status}
                      </p>
                    </div>
                    <button
                      onClick={() => setChecklist(null)}
                      className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 cursor-pointer"
                    >
                      <X className="h-5 w-5" />
                    </button>
                  </div>

                  <div className="mt-4 space-y-2.5">
                    {checklist.items.map((item, idx) => (
                      <div
                        key={idx}
                        className="flex items-start justify-between gap-3 rounded-xl border border-slate-200 p-3 text-sm"
                      >
                        <div>
                          <p className="font-medium text-slate-800">{item.item}</p>
                          <p className="text-xs text-slate-500">
                            {item.category}
                            {item.note ? ` · ${item.note}` : ""}
                          </p>
                        </div>
                        <span
                          className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                            item.status === "Ready" ||
                            item.status === "Exempted (MSME)"
                              ? "bg-emerald-50 text-emerald-700"
                              : item.status === "Missing"
                              ? "bg-rose-50 text-rose-700"
                              : "bg-amber-50 text-amber-700"
                          }`}
                        >
                          {item.status}
                        </span>
                      </div>
                    ))}
                  </div>
                </>
              )
            )}
          </div>
        </div>
      )}
    </div>
  );
}
