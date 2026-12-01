import os
from typing import Optional, List, Dict, Any, Literal
from pydantic import BaseModel, Field
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import SystemMessage, HumanMessage
from app.config import settings


class IntentClassification(BaseModel):
    intent: Literal[
        "book",
        "doctors",
        "faq",
        "lookup",
        "cancel",
        "reschedule",
        "talk_to_staff",
        "safety_refusal",
        "unknown"
    ]
    safety_type: Optional[Literal["medical_advice", "emergency"]] = Field(default=None)


def _get_chat_llm() -> Optional[ChatGoogleGenerativeAI]:
    if not settings.LLM_API_KEY or os.getenv("PYTEST_CURRENT_TEST"):
        return None
    return ChatGoogleGenerativeAI(
        model=settings.LLM_MODEL or "gemini-3.8-flash",
        google_api_key=settings.LLM_API_KEY,
        max_retries=0,
        timeout=10.0,
    )


async def classify_ambiguous_intent(user_text: str) -> Optional[IntentClassification]:
    """
    Uses LangChain + Gemini as a fallback classifier when rule-based keyword routing is unsure.
    Returns None in offline/test environments or if the API call fails.
    """
    llm = _get_chat_llm()
    if llm is None or not user_text.strip():
        return None

    system_prompt = (
        "Classify the clinic Telegram message into one administrative intent. "
        "CRITICAL: If the user asks for symptoms, diagnosis, medication dosage, or prescription advice, "
        "return intent='safety_refusal' and safety_type='medical_advice'. "
        "If it sounds like a medical emergency, return intent='safety_refusal' and safety_type='emergency'. "
        "Never give medical advice."
    )
    try:
        classifier = llm.with_structured_output(IntentClassification)
        result = await classifier.ainvoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_text[:500])
        ])
        if isinstance(result, IntentClassification):
            return result
    except Exception:
        return None
    return None


async def format_faq_in_language(
    user_query: str,
    lang: str,
    approved_facts: List[Dict[str, Any]]
) -> Optional[str]:
    """
    Formats ONLY the supplied manager-approved clinic facts into the user's detected language
    ('en', 'hi' Devanagari, or 'hinglish' Roman script) using LangChain + Gemini.
    Returns None if offline/in tests or API fails so deterministic fallback is used cleanly.
    """
    if lang == "en":
        return None

    llm = _get_chat_llm()
    if llm is None or not approved_facts:
        return None

    target_desc = (
        "Hindi in Devanagari script (हिंदी)" if lang == "hi"
        else "polite Hinglish in Roman/Latin script (e.g. 'Clinic subah 9 baje se shaam 6 baje tak khulta hai')"
    )
    facts_text = "\n".join(
        f"- [{item.get('type')}] {item.get('question') or ''}: {item.get('content')}"
        for item in approved_facts[:3]
    )
    system_prompt = (
        f"You are a clinic receptionist replying strictly in {target_desc}. "
        "Answer the patient's question using ONLY the verified facts below. "
        "Do NOT add any extra facts, fees, times, medicines, or assumptions not present in the facts."
    )
    try:
        resp = await llm.ainvoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=f"Patient Question: {user_query}\n\nVerified Clinic Facts:\n{facts_text}")
        ])
        text = getattr(resp, "content", None)
        if isinstance(text, str) and text.strip():
            return text.strip()
    except Exception:
        return None
    return None
