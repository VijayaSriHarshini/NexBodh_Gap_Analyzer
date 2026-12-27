"""Gemini REST API client for Nexbodh AI Notes Generator and Personal Tutor (pure stdlib).

API-only mode: requires `GEMINI_API_KEY` in the environment. Never logs or exposes the key.
Uses `gemini-2.5-flash` by default for fast multilingual (English / Tenglish / Telugu) support.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_MODEL = "gemini-3.5-flash-lite"


def get_api_key() -> str:
    return os.environ.get("GEMINI_API_KEY", "").strip()


def get_model_name() -> str:
    return os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def is_configured() -> bool:
    return bool(get_api_key())


def _require_key() -> str:
    key = get_api_key()
    if not key:
        raise HTTPException(
            status_code=503,
            detail="Gemini API key is not configured on the server yet. Please configure GEMINI_API_KEY to use AI Notes and AI Tutor.",
        )
    return key


def _call_gemini(
    contents: List[Dict[str, Any]],
    system_instruction: str = "",
    temperature: float = 0.4,
    response_mime_type: Optional[str] = None,
    timeout: int = 90,
) -> str:
    key = _require_key()
    model = get_model_name()
    url = f"{GEMINI_API_BASE}/{urllib.parse.quote(model)}:generateContent?key={urllib.parse.quote(key)}"

    body: Dict[str, Any] = {
        "contents": contents,
        "generationConfig": {
            "temperature": temperature,
        },
    }
    if response_mime_type:
        body["generationConfig"]["responseMimeType"] = response_mime_type
    if system_instruction:
        body["systemInstruction"] = {"parts": [{"text": system_instruction}]}

    import time as _time
    last_exc: Optional[Exception] = None
    data: Optional[Dict[str, Any]] = None
    for attempt in range(3):
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                break
        except urllib.error.HTTPError as exc:
            last_exc = exc
            err_raw = exc.read().decode("utf-8", errors="ignore")
            err_msg = ""
            try:
                err_json = json.loads(err_raw)
                err_msg = str((err_json.get("error") or {}).get("message") or "")
            except Exception:
                err_msg = err_raw[:200]
            if key:
                err_msg = err_msg.replace(key, "[REDACTED]")
            if exc.code in (500, 503) and attempt < 2:
                _time.sleep(1.5 * (attempt + 1))
                continue
            if exc.code == 429:
                raise HTTPException(status_code=429, detail=f"Gemini API rate limit reached. Please retry in a moment. {err_msg}".strip()) from exc
            raise HTTPException(status_code=502, detail=f"Gemini API error ({exc.code}): {err_msg or 'Upstream failure'}") from exc
        except urllib.error.URLError as exc:
            last_exc = exc
            if attempt < 2:
                _time.sleep(1.5)
                continue
            raise HTTPException(status_code=502, detail="Could not reach Gemini API right now. Please try again.") from exc
        except TimeoutError as exc:
            raise HTTPException(status_code=504, detail="Gemini API request timed out. Try a shorter PDF excerpt or retry.") from exc
    if data is None:
        raise HTTPException(status_code=502, detail="Gemini API is temporarily busy. Please retry in a few seconds.") from last_exc

    candidates = data.get("candidates") or []
    if not candidates:
        raise HTTPException(status_code=502, detail="Gemini returned no response. Please try rephrasing your input.")
    parts = ((candidates[0].get("content") or {}).get("parts")) or []
    text = "".join(str(p.get("text") or "") for p in parts).strip()
    if not text:
        raise HTTPException(status_code=502, detail="Gemini returned an empty response. Please try again.")
    return text


def _language_directive(language_mode: str) -> str:
    mode = (language_mode or "english").strip().lower()
    if mode == "tenglish":
        return (
            "Write explanations in VERY EASY, student-friendly Tenglish (Telugu written in English letters mixed naturally with clear English technical terms, "
            "like how Indian college friends explain before exams — e.g., 'Process ante oka running program. CPU scheduling dwara OS decide chestundi...'). "
            "Keep technical keywords, formulas, and code identifiers in English."
        )
    if mode == "telugu":
        return (
            "Write explanations in clear, simple Telugu script mixed with standard English technical terms in brackets so students can write exams confidently."
        )
    if mode == "auto":
        return (
            "Mirror the student's language naturally: if they ask in Tenglish (Telugu in English letters), reply in easy Tenglish with English technical terms; "
            "if they ask in Telugu script, reply in Telugu + English technical terms; otherwise reply in crisp, easy English."
        )
    return "Write in crystal-clear, simple, exam-ready English suitable for quick college revision."


def _parse_json_object(raw_text: str) -> Dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    # Fallback: extract outermost JSON object
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        obj = json.loads(cleaned[start : end + 1])
        if isinstance(obj, dict):
            return obj
    raise HTTPException(status_code=502, detail="AI returned an unexpected format for notes. Please try again.")


def generate_exam_notes(
    title: str,
    subject_name: str,
    source_text: str,
    language_mode: str = "english",
    program: str = "B.Tech",
) -> Dict[str, Any]:
    """Turn lecture notes PDF text or pasted material into structured exam revision notes."""
    clean_source = (source_text or "").strip()
    if len(clean_source) < 40:
        raise HTTPException(status_code=400, detail="Please provide at least a paragraph of notes text or a readable PDF.")

    # Safety cap for single model request context window while keeping full fidelity
    excerpt = clean_source[:120000]
    lang_rule = _language_directive(language_mode)

    system_prompt = (
        f"You are Nexbodh AI Notes Generator, helping Indian {program} college students turn bulky lecture notes into "
        f"super easy, high-scoring exam short notes.\n{lang_rule}\n"
        "Return ONLY a valid JSON object matching this exact schema:\n"
        "{\n"
        '  "summary": "2-4 sentence big-picture revision summary",\n'
        '  "easy_bullets": ["8 to 15 punchy, memorable exam bullet points"],\n'
        '  "key_definitions": [{"term": "...", "definition": "easy 1-2 line meaning"}],\n'
        '  "formulas_or_frameworks": [{"label": "...", "content": "formula / syntax / accounting rule / framework / step sequence"}],\n'
        '  "qa_2mark": [{"question": "...", "answer": "short crisp 2-3 line answer"}],\n'
        '  "qa_5mark": [{"question": "...", "answer": "structured answer with points"}],\n'
        '  "qa_10mark": [{"question": "...", "answer": "detailed exam answer outline with headings & example"}],\n'
        '  "flashcards": [{"front": "quick recall prompt", "back": "crisp answer"}],\n'
        '  "exam_tips": ["3 to 5 smart memory tricks or common exam mistakes to avoid"]\n'
        "}\n"
        "Keep every item grounded in the provided notes. Do not invent unrelated chapters. Produce 4-6 items for definitions, "
        "3-6 for formulas_or_frameworks (use empty list only if none exist), 4-6 for qa_2mark, 3-4 for qa_5mark, 2-3 for qa_10mark, "
        "and 6-8 for flashcards."
    )

    user_prompt = (
        f"Title: {title or 'Lecture Notes'}\n"
        f"Subject: {subject_name or 'General'}\n"
        f"Program: {program}\n\n"
        f"SOURCE NOTES:\n{excerpt}"
    )

    raw = _call_gemini(
        contents=[{"role": "user", "parts": [{"text": user_prompt}]}],
        system_instruction=system_prompt,
        temperature=0.3,
        response_mime_type="application/json",
        timeout=110,
    )
    parsed = _parse_json_object(raw)

    # Normalize guaranteed list/str keys
    return {
        "summary": str(parsed.get("summary") or "").strip(),
        "easy_bullets": [str(x).strip() for x in (parsed.get("easy_bullets") or []) if str(x).strip()],
        "key_definitions": [
            {"term": str(d.get("term") or "").strip(), "definition": str(d.get("definition") or "").strip()}
            for d in (parsed.get("key_definitions") or [])
            if isinstance(d, dict) and str(d.get("term") or "").strip()
        ],
        "formulas_or_frameworks": [
            {"label": str(f.get("label") or "").strip(), "content": str(f.get("content") or "").strip()}
            for f in (parsed.get("formulas_or_frameworks") or [])
            if isinstance(f, dict) and (str(f.get("label") or "").strip() or str(f.get("content") or "").strip())
        ],
        "qa_2mark": [
            {"question": str(q.get("question") or "").strip(), "answer": str(q.get("answer") or "").strip()}
            for q in (parsed.get("qa_2mark") or [])
            if isinstance(q, dict) and str(q.get("question") or "").strip()
        ],
        "qa_5mark": [
            {"question": str(q.get("question") or "").strip(), "answer": str(q.get("answer") or "").strip()}
            for q in (parsed.get("qa_5mark") or [])
            if isinstance(q, dict) and str(q.get("question") or "").strip()
        ],
        "qa_10mark": [
            {"question": str(q.get("question") or "").strip(), "answer": str(q.get("answer") or "").strip()}
            for q in (parsed.get("qa_10mark") or [])
            if isinstance(q, dict) and str(q.get("question") or "").strip()
        ],
        "flashcards": [
            {"front": str(c.get("front") or "").strip(), "back": str(c.get("back") or "").strip()}
            for c in (parsed.get("flashcards") or [])
            if isinstance(c, dict) and str(c.get("front") or "").strip()
        ],
        "exam_tips": [str(t).strip() for t in (parsed.get("exam_tips") or []) if str(t).strip()],
    }


def answer_student_doubt(
    question: str,
    student_context: Dict[str, Any],
    notes_context: str = "",
    history: Optional[List[Dict[str, str]]] = None,
    language_mode: str = "auto",
) -> str:
    """Answer a student's academic doubt grounded in their syllabus, weak topics, and saved notes."""
    clean_q = (question or "").strip()
    if not clean_q:
        raise HTTPException(status_code=400, detail="Please type your doubt first.")

    lang_rule = _language_directive(language_mode)
    weak_list = ", ".join(student_context.get("weak_topics") or []) or "Not assessed yet"
    subj_list = ", ".join(student_context.get("subjects") or []) or "General syllabus"

    system_prompt = (
        "You are Nexbodh AI Personal Tutor & Doubt Solver — a warm, patient, super clear study mentor for college students.\n"
        f"{lang_rule}\n\n"
        "STUDENT CONTEXT:\n"
        f"- Program: {student_context.get('program', 'B.Tech')} ({student_context.get('department', '')})\n"
        f"- College: {student_context.get('college_name') or 'Not set'}\n"
        f"- Year / Semester: Year {student_context.get('year_of_study', 1)} · Sem {student_context.get('semester', 1)}\n"
        f"- Focus Subject: {student_context.get('focus_subject') or 'Any'}\n"
        f"- Enrolled Subjects: {subj_list}\n"
        f"- Current Weak / Priority Topics from Gap Analyzer: {weak_list}\n"
    )
    if notes_context.strip():
        system_prompt += f"\nRELEVANT EXCERPTS FROM THIS STUDENT'S SAVED NOTES:\n{notes_context[:14000]}\n"

    system_prompt += (
        "\nTEACHING STYLE:\n"
        "1. Give a simple intuitive explanation first with a relatable everyday example.\n"
        "2. Then give structured exam-ready bullet points (or steps / formula / journal entry / code snippet as appropriate for the program).\n"
        "3. If their question connects to their weak topics or saved notes, highlight it gently.\n"
        "4. End with one quick self-check question to verify understanding.\n"
        "5. Keep formatting crisp with clean Markdown (headings, bullets, bold key terms, code blocks when needed)."
    )

    contents: List[Dict[str, Any]] = []
    for msg in (history or [])[-12:]:
        role = "user" if msg.get("role") == "user" else "model"
        txt = str(msg.get("message") or "").strip()
        if txt:
            contents.append({"role": role, "parts": [{"text": txt}]})
    contents.append({"role": "user", "parts": [{"text": clean_q}]})

    return _call_gemini(
        contents=contents,
        system_instruction=system_prompt,
        temperature=0.5,
        timeout=60,
    )
