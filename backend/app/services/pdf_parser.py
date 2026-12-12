from __future__ import annotations

import re
from typing import Any, Dict, List

import fitz  # PyMuPDF


def extract_pages_from_pdf(pdf_path: str) -> List[Dict[str, Any]]:
    """Extract text page-by-page using PyMuPDF, preserving exact 1-based page numbers."""
    doc = fitz.open(pdf_path)
    pages: List[Dict[str, Any]] = []
    try:
        for idx, page in enumerate(doc, start=1):
            text = page.get_text("text") or ""
            # Clean excessive blank lines while keeping structure
            text = re.sub(r"\n{3,}", "\n\n", text).strip()
            if text:
                pages.append({"page_number": idx, "text": text})
    finally:
        doc.close()
    return pages


def chunk_pages(
    pages: List[Dict[str, Any]],
    tender_id: str,
    tender_title: str,
    doc_type: str = "NIT/RFP",
    chunk_size: int = 900,
    chunk_overlap: int = 180,
) -> List[Dict[str, Any]]:
    """Split each page into overlapping chunks while preserving page_number for citations."""
    chunks: List[Dict[str, Any]] = []
    chunk_idx = 0

    for page in pages:
        page_num = page["page_number"]
        text = page["text"]
        if len(text) <= chunk_size:
            chunks.append(
                {
                    "chunk_id": f"{tender_id}_p{page_num}_c{chunk_idx}",
                    "tender_id": tender_id,
                    "tender_title": tender_title,
                    "doc_type": doc_type,
                    "page_number": page_num,
                    "text": text,
                }
            )
            chunk_idx += 1
            continue

        start = 0
        while start < len(text):
            end = start + chunk_size
            if end < len(text):
                # Try breaking cleanly on newline or space
                newline_pos = text.rfind("\n", start + chunk_size // 2, end)
                space_pos = text.rfind(" ", start + chunk_size // 2, end)
                break_pos = max(newline_pos, space_pos)
                if break_pos > start:
                    end = break_pos

            snippet = text[start:end].strip()
            if snippet:
                chunks.append(
                    {
                        "chunk_id": f"{tender_id}_p{page_num}_c{chunk_idx}",
                        "tender_id": tender_id,
                        "tender_title": tender_title,
                        "doc_type": doc_type,
                        "page_number": page_num,
                        "text": snippet,
                    }
                )
                chunk_idx += 1

            if end >= len(text):
                break
            start = max(end - chunk_overlap, start + 1)

    return chunks
