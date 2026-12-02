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
    ('en', 'hi' Devanagari, or 'hinglish' Roman script) using LangChain + Gemini,
    falling back to deterministic grounded localization if the LLM is offline/unavailable.
    """
    if lang == "en" or not approved_facts:
        return None

    llm = _get_chat_llm()
    if llm is not None:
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
            pass

    return _deterministic_localize_facts(lang, approved_facts[0].get("content", ""))


def _deterministic_localize_facts(lang: str, content: str) -> str:
    """Grounded phrase localization fallback when LLM API is offline or rate-limited."""
    text = content.strip()
    if lang == "hi":
        replacements = [
            ("City Care Clinic is open Monday to Saturday from", "सिटी केयर क्लिनिक सोमवार से शनिवार तक खुला रहता है:"),
            ("Monday to Saturday from", "सोमवार से शनिवार:"),
            ("Monday to Saturday", "सोमवार से शनिवार"),
            ("The clinic is closed on Sundays.", "रविवार को क्लिनिक बंद रहता है।"),
            ("Closed on Sundays.", "रविवार को बंद रहता है।"),
            ("General Physician consultation fee is", "जनरल फिजिशियन की फीस:"),
            ("Cardiology consultation is", "कार्डियोलॉजी परामर्श शुल्क:"),
            ("Dentistry checkup is", "डेंटिस्ट्री जांच शुल्क:"),
            ("Free follow-up consultation is provided within 7 days of your first visit.", "पहली विज़िट के 7 दिनों के भीतर मुफ्त फॉलो-अप परामर्श उपलब्ध है।"),
            ("Consultation fees can be paid by UPI, card, or cash.", "परामर्श शुल्क UPI, कार्ड या नकद (कैश) से जमा किया जा सकता है।"),
            ("Yes, ample dedicated parking space for both two-wheelers and four-wheelers is available directly in front of the clinic premises free of charge.", "हाँ, क्लिनिक के सामने दोपहिया और चौपहिया वाहनों के लिए मुफ्त पार्किंग उपलब्ध है।"),
            ("Yes, City Care Clinic supports cashless insurance claims for", "हाँ, सिटी केयर क्लिनिक में कैशलेस बीमा (इंश्योरेंस) उपलब्ध है:"),
        ]
        for src, dst in replacements:
            text = text.replace(src, dst)
        return f"क्लिनिक से सत्यापित जानकारी:\n{text}"

    if lang == "hinglish":
        replacements = [
            ("City Care Clinic is open Monday to Saturday from", "City Care Clinic Monday se Saturday khula rehta hai:"),
            ("The clinic is closed on Sundays.", "Sunday ko clinic band rehta hai."),
            ("Closed on Sundays.", "Sunday ko band rehta hai."),
            ("General Physician consultation fee is", "General Physician ki fees hai"),
            ("Cardiology consultation is", "Cardiology consultation fees hai"),
            ("Dentistry checkup is", "Dentistry checkup fee hai"),
            ("Free follow-up consultation is provided within 7 days of your first visit.", "Pehli visit ke 7 din ke andar free follow-up milta hai."),
            ("Consultation fees can be paid by UPI, card, or cash.", "Fees aap UPI, card ya cash se pay kar sakte hain."),
            ("Yes, ample dedicated parking space for both two-wheelers and four-wheelers is available directly in front of the clinic premises free of charge.", "Haan, clinic ke samne 2-wheeler aur 4-wheeler ke liye free parking available hai."),
            ("Yes, City Care Clinic supports cashless insurance claims for", "Haan, cashless insurance facility available hai for"),
        ]
        for src, dst in replacements:
            text = text.replace(src, dst)
        return f"Clinic ki verified jankari:\n{text}"

    return text
