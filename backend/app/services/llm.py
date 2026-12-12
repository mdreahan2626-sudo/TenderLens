from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types

from app.config import get_settings


class GeminiService:
    def __init__(self) -> None:
        settings = get_settings()
        self.client = genai.Client(api_key=settings.gemini_api_key)
        self.model = settings.gemini_model

    def generate_text(self, prompt: str, system_instruction: Optional[str] = None, temperature: float = 0.2) -> str:
        config = types.GenerateContentConfig(
            temperature=temperature,
            system_instruction=system_instruction,
        )
        response = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=config,
        )
        return (response.text or "").strip()

    def generate_json(self, prompt: str, system_instruction: Optional[str] = None) -> Dict[str, Any]:
        config = types.GenerateContentConfig(
            temperature=0.1,
            response_mime_type="application/json",
            system_instruction=system_instruction,
        )
        response = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=config,
        )
        raw = (response.text or "{}").strip()
        # Strip markdown fences if any
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}

    def extract_tender_metadata(self, pages_text: List[Dict[str, Any]], filename: str) -> Dict[str, Any]:
        # Sample first ~10 pages + any pages mentioning eligibility/turnover/emd/deadline
        priority_pages: List[str] = []
        keywords = ("eligibility", "turnover", "emd", "earnest money", "closing", "deadline", "msme", "startup", "experience", "certificate", "document")
        for p in pages_text:
            txt = p["text"]
            if p["page_number"] <= 6 or any(k in txt.lower() for k in keywords):
                priority_pages.append(f"[Page {p['page_number']}]\n{txt[:2500]}")
            if len(priority_pages) >= 14:
                break

        context = "\n\n---\n\n".join(priority_pages)
        prompt = f"""
Analyze this Indian government tender document (filename: {filename}) and extract structured JSON.
Use null if a field is not found. Convert amounts to numbers where possible:
- estimated_value_lakhs: number in INR Lakhs (e.g., 1.5 Crore = 150.0)
- emd_amount_inr: number in INR Rupees
- min_turnover_lakhs: number in INR Lakhs
- min_experience_years: integer
- closing_date: ISO date string YYYY-MM-DD if found, else null
- state: Indian state name if mentioned, else "Central / All India"

Return strictly valid JSON with this exact schema:
{{
  "title": "string",
  "portal_source": "GeM | CPPP | State Portal | Uploaded PDF",
  "department": "string or null",
  "state": "string or null",
  "estimated_value_lakhs": number or null,
  "emd_amount_inr": number or null,
  "closing_date": "YYYY-MM-DD or null",
  "doc_type": "NIT | RFP | Corrigendum | GeM Bid",
  "summary": "2-3 sentence plain-English summary for an MSME owner",
  "eligibility": {{
    "min_turnover_lakhs": number or null,
    "min_experience_years": integer or null,
    "msme_exemption": boolean,
    "startup_exemption": boolean,
    "required_certifications": ["string"],
    "required_documents": ["string"],
    "technical_requirements": ["string"],
    "past_performance_clause": "string or null"
  }}
}}

DOCUMENT EXCERPTS:
{context}
"""
        return self.generate_json(
            prompt=prompt,
            system_instruction="You are an expert Indian government procurement & tender analyst. Extract accurate facts only from the provided text.",
        )

    def decompose_query(self, query: str) -> List[str]:
        prompt = f"""
Break down this user question about government tenders into 1 to 3 focused search sub-queries.
If the question is already simple and single-topic, return just 1 sub-query.
Return JSON: {{"sub_queries": ["..."]}}

User question: {query}
"""
        data = self.generate_json(prompt)
        subs = data.get("sub_queries", [])
        if isinstance(subs, list) and subs:
            return [str(s).strip() for s in subs[:3] if str(s).strip()]
        return [query]


_gemini_service: Optional[GeminiService] = None


def get_gemini() -> GeminiService:
    global _gemini_service
    if _gemini_service is None:
        _gemini_service = GeminiService()
    return _gemini_service
