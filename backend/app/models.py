from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class EligibilityCriteria(BaseModel):
    min_turnover_lakhs: Optional[float] = Field(default=None, description="Minimum annual turnover in INR Lakhs")
    min_experience_years: Optional[int] = Field(default=None, description="Minimum years of experience required")
    msme_exemption: bool = Field(default=False, description="Whether MSME/MSE EMD or turnover exemption applies")
    startup_exemption: bool = Field(default=False, description="Whether DPIIT Startup exemption applies")
    required_certifications: List[str] = Field(default_factory=list)
    required_documents: List[str] = Field(default_factory=list)
    technical_requirements: List[str] = Field(default_factory=list)
    past_performance_clause: Optional[str] = None


class TenderCreateResponse(BaseModel):
    tender_id: str
    title: str
    portal_source: str = "Uploaded PDF"
    department: Optional[str] = None
    state: Optional[str] = None
    estimated_value_lakhs: Optional[float] = None
    emd_amount_inr: Optional[float] = None
    closing_date: Optional[str] = None
    total_pages: int = 0
    total_chunks: int = 0
    doc_type: str = "NIT/RFP"
    eligibility: EligibilityCriteria = Field(default_factory=EligibilityCriteria)
    summary: Optional[str] = None
    created_at: str


class BusinessProfile(BaseModel):
    profile_id: str = "default"
    company_name: str
    annual_turnover_lakhs: float = 0.0
    years_of_experience: int = 0
    is_msme: bool = True
    is_startup: bool = False
    certifications: List[str] = Field(default_factory=list)
    available_documents: List[str] = Field(default_factory=list)
    preferred_states: List[str] = Field(default_factory=list)
    domain_keywords: List[str] = Field(default_factory=list)
    updated_at: Optional[str] = None


class RecommendationItem(BaseModel):
    tender_id: str
    title: str
    department: Optional[str] = None
    state: Optional[str] = None
    closing_date: Optional[str] = None
    estimated_value_lakhs: Optional[float] = None
    match_score: int  # 0 to 100
    status: str  # "Eligible" | "Partial Match" | "Not Eligible"
    reasons: List[str] = Field(default_factory=list)
    missing_documents: List[str] = Field(default_factory=list)
    gaps: List[str] = Field(default_factory=list)


class ChecklistItem(BaseModel):
    item: str
    category: str  # "Document" | "Financial" | "Technical" | "Certification"
    status: str  # "Ready" | "Missing" | "Exempted (MSME)" | "Verify"
    note: Optional[str] = None


class BidReadinessChecklist(BaseModel):
    tender_id: str
    tender_title: str
    readiness_score: int
    overall_status: str
    items: List[ChecklistItem] = Field(default_factory=list)


class RagQueryRequest(BaseModel):
    query: str
    tender_ids: Optional[List[str]] = None
    doc_type: Optional[str] = None
    top_k: int = 6
    use_decomposition: bool = True
    use_reranker: bool = True


class Citation(BaseModel):
    tender_id: str
    tender_title: str
    page_number: int
    doc_type: str
    score: float
    snippet: str


class RagQueryResponse(BaseModel):
    answer: str
    sub_queries: List[str] = Field(default_factory=list)
    strategy: str
    citations: List[Citation] = Field(default_factory=list)


class CompareRequest(BaseModel):
    tender_ids: List[str]


class AlertItem(BaseModel):
    alert_id: str
    tender_id: str
    tender_title: str
    closing_date: str
    days_remaining: int
    severity: str  # "critical" | "warning" | "info"
    message: str
    created_at: str
