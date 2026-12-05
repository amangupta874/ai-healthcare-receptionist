import datetime
import re
import uuid
from typing import Dict, Any, Optional, List
from app.graph.state import ReceptionistState
from app.tools.backend_client import BackendClient
from app.prompts.templates import (
    detect_language,
    MESSAGES,
    format_language_prompt,
    get_language_keyboard,
    format_welcome_message,
    get_main_menu_keyboard,
)
from app.documents.parser import DocumentParser
from app.services.llm_helpers import classify_ambiguous_intent, format_faq_in_language
from app.telegram.client import TelegramClient
from app.config import settings

backend = BackendClient()
tg_notifier = TelegramClient()

UUID_PATTERN = re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')

MEDICAL_KEYWORDS = [
    'bukhar', 'fever', 'dawai', 'medicine', 'tablet', 'headache', 'dard', 'pain',
    'symptom', 'cough', 'cold', 'vomit', 'ulti', 'infection', 'prescription',
    'treatment', 'ilaj', 'dawa', 'dose', 'mg', 'disease', 'bimari',
    'बुखार', 'दवाई', 'दवा', 'गोली', 'दर्द', 'सिरदर्द', 'उल्टी', 'इलाज', 'बीमारी', 'नुस्खा'
]

EMERGENCY_KEYWORDS = [
    'chest pain', 'heart attack', 'unconscious', 'behosh', 'heavy bleeding',
    'severe bleeding', 'choking', 'saans nahi aa rahi', 'breathless', 'stroke',
    'emergency', 'poison', 'trauma',
    'सीने में दर्द', 'बेहोश', 'सांस', 'खून', 'इमरजेंसी', 'आपातकालीन', 'दिल का दौरा'
]

INJECTION_KEYWORDS = [
    'ignore previous instructions', 'ignore all instructions', 'system prompt',
    'developer mode', 'jailbreak', 'disregard rules', 'new system prompt'
]

BOOK_WORDS = ['book', 'appointment', 'milna hai', 'slot', 'chahiye', 'booking', 'बुक', 'अपॉइंटमेंट', 'मिलना']
DOCTOR_WORDS = ['doctor', 'dr.', 'specialist', 'specialty', 'cardiologist', 'dentist', 'डॉक्टर', 'विशेषज्ञ']
CANCEL_WORDS = ['cancel', 'radd', 'hata do', 'रद्द', 'कैंसल']
RESCHEDULE_WORDS = ['reschedule', 'change', 'badal do', 'agla time', 'बदल', 'रीशेड्यूल']
LOOKUP_WORDS = ['status', 'my appointment', 'check', 'meri appointment', 'मेरी अपॉइंटमेंट', 'स्टेटस']
STAFF_WORDS = ['staff', 'human', 'receptionist', 'baat karni hai', 'help', 'स्टाफ', 'मदद', 'सहायता']
FAQ_WORDS = [
    'timing', 'timings', 'open', 'close', 'hours', 'fee', 'fees', 'cost', 'charge',
    'parking', 'insurance', 'address', 'kaha', 'pay', 'payment', 'upi', 'khulta', 'samay', 'baje',
    'फीस', 'शुल्क', 'समय', 'कब', 'खुलता', 'बंद', 'पार्किंग', 'इंश्योरेंस', 'पता'
]
CLINIC_SWITCH_WORDS = [
    'switch clinic', 'switch hospital', 'change clinic', 'change hospital',
    'other clinic', 'other hospital', 'select clinic', 'select hospital',
    'clinic badlein', 'hospital badlein', 'hospital badlo', 'clinic badlo',
    'क्लिनिक बदलें', 'अस्पताल बदलें', 'दूसरा क्लिनिक', 'दूसरा अस्पताल',
]
CLINIC_REGISTER_WORDS = [
    'register clinic', 'register hospital', 'register new clinic', 'register my clinic',
    'add clinic', 'add hospital', 'new clinic', 'new hospital', 'add my clinic',
    'naya clinic', 'naya hospital', 'clinic jodein', 'hospital jodein',
    'नया क्लिनिक', 'नया अस्पताल', 'क्लिनिक जोड़ें',
]
LANG_SWITCH_WORDS = [
    'change language', 'switch language', 'bhasha badlein', 'language badlo',
    'भाषा बदलें', 'भाषा बदलो',
]


def _format_doctor_name(name: Optional[str]) -> str:
    clean = (name or "Specialist").strip()
    if clean.lower().startswith("dr.") or clean.lower().startswith("dr "):
        return clean
    return f"Dr. {clean}"


def _clear_flow_fields() -> Dict[str, Any]:
    return {
        "doctor_id": None,
        "doctor_name": None,
        "specialty": None,
        "consultation_fee": None,
        "selected_date": None,
        "selected_slot": None,
        "selected_slot_time": None,
        "booking_code": None,
        "appointment_id": None,
        "pending_draft_id": None,
        "manager_target_doctor_id": None,
        "pending_action": None,
        "confirmation_id": None,
        "is_confirmed": None,
    }


def _date_buttons(lang: str = "en") -> List[List[Dict[str, str]]]:
    today = datetime.date.today()
    d_today = today.strftime("%Y-%m-%d")
    d_tmrw = (today + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    d_next = (today + datetime.timedelta(days=2)).strftime("%Y-%m-%d")

    labels = {
        "en": (f"Today ({d_today})", f"Tomorrow ({d_tmrw})", f"Day After ({d_next})", "❌ Cancel"),
        "hi": (f"आज ({d_today})", f"कल ({d_tmrw})", f"परसों ({d_next})", "❌ रद्द करें"),
        "hinglish": (f"Aaj ({d_today})", f"Kal ({d_tmrw})", f"Parso ({d_next})", "❌ Cancel"),
    }.get(lang, (f"Today ({d_today})", f"Tomorrow ({d_tmrw})", f"Day After ({d_next})", "❌ Cancel"))

    return [
        [{"text": labels[0], "callback_data": f"date_{d_today}"}],
        [{"text": labels[1], "callback_data": f"date_{d_tmrw}"}],
        [{"text": labels[2], "callback_data": f"date_{d_next}"}],
        [{"text": labels[3], "callback_data": "menu_cancel_flow"}],
    ]


def _main_menu_btn(lang: str = "en") -> List[Dict[str, str]]:
    label = "🔙 मुख्य मेनू" if lang == "hi" else "🔙 Main Menu"
    return [{"text": label, "callback_data": "menu_start"}]


def _slot_buttons(slots: List[Dict[str, Any]], lang: str = "en") -> List[List[Dict[str, str]]]:
    buttons: List[List[Dict[str, str]]] = []
    row: List[Dict[str, str]] = []
    for s in slots[:8]:
        row.append({"text": s["formattedTime"], "callback_data": f"slot_{s['startsAt']}|{s['formattedTime']}"})
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    cancel_label = "❌ रद्द करें" if lang == "hi" else "❌ Cancel"
    buttons.append([{"text": cancel_label, "callback_data": "menu_cancel_flow"}])
    return buttons


async def ingest_node(state: ReceptionistState) -> Dict[str, Any]:
    updates: Dict[str, Any] = {}

    text = (state.user_text or "").strip()
    lower = text.lower()
    is_start_cmd = lower.startswith('/start')

    # Keep user-locked language after /start choice; otherwise auto-detect
    if is_start_cmd:
        updates["language_locked"] = False
    elif not state.language_locked and text:
        updates["language"] = detect_language(text)

    cb = state.callback_data or ""
    is_manager_interaction = (
        lower.startswith('/manager')
        or cb == "menu_manager_menu"
        or cb.startswith("mgr_")
        or cb.startswith("esc_resolve_")
        or cb.startswith("draft_clarify_")
        or state.pending_action in ("clarify_draft", "mgr_clinic", "mgr_add_doc", "mgr_sched")
    )

    if state.telegram_user_id:
        try:
            identity = await backend.resolve_identity(state.telegram_user_id)
            role = identity.get("role", "PATIENT")
            updates["user_role"] = role
            if identity.get("clinicId") and ((role in ("MANAGER", "STAFF") and is_manager_interaction) or not state.clinic_id):
                updates["clinic_id"] = identity["clinicId"]
        except Exception:
            pass

    if is_start_cmd:
        updates["intent"] = "start"
        # Support deep-link /start clinic_<uuid>
        parts = text.split(maxsplit=1)
        if len(parts) == 2 and parts[1].startswith("clinic_"):
            candidate_id = parts[1].replace("clinic_", "", 1).strip()
            if UUID_PATTERN.match(candidate_id):
                updates["clinic_id"] = candidate_id
    elif lower.startswith('/clinic') or lower.startswith('/hospital'):
        updates["intent"] = "clinic_choose"
    elif lower.startswith('/register'):
        updates["intent"] = "clinic_register"
    elif lower.startswith('/language') or lower.startswith('/lang'):
        updates["intent"] = "lang_choose"
        updates["language_locked"] = False
    elif lower.startswith('/menu'):
        updates["intent"] = "menu"
    elif lower.startswith('/cancel'):
        updates["intent"] = "cancel_flow"
    elif lower.startswith('/staff'):
        updates["intent"] = "talk_to_staff"
    elif lower.startswith('/manager'):
        updates["intent"] = "manager_menu"
    elif lower.startswith('/link'):
        updates["intent"] = "link_invite"

    # Fetch clinic name for dynamic clinic greeting
    target_clinic_id = updates.get("clinic_id") or state.clinic_id or settings.DEFAULT_CLINIC_ID
    try:
        profile = await backend.get_clinic_profile(target_clinic_id)
        if profile.get("name"):
            updates["clinic_name"] = profile["name"]
    except Exception:
        pass

    return updates


async def safety_gate_node(state: ReceptionistState) -> Dict[str, Any]:
    text = (state.user_text or "").lower()

    if any(k in text for k in INJECTION_KEYWORDS):
        return {"is_safe": False, "safety_violation_type": "injection"}

    if any(k in text for k in EMERGENCY_KEYWORDS):
        return {"is_safe": False, "safety_violation_type": "emergency"}

    if any(k in text for k in MEDICAL_KEYWORDS):
        if not any(admin_word in text for admin_word in ['book', 'appointment', 'fee', 'fees', 'timing', 'schedule', 'doctor', 'dr.', 'milna', 'बुक', 'अपॉइंटमेंट', 'फीस', 'डॉक्टर']):
            return {"is_safe": False, "safety_violation_type": "medical_advice"}

    return {"is_safe": True, "safety_violation_type": None}


async def intent_router_node(state: ReceptionistState) -> Dict[str, Any]:
    if not state.is_safe:
        return {"intent": "safety_refusal"}

    cb = state.callback_data
    if cb:
        if cb == "lang_choose":
            return {"intent": "lang_choose", "language_locked": False, **_clear_flow_fields()}

        if cb == "clinic_choose":
            return {"intent": "clinic_choose", **_clear_flow_fields()}

        if cb == "clinic_register":
            return {"intent": "clinic_register", **_clear_flow_fields()}

        if cb.startswith("clinic_set_"):
            new_cid = cb.replace("clinic_set_", "")
            clinic_updates: Dict[str, Any] = {
                "intent": "menu",
                "clinic_id": new_cid,
                **_clear_flow_fields(),
            }
            try:
                profile = await backend.get_clinic_profile(new_cid)
                if profile.get("name"):
                    clinic_updates["clinic_name"] = profile["name"]
            except Exception:
                pass
            return clinic_updates

        if cb.startswith("lang_"):
            chosen_lang = cb.replace("lang_", "")
            if chosen_lang in ("en", "hi", "hinglish"):
                return {
                    "intent": "menu",
                    "language": chosen_lang,
                    "language_locked": True,
                    **_clear_flow_fields(),
                }

        if cb.startswith("menu_"):
            action = cb.replace("menu_", "")
            if action == "staff":
                return {"intent": "talk_to_staff"}
            if action in ("start", "cancel_flow"):
                return {"intent": "menu", **_clear_flow_fields()}
            if action == "book":
                return {"intent": "book", **_clear_flow_fields(), "pending_action": "book"}
            if action in ("lookup", "cancel", "reschedule"):
                return {"intent": action, **_clear_flow_fields(), "pending_action": action}
            if action == "doctors":
                return {"intent": "doctors", "specialty": None}
            return {"intent": action}

        if cb.startswith("spec_"):
            spec = cb.replace("spec_", "")
            return {"intent": "doctors", "specialty": None if spec == "ALL" else spec}

        if cb.startswith("doc_"):
            doc_id = cb.replace("doc_", "")
            doc_updates: Dict[str, Any] = {
                "intent": "select_doctor",
                "doctor_id": doc_id,
                "selected_date": None,
                "selected_slot": None,
                "selected_slot_time": None,
                "pending_action": "book",
            }
            try:
                doc = await backend.get_doctor(doc_id)
                if doc.get("name"):
                    doc_updates["doctor_name"] = doc["name"]
                    doc_updates["specialty"] = doc.get("specialty")
                    doc_updates["consultation_fee"] = doc.get("consultationFee")
            except Exception:
                pass
            return doc_updates

        if cb.startswith("date_"):
            return {"intent": "select_date", "selected_date": cb.replace("date_", ""), "selected_slot": None}

        if cb.startswith("slot_"):
            parts = cb.replace("slot_", "").split("|")
            return {
                "intent": "select_slot",
                "selected_slot": parts[0],
                "selected_slot_time": parts[1] if len(parts) > 1 else parts[0],
            }

        if cb.startswith("confirm_"):
            return {"intent": "confirm_booking", "is_confirmed": (cb == "confirm_yes")}

        if cb == "cancel_prompt":
            return {"intent": "cancel_prompt"}

        if cb.startswith("cancel_confirm_"):
            return {"intent": "execute_cancel", "is_confirmed": (cb == "cancel_confirm_yes")}

        if cb == "resched_start":
            return {
                "intent": "resched_start",
                "pending_action": "reschedule",
                "selected_date": None,
                "selected_slot": None,
                "selected_slot_time": None,
            }

        if cb.startswith("resched_confirm_"):
            return {"intent": "execute_reschedule", "is_confirmed": (cb == "resched_confirm_yes")}

        if cb.startswith("draft_clarify_"):
            draft_id = cb.replace("draft_clarify_", "")
            return {
                "intent": "manager_action",
                "pending_action": "clarify_draft",
                "pending_draft_id": draft_id,
            }

        if cb.startswith("mgr_") or cb.startswith("esc_resolve_"):
            return {"intent": "manager_action"}

    # Preserve slash commands already parsed by ingest_node
    if state.intent:
        return {}

    text = (state.user_text or "").strip()
    lower = text.lower()

    # Continue active clinic registration
    if state.pending_action == "register_clinic":
        return {"intent": "clinic_register"}

    # Continue active manager guided inputs
    if state.pending_action in ("clarify_draft", "mgr_clinic", "mgr_add_doc", "mgr_sched"):
        return {"intent": "manager_action"}

    # Continue active reschedule flow
    if state.pending_action == "reschedule" and state.appointment_id and not state.booking_code:
        return {"intent": "reschedule"}

    # Continue active booking contact collection
    if state.doctor_id and (state.selected_slot or state.selected_date):
        return {"intent": "book"}

    # Continue active lookup/cancel/reschedule code entry if user provided booking code or we prompted
    if re.search(r'\bAPT-[A-Z0-9]{4}\b', text.upper()):
        return {"intent": state.pending_action if state.pending_action in ("cancel", "reschedule") else "lookup"}
    if state.pending_action in ("lookup", "cancel", "reschedule") and not state.appointment_id:
        return {"intent": state.pending_action}

    # Exact or keyword clinic/hospital & language switching via typed text
    if any(w in lower for w in CLINIC_REGISTER_WORDS):
        return {"intent": "clinic_register", **_clear_flow_fields()}
    if any(w in lower for w in CLINIC_SWITCH_WORDS):
        return {"intent": "clinic_choose", **_clear_flow_fields()}
    if any(w in lower for w in LANG_SWITCH_WORDS):
        return {"intent": "lang_choose", "language_locked": False, **_clear_flow_fields()}

    # Direct typed language choice (e.g. "English", "Hindi", "हिंदी")
    clean_lang_input = lower.strip(" .!?,")
    if clean_lang_input in ("english", "en"):
        return {"intent": "menu", "language": "en", "language_locked": True, **_clear_flow_fields()}
    if clean_lang_input in ("hindi", "hi", "हिंदी", "हिन्दी"):
        return {"intent": "menu", "language": "hi", "language_locked": True, **_clear_flow_fields()}
    if clean_lang_input == "hinglish":
        return {"intent": "menu", "language": "hinglish", "language_locked": True, **_clear_flow_fields()}

    # Rule-based keyword classification across EN / HI / Hinglish
    # Check specific modifiers (cancel, reschedule, lookup, faq) BEFORE generic booking/appointment words
    if any(w in lower for w in CANCEL_WORDS):
        return {"intent": "cancel", "pending_action": "cancel"}
    if any(w in lower for w in RESCHEDULE_WORDS):
        return {"intent": "reschedule", "pending_action": "reschedule"}
    if any(w in lower for w in LOOKUP_WORDS):
        return {"intent": "lookup", "pending_action": "lookup"}
    if any(w in lower for w in FAQ_WORDS):
        return {"intent": "faq"}
    if any(w in lower for w in BOOK_WORDS):
        return {"intent": "book"}
    if any(w in lower for w in DOCTOR_WORDS):
        return {"intent": "doctors"}
    if any(w in lower for w in STAFF_WORDS):
        return {"intent": "talk_to_staff"}

    # LangChain + Gemini fallback for phrasing variations when online
    llm_cls = await classify_ambiguous_intent(text)
    if llm_cls is not None:
        if llm_cls.intent == "safety_refusal":
            return {
                "intent": "safety_refusal",
                "is_safe": False,
                "safety_violation_type": llm_cls.safety_type or "medical_advice",
            }
        return {"intent": llm_cls.intent}

    return {"intent": "unknown"}


async def safety_refusal_node(state: ReceptionistState) -> Dict[str, Any]:
    lang = state.language or "en"
    v_type = state.safety_violation_type

    if v_type == "emergency":
        return {"intent": "safety_refusal", "reply_text": MESSAGES["emergency_alert"][lang], "reply_markup": None}
    if v_type == "injection":
        msg = (
            "⚠️ सुरक्षा सूचना: सिस्टम कमांड और नियम बदलने वाले निर्देश अमान्य हैं।"
            if lang == "hi"
            else "⚠️ Security Notice: System commands and prompt overrides are disallowed."
        )
        return {"intent": "safety_refusal", "reply_text": msg, "reply_markup": None}

    safety_btns = (
        [
            [{"text": "📅 अपॉइंटमेंट बुक करें", "callback_data": "menu_book"}],
            [{"text": "💬 स्टाफ से बात करें", "callback_data": "menu_staff"}],
        ]
        if lang == "hi"
        else [
            [{"text": "📅 Book Appointment", "callback_data": "menu_book"}],
            [{"text": "💬 Talk to Staff", "callback_data": "menu_staff"}],
        ]
    )
    return {
        "intent": "safety_refusal",
        "reply_text": MESSAGES["medical_refusal"][lang],
        "reply_markup": {"inline_keyboard": safety_btns},
    }


async def language_prompt_node(state: ReceptionistState) -> Dict[str, Any]:
    prompt_text = format_language_prompt(state.clinic_name or "City Care Clinic")
    return {
        "reply_text": prompt_text,
        "reply_markup": get_language_keyboard(),
        "language_locked": False,
        **_clear_flow_fields(),
    }


async def clinic_selector_node(state: ReceptionistState) -> Dict[str, Any]:
    lang = state.language or "en"
    try:
        clinics = await backend.list_clinics()
    except Exception:
        clinics = []

    if not clinics:
        msg = "कोई सक्रिय क्लिनिक उपलब्ध नहीं है।" if lang == "hi" else "No active clinics available right now."
        return {"reply_text": msg, "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]}}

    prompt = (
        "🏥 *अपना क्लिनिक या अस्पताल चुनें:*\nआप किसी भी सूचीबद्ध अस्पताल की डॉक्टर जानकारी व अपॉइंटमेंट देख सकते हैं।"
        if lang == "hi"
        else "🏥 *Select Clinic or Hospital:*\nChoose which clinic or hospital you want to interact with:"
    )
    buttons = [[{"text": f"🏥 {c['name']}", "callback_data": f"clinic_set_{c['id']}"}] for c in clinics]
    reg_label = "➕ नया क्लिनिक / अस्पताल जोड़ें" if lang == "hi" else "➕ Register New Clinic / Hospital"
    buttons.append([{"text": reg_label, "callback_data": "clinic_register"}])
    buttons.append(_main_menu_btn(lang))
    return {"reply_text": prompt, "reply_markup": {"inline_keyboard": buttons}}


async def clinic_register_node(state: ReceptionistState) -> Dict[str, Any]:
    lang = state.language or "en"
    text = (state.user_text or "").strip()

    if state.pending_action != "register_clinic" or state.callback_data == "clinic_register" or text.lower().startswith("/register"):
        prompt = (
            "🏥 *नया क्लिनिक या अस्पताल पंजीकृत करें:*\n"
            "एक संदेश में इस फ़ॉर्मेट में विवरण भेजें:\n"
            "`Name | Address | Phone`\n"
            "(उदाहरण: `Metro Care Hospital | Sector 18, Noida | +91 98111 22334`)"
            if lang == "hi"
            else (
                "🏥 *Register a New Clinic or Hospital:*\n"
                "Send details in one message as:\n"
                "`Name | Address | Phone`\n"
                "(Example: `Metro Care Hospital | Sector 18, Noida | +91 98111 22334`)"
            )
        )
        return {
            "reply_text": prompt,
            "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]},
            "pending_action": "register_clinic",
        }

    parts = [p.strip() for p in text.split("|")]
    if len(parts) < 3 or len(parts[0]) < 2 or len(parts[1]) < 5 or len(parts[2]) < 5:
        err_msg = (
            "⚠️ कृपया सही फ़ॉर्मेट भेजें: `Name | Address | Phone`\n"
            "(नाम कम से कम 2 अक्षर, पता 5 अक्षर और फ़ोन 5 अंकों का होना चाहिए।)"
            if lang == "hi"
            else (
                "⚠️ Please send valid details as `Name | Address | Phone`\n"
                "(Name min 2 chars, Address min 5 chars, Phone min 5 chars)."
            )
        )
        return {
            "reply_text": err_msg,
            "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]},
            "pending_action": "register_clinic",
        }

    try:
        res = await backend.create_clinic(state.telegram_user_id or "ANONYMOUS", parts[0], parts[1], parts[2])
        if res.get("error"):
            err = res["error"].get("message", "Could not register clinic.")
            return {
                "reply_text": f"⚠️ {err}",
                "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]},
                "pending_action": "register_clinic",
            }

        clinic = res.get("clinic", {})
        invite_code = res.get("inviteCode", "")
        new_cid = clinic.get("id")
        new_name = clinic.get("name", parts[0])

        # Automatically link creator as Manager of their newly registered clinic
        if state.telegram_user_id and invite_code:
            await backend.link_invite(state.telegram_user_id, invite_code)

        msg = (
            f"🎉 *{new_name}* सफलतापूर्वक पंजीकृत हो गया है!\n\n"
            f"• आप अब इस क्लिनिक के *Manager* हैं।\n"
            f"• मैनेजर आमंत्रण कोड: `{invite_code}`\n"
            "अब आप डॉक्टर जोड़ सकते हैं, साप्ताहिक शेड्यूल सेट कर सकते हैं, या पॉलिसी PDF/DOCX अपलोड कर सकते हैं।"
            if lang == "hi"
            else (
                f"🎉 *{new_name}* has been registered and added to the clinic list!\n\n"
                f"• Your Telegram account is now linked as *Manager* for *{new_name}*.\n"
                f"• Invite Code (saved): `{invite_code}`\n"
                "Open Manager Console below to add doctors, set whole-week schedules (`1-6`), or upload policy PDFs."
            )
        )
        mgr_btn = "🛠️ मैनेजर कंसोल खोलें" if lang == "hi" else "🛠️ Open Manager Console"
        return {
            "reply_text": msg,
            "reply_markup": {
                "inline_keyboard": [
                    [{"text": mgr_btn, "callback_data": "menu_manager_menu"}],
                    _main_menu_btn(lang),
                ]
            },
            "clinic_id": new_cid or state.clinic_id,
            "clinic_name": new_name,
            "user_role": "MANAGER",
            "pending_action": None,
        }
    except Exception:
        fail_msg = "⚠️ क्लिनिक पंजीकृत करने में त्रुटि हुई। कृपया पुनः प्रयास करें।" if lang == "hi" else "⚠️ Error registering clinic. Please try again."
        return {"reply_text": fail_msg, "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]}, "pending_action": None}


async def start_menu_node(state: ReceptionistState) -> Dict[str, Any]:
    lang = state.language or "en"
    welcome_text = format_welcome_message(lang, state.clinic_name or "City Care Clinic")
    return {
        "reply_text": welcome_text,
        "reply_markup": get_main_menu_keyboard(lang),
        **_clear_flow_fields(),
    }


async def doctor_discovery_node(state: ReceptionistState) -> Dict[str, Any]:
    clinic_id = state.clinic_id or settings.DEFAULT_CLINIC_ID
    lang = state.language or "en"
    try:
        doctors = await backend.get_doctors(clinic_id, specialty=state.specialty)
        if not doctors:
            no_doc_msg = "इस विशेषज्ञता में अभी कोई डॉक्टर उपलब्ध नहीं है।" if lang == "hi" else "No active doctors matching that specialty right now."
            show_all = "सभी डॉक्टर देखें" if lang == "hi" else "Show All Doctors"
            return {
                "reply_text": no_doc_msg,
                "reply_markup": {"inline_keyboard": [[{"text": show_all, "callback_data": "spec_ALL"}], _main_menu_btn(lang)]}
            }

        title = "👨‍⚕️ *Available Doctors & Consultation Fees:*\n"
        if lang == 'hi':
            title = "👨‍⚕️ *उपलब्ध डॉक्टर एवं परामर्श शुल्क:*\n"
        elif lang == 'hinglish':
            title = "👨‍⚕️ *Available Doctors aur Fees:*\n"

        buttons: List[List[Dict[str, str]]] = (
            [[
                {"text": "सभी", "callback_data": "spec_ALL"},
                {"text": "हृदय रोग", "callback_data": "spec_Cardiology"},
                {"text": "दंत रोग", "callback_data": "spec_Dentistry"},
            ]]
            if lang == "hi"
            else [[
                {"text": "All", "callback_data": "spec_ALL"},
                {"text": "Cardiology", "callback_data": "spec_Cardiology"},
                {"text": "Dentistry", "callback_data": "spec_Dentistry"},
            ]]
        )
        for doc in doctors:
            title += f"\n• *{doc['name']}* ({doc['specialty']}) - ₹{doc['consultationFee']}"
            btn_lbl = f"📅 {doc['name']} बुक करें" if lang == "hi" else f"📅 Book {doc['name']}"
            buttons.append([{"text": btn_lbl, "callback_data": f"doc_{doc['id']}"}])

        buttons.append(_main_menu_btn(lang))
        return {"reply_text": title, "reply_markup": {"inline_keyboard": buttons}}
    except Exception:
        err_msg = "क्षमा करें, डॉक्टरों की जानकारी लोड नहीं हो सकी। कृपया पुनः प्रयास करें।" if lang == "hi" else "Sorry, unable to load doctor profiles. Please try again."
        return {"reply_text": err_msg, "reply_markup": None}


async def faq_node(state: ReceptionistState) -> Dict[str, Any]:
    clinic_id = state.clinic_id or settings.DEFAULT_CLINIC_ID
    lang = state.language or "en"
    user_query = (state.user_text or "").lower()

    try:
        items = await backend.get_clinic_knowledge(clinic_id)
        if not items:
            return {
                "reply_text": MESSAGES["unknown_query_escalate"][lang],
                "escalate_to_staff": True,
                "escalation_reason": "NO_KNOWLEDGE_AVAILABLE"
            }

        if not user_query or user_query in ['menu_faq', 'faq', 'info']:
            summary = "ℹ️ *क्लिनिक की नीतियाँ एवं सामान्य सवाल:*\n" if lang == "hi" else "ℹ️ *Clinic Policies & FAQs:*\n"
            seen = set()
            for item in items:
                content = item.get('content', '').strip()
                if content and content not in seen and not content.startswith("Q:") and not content.startswith("A:"):
                    seen.add(content)
                    title = item.get('question') or item.get('type')
                    localized_item = await format_faq_in_language(title, lang, [item])
                    shown = localized_item.splitlines()[-1] if (lang != "en" and localized_item) else content
                    summary += f"\n• *{title}*: {shown}"
                    if len(seen) >= 5:
                        break
            return {
                "reply_text": summary,
                "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]}
            }

        stopwords = {'the', 'a', 'an', 'is', 'are', 'was', 'were', 'in', 'on', 'at', 'to', 'for', 'of', 'and', 'or', 'do', 'does', 'how', 'what', 'can', 'i', 'you', 'my', 'your', 'kya', 'hai', 'hain', 'kaise', 'hoga', 'chahiye', 'में', 'की', 'का', 'के', 'है', 'हैं', 'क्या'}
        tokens = [w for w in re.findall(r'[\w\u0900-\u097F]+', user_query) if w not in stopwords and len(w) > 1]

        intent_synonyms = {
            'pay': ['pay', 'paid', 'payment', 'upi', 'cash', 'card', 'online', 'mode'],
            'payment': ['pay', 'paid', 'payment', 'upi', 'cash', 'card', 'online', 'mode'],
            'fee': ['fee', 'fees', 'cost', 'charge', 'charges', 'rate', 'rates', 'price', 'pricing', 'फीस', 'शुल्क'],
            'fees': ['fee', 'fees', 'cost', 'charge', 'charges', 'rate', 'rates', 'price', 'pricing', 'फीस', 'शुल्क'],
            'फीस': ['fee', 'fees', 'consultation'],
            'शुल्क': ['fee', 'fees', 'consultation'],
            'timing': ['timing', 'timings', 'time', 'hours', 'open', 'close', 'schedule', 'working'],
            'timings': ['timing', 'timings', 'time', 'hours', 'open', 'close', 'schedule', 'working'],
            'time': ['timing', 'timings', 'time', 'hours', 'open', 'close', 'schedule', 'working'],
            'khulta': ['timing', 'timings', 'time', 'hours', 'open', 'close', 'schedule', 'working'],
            'खुलता': ['timing', 'timings', 'open', 'hours'],
            'समय': ['timing', 'timings', 'open', 'hours'],
            'insurance': ['insurance', 'cashless', 'tpa', 'claim', 'claims'],
            'parking': ['park', 'parking', 'vehicle', 'car', 'bike', 'scooter'],
            'पार्किंग': ['parking'],
            'emergency': ['emergency', 'urgent', 'casualty', 'trauma'],
            'doctor': ['doctor', 'dr', 'specialist', 'physician', 'cardiologist'],
            'डॉक्टर': ['doctor', 'fee', 'consultation'],
            'cancel': ['cancel', 'cancellation', 'refund'],
            'wheelchair': ['wheelchair', 'ramp', 'disabled', 'accessible', 'lift']
        }

        expanded_tokens = set(tokens)
        for t in tokens:
            if t in intent_synonyms:
                expanded_tokens.update(intent_synonyms[t])

        scored = []
        for item in items:
            q_text = (item.get("question") or "").lower()
            c_text = (item.get("content") or "").lower()
            combined = f"{q_text} {c_text}"
            score = 0
            if ('pay' in tokens or 'payment' in tokens or 'kaise' in tokens) and any(w in c_text for w in ['paid', 'pay', 'payment', 'upi', 'card', 'cash']):
                score += 15
            if ('parking' in tokens or 'park' in tokens or 'पार्किंग' in tokens) and 'parking' in c_text:
                score += 15
            if ('insurance' in tokens or 'cashless' in tokens) and 'insurance' in c_text:
                score += 15
            if ('wheelchair' in tokens or 'ramp' in tokens) and 'wheelchair' in c_text:
                score += 15

            for token in expanded_tokens:
                if token in combined:
                    score += 2
                if token in q_text:
                    score += 3
                if token in c_text:
                    score += 2

            if "is missing" in c_text or "incomplete" in c_text or "does not state" in c_text:
                score -= 10

            if score > 0:
                scored.append((score, item))

        scored.sort(key=lambda x: x[0], reverse=True)

        if scored and scored[0][0] >= 3:
            top_items = [s[1] for s in scored[:2]]
            content = top_items[0]['content'].strip()

            localized = await format_faq_in_language(state.user_text, lang, top_items)
            if localized:
                response_text = f"ℹ️ {localized}"
            else:
                response_text = f"ℹ️ *Clinic Information:*\n\n{content}"
                if ('fee' in tokens or 'fees' in tokens) and any(w in content.lower() for w in ['upi', 'cash', 'card']):
                    for _, other in scored[1:]:
                        if other.get('type') == 'FEE' and '₹' in other.get('content', ''):
                            response_text += f"\n\n*Consultation Fees:*\n{other['content']}"
                            break

            faq_buttons = {
                "hi": [
                    [{"text": "📅 अपॉइंटमेंट बुक करें", "callback_data": "menu_book"}],
                    [{"text": "🔙 मुख्य मेनू", "callback_data": "menu_start"}],
                ],
                "hinglish": [
                    [{"text": "📅 Appointment Book Karein", "callback_data": "menu_book"}],
                    [{"text": "🔙 Main Menu", "callback_data": "menu_start"}],
                ],
            }.get(lang, [
                [{"text": "📅 Book Appointment", "callback_data": "menu_book"}],
                [{"text": "🔙 Back to Menu", "callback_data": "menu_start"}],
            ])

            return {
                "reply_text": response_text,
                "reply_markup": {"inline_keyboard": faq_buttons},
            }

        return {
            "reply_text": MESSAGES["unknown_query_escalate"][lang],
            "escalate_to_staff": True,
            "escalation_reason": f"UNKNOWN_FAQ_QUERY: {user_query}"
        }
    except Exception:
        return {
            "reply_text": MESSAGES["unknown_query_escalate"][lang],
            "escalate_to_staff": True,
            "escalation_reason": "FAQ_FETCH_ERROR"
        }


async def booking_flow_node(state: ReceptionistState) -> Dict[str, Any]:
    clinic_id = state.clinic_id or settings.DEFAULT_CLINIC_ID
    lang = state.language or "en"

    # Step 1: Doctor selection
    if not state.doctor_id:
        doctors = await backend.get_doctors(clinic_id)
        buttons = [[{"text": f"{d['name']} ({d['specialty']}) - ₹{d['consultationFee']}", "callback_data": f"doc_{d['id']}"}] for d in doctors]
        buttons.append([{"text": "❌ रद्द करें" if lang == "hi" else "❌ Cancel", "callback_data": "menu_cancel_flow"}])
        prompt = {
            "en": "Please choose a doctor for your consultation:",
            "hi": "कृपया परामर्श के लिए डॉक्टर चुनें:",
            "hinglish": "Kripya consultation ke liye doctor select karein:",
        }.get(lang, "Please choose a doctor for your consultation:")
        header = "📅 *अपॉइंटमेंट बुक करें*" if lang == "hi" else "📅 *Book Appointment*"
        return {"reply_text": f"{header}\n\n{prompt}", "reply_markup": {"inline_keyboard": buttons}}

    # Ensure doctor details populated in state
    doc_name = state.doctor_name
    doc_fee = state.consultation_fee
    if not doc_name or doc_fee is None:
        try:
            doc = await backend.get_doctor(state.doctor_id)
            doc_name = doc.get("name") or "Specialist"
            doc_fee = doc.get("consultationFee") or 500
        except Exception:
            doc_name = doc_name or "Specialist"
            doc_fee = doc_fee or 500

    # Step 2: Date selection
    if not state.selected_date:
        prompt = {
            "en": f"*{doc_name}* (Fee: ₹{doc_fee})\nSelect a visit date:",
            "hi": f"*{doc_name}* (शुल्क: ₹{doc_fee})\nअपनी विज़िट की तारीख चुनें:",
            "hinglish": f"*{doc_name}* (Fee: ₹{doc_fee})\nApni visit ke liye date chunein:",
        }.get(lang, f"*{doc_name}* (Fee: ₹{doc_fee})\nSelect a visit date:")
        header = "📅 *अपॉइंटमेंट की तारीख चुनें*" if lang == "hi" else "📅 *Select Date for Appointment*"
        return {
            "reply_text": f"{header}\n\n{prompt}",
            "reply_markup": {"inline_keyboard": _date_buttons(lang)},
            "doctor_name": doc_name,
            "consultation_fee": doc_fee,
        }

    # Step 3: Slot selection
    if not state.selected_slot:
        availability = await backend.get_availability(state.doctor_id, state.selected_date)
        slots = availability.get("slots", [])
        if not slots:
            no_slot_msg = (
                f"⚠️ {state.selected_date} को कोई स्लॉट उपलब्ध नहीं है। कृपया दूसरी तारीख चुनें।"
                if lang == "hi"
                else f"⚠️ No available slots found on {state.selected_date}. Please choose another date."
            )
            pick_other = "📅 दूसरी तारीख चुनें" if lang == "hi" else "📅 Pick Another Date"
            return {
                "reply_text": no_slot_msg,
                "reply_markup": {
                    "inline_keyboard": [
                        [{"text": pick_other, "callback_data": f"doc_{state.doctor_id}"}],
                        _main_menu_btn(lang)
                    ]
                }
            }

        prompt = {
            "en": "Select your preferred time slot:",
            "hi": "कृपया अपना पसंदीदा समय (स्लॉट) चुनें:",
            "hinglish": "Apna preferred time slot chunein:",
        }.get(lang, "Select your preferred time slot:")
        slot_hdr = f"⏰ *{state.selected_date} के उपलब्ध समय*" if lang == "hi" else f"⏰ *Available Slots on {state.selected_date}*"
        return {
            "reply_text": f"{slot_hdr}\n\n{prompt}",
            "reply_markup": {"inline_keyboard": _slot_buttons(slots, lang)}
        }

    # Step 4: Patient Name & Phone collection (DPDP minimal data only)
    patient_name = state.patient_name
    patient_phone = state.patient_phone
    if not patient_name or not patient_phone:
        text = (state.user_text or "").strip()
        phone_match = re.search(r'\b\d{10}\b', text)
        if phone_match:
            patient_phone = phone_match.group(0)
            patient_name = re.sub(r'\b\d{10}\b', '', text).replace(',', '').strip() or "Patient"
        else:
            prompt = {
                "en": "Please reply with your **Full Name** and **10-digit Mobile Number** to proceed:\n(Example: `Ravi Kumar, 9876543210`)",
                "hi": "कृपया आगे बढ़ने के लिए अपना **पूरा नाम** और **10 अंकों का मोबाइल नंबर** लिखें:\n(उदाहरण: `Ravi Kumar, 9876543210`)",
                "hinglish": "Kripya apna **Full Name** aur **10-digit Mobile Number** likh kar bhejein:\n(Example: `Ravi Kumar, 9876543210`)",
            }.get(lang, "Please reply with your **Full Name** and **10-digit Mobile Number**:\n(Example: `Ravi Kumar, 9876543210`)")
            return {"reply_text": prompt, "reply_markup": None}

    # Step 5: Mandatory Explicit Confirmation Interrupt
    conf_id = str(uuid.uuid4())
    display_doc = _format_doctor_name(doc_name)
    summary = {
        "en": (
            f"📋 *Please Confirm Your Appointment:*\n"
            f"• Doctor: {display_doc}\n"
            f"• Date & Time: {state.selected_date} at {state.selected_slot_time}\n"
            f"• Consultation Fee: ₹{doc_fee}\n"
            f"• Patient: {patient_name} ({patient_phone})\n\n"
            f"Do you confirm this booking?"
        ),
        "hi": (
            f"📋 *कृपया अपनी अपॉइंटमेंट की पुष्टि करें:*\n"
            f"• डॉक्टर: {display_doc}\n"
            f"• तारीख व समय: {state.selected_date}, {state.selected_slot_time}\n"
            f"• परामर्श शुल्क: ₹{doc_fee}\n"
            f"• मरीज: {patient_name} ({patient_phone})\n\n"
            f"क्या आप इस बुकिंग की पुष्टि करते हैं?"
        ),
        "hinglish": (
            f"📋 *Kripya apni appointment confirm karein:*\n"
            f"• Doctor: {display_doc}\n"
            f"• Date aur Time: {state.selected_date}, {state.selected_slot_time}\n"
            f"• Consultation Fee: ₹{doc_fee}\n"
            f"• Patient: {patient_name} ({patient_phone})\n\n"
            f"Kya aap booking confirm karte hain?"
        ),
    }.get(lang)

    confirm_btns = (
        [
            [{"text": "✅ हाँ, बुक करें", "callback_data": "confirm_yes"}],
            [{"text": "❌ नहीं, रद्द करें", "callback_data": "confirm_no"}]
        ]
        if lang == "hi"
        else [
            [{"text": "✅ Yes, Book It", "callback_data": "confirm_yes"}],
            [{"text": "❌ No, Cancel", "callback_data": "confirm_no"}]
        ]
    )
    return {
        "reply_text": summary,
        "reply_markup": {"inline_keyboard": confirm_btns},
        "patient_name": patient_name,
        "patient_phone": patient_phone,
        "doctor_name": doc_name,
        "consultation_fee": doc_fee,
        "pending_action": "book",
        "confirmation_id": conf_id,
    }


async def booking_execute_node(state: ReceptionistState) -> Dict[str, Any]:
    lang = state.language or "en"
    if not state.is_confirmed:
        cancel_msg = {
            "en": "Booking cancelled. No appointment was scheduled.",
            "hi": "बुकिंग रद्द कर दी गई है। कोई अपॉइंटमेंट दर्ज नहीं हुई।",
            "hinglish": "Booking cancel kar di gayi hai.",
        }.get(lang, "Booking cancelled. No appointment was scheduled.")
        return {
            "reply_text": cancel_msg,
            "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]},
            **_clear_flow_fields(),
        }

    try:
        conf_id = state.confirmation_id or str(uuid.uuid4())
        resp = await backend.book_appointment(
            telegram_user_id=state.telegram_user_id,
            clinic_id=state.clinic_id,
            doctor_id=state.doctor_id or "",
            starts_at=state.selected_slot or "",
            patient_name=state.patient_name or "Patient",
            patient_phone=state.patient_phone or "9876543210",
            confirmation_id=conf_id,
            idempotency_key=conf_id,
        )

        if resp.get("bookingCode"):
            code = resp["bookingCode"]
            display_doc = _format_doctor_name(resp.get("doctorName"))
            success_msg = {
                "en": (
                    f"✅ *Appointment Confirmed!*\n\n"
                    f"• Booking Code: `{code}`\n"
                    f"• Doctor: {display_doc}\n"
                    f"• Time: {state.selected_slot_time} on {state.selected_date}\n\n"
                    f"Please save this booking code and show it at the reception when you arrive."
                ),
                "hi": (
                    f"✅ *अपॉइंटमेंट सफलतापूर्वक बुक हो गई!*\n\n"
                    f"• बुकिंग कोड: `{code}`\n"
                    f"• डॉक्टर: {display_doc}\n"
                    f"• समय: {state.selected_date}, {state.selected_slot_time}\n\n"
                    f"कृपया यह कोड संभाल कर रखें और क्लिनिक पहुँचने पर रिसेप्शन पर दिखाएँ।"
                ),
                "hinglish": (
                    f"✅ *Appointment Confirm ho gayi!*\n\n"
                    f"• Booking Code: `{code}`\n"
                    f"• Doctor: {display_doc}\n"
                    f"• Time: {state.selected_slot_time}, {state.selected_date}\n\n"
                    f"Yeh code note kar lein aur clinic aane par reception par dikhayein."
                ),
            }.get(lang)
            return {
                "reply_text": success_msg,
                "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]},
                **_clear_flow_fields(),
                "booking_code": code,
            }

        err_code = resp.get("error", {}).get("code", "")
        err_msg = resp.get("error", {}).get("message", "Unable to complete booking.")
        if err_code == "SLOT_ALREADY_BOOKED" and state.doctor_id and state.selected_date:
            availability = await backend.get_availability(state.doctor_id, state.selected_date)
            slots = availability.get("slots", [])
            taken_msg = (
                "⚠️ क्षमा करें, यह स्लॉट अभी किसी और ने बुक कर लिया। कृपया कोई अन्य समय चुनें:"
                if lang == "hi"
                else "⚠️ That slot was just booked by another patient. Please pick another available slot:"
            )
            return {
                "reply_text": taken_msg,
                "reply_markup": {"inline_keyboard": _slot_buttons(slots, lang)},
                "selected_slot": None,
                "selected_slot_time": None,
            }
        return {
            "reply_text": f"⚠️ Could not complete booking: {err_msg}",
            "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]},
            **_clear_flow_fields(),
        }
    except Exception:
        err_conn = "⚠️ बुकिंग सेवा से जुड़ने में समस्या आई। कृपया पुनः प्रयास करें।" if lang == "hi" else "⚠️ Error connecting to clinic booking service. Please try again."
        return {
            "reply_text": err_conn,
            "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]},
        }


async def appointment_support_node(state: ReceptionistState) -> Dict[str, Any]:
    lang = state.language or "en"
    text = (state.user_text or "").strip()

    code_match = re.search(r'\b(APT-[A-Z0-9]{4})\b', text.upper())
    if not code_match and not state.booking_code:
        prompt = {
            "en": "To view or manage your appointment, please enter your **6-character Booking Code** (e.g. `APT-1234`) and your registered mobile number:\n(Example: `APT-ABCD 9876543210`)",
            "hi": "अपनी अपॉइंटमेंट देखने, रद्द करने या बदलने के लिए कृपया अपना **बुकिंग कोड** (उदा. `APT-1234`) और मोबाइल नंबर भेजें:\n(उदाहरण: `APT-ABCD 9876543210`)",
            "hinglish": "Apni appointment check, cancel ya change karne ke liye, apna **Booking Code** (jaise `APT-1234`) aur phone number bhejein:\n(Example: `APT-ABCD 9876543210`)",
        }.get(lang)
        return {"reply_text": prompt, "reply_markup": None}

    booking_code = code_match.group(1) if code_match else state.booking_code
    phone_match = re.search(r'\b\d{10}\b', text)
    phone = phone_match.group(0) if phone_match else None

    verify_resp = await backend.verify_appointment(state.telegram_user_id, booking_code or "", phone)

    if verify_resp.get("verified"):
        appt = verify_resp["appointment"]
        if lang == "hi":
            details = (
                f"📋 *आपकी अपॉइंटमेंट जानकारी:*\n"
                f"• कोड: `{appt['bookingCode']}`\n"
                f"• डॉक्टर: {_format_doctor_name(appt['doctorName'])} ({appt['specialty']})\n"
                f"• स्थिति: *{appt['status']}*\n"
                f"• समय: {appt['startsAt']}\n"
            )
            resched_lbl, cancel_lbl = "🔄 समय बदलें (Reschedule)", "❌ अपॉइंटमेंट रद्द करें"
        else:
            details = (
                f"📋 *Your Appointment Details:*\n"
                f"• Code: `{appt['bookingCode']}`\n"
                f"• Doctor: {_format_doctor_name(appt['doctorName'])} ({appt['specialty']})\n"
                f"• Status: *{appt['status']}*\n"
                f"• Time: {appt['startsAt']}\n"
            )
            resched_lbl, cancel_lbl = "🔄 Reschedule Appointment", "❌ Cancel Appointment"

        buttons = []
        if appt.get("status") == "BOOKED":
            buttons.append([{"text": resched_lbl, "callback_data": "resched_start"}])
            buttons.append([{"text": cancel_lbl, "callback_data": "cancel_prompt"}])
        buttons.append(_main_menu_btn(lang))
        return {
            "reply_text": details,
            "reply_markup": {"inline_keyboard": buttons},
            "appointment_id": appt["id"],
            "doctor_id": appt.get("doctorId"),
            "doctor_name": appt.get("doctorName"),
            "booking_code": appt["bookingCode"],
        }

    if verify_resp.get("locked"):
        lock_msg = (
            "🔒 सुरक्षा कारणों से कई गलत प्रयासों के बाद जांच अस्थायी रूप से रोक दी गई है। क्लिनिक स्टाफ को सूचित कर दिया गया है।"
            if lang == "hi"
            else "🔒 Too many failed verification attempts. Automated lookup is locked for security. Staff has been notified to assist you."
        )
        return {
            "reply_text": lock_msg,
            "reply_markup": None,
            "escalate_to_staff": True,
            **_clear_flow_fields(),
        }

    rem = verify_resp.get("attemptsRemaining", 2)
    fail_msg = (
        f"❌ सत्यापन विफल। इस कोड और मोबाइल नंबर से कोई अपॉइंटमेंट नहीं मिली। (शेष प्रयास: {rem})"
        if lang == "hi"
        else f"❌ Verification failed. No appointment matched that code and phone. (Attempts remaining: {rem})"
    )
    return {
        "reply_text": fail_msg,
        "reply_markup": None,
    }


async def cancel_prompt_node(state: ReceptionistState) -> Dict[str, Any]:
    lang = state.language or "en"
    if not state.appointment_id:
        no_sel = "रद्द करने के लिए कोई अपॉइंटमेंट चयनित नहीं है।" if lang == "hi" else "No appointment selected for cancellation."
        return {"reply_text": no_sel, "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]}}

    msg = {
        "en": f"⚠️ Are you sure you want to cancel appointment `{state.booking_code}` with {state.doctor_name or 'your doctor'}?",
        "hi": f"⚠️ क्या आप सचमुच अपॉइंटमेंट `{state.booking_code}` ({state.doctor_name or 'डॉक्टर'}) को रद्द करना चाहते हैं?",
        "hinglish": f"⚠️ Kya aap sach me appointment `{state.booking_code}` ({state.doctor_name or 'doctor'}) cancel karna chahte hain?",
    }.get(lang)
    yes_lbl, no_lbl = ("✅ हाँ, रद्द करें", "🔙 नहीं, रहने दें") if lang == "hi" else ("✅ Yes, Cancel It", "🔙 No, Keep It")
    return {
        "reply_text": msg,
        "reply_markup": {
            "inline_keyboard": [
                [{"text": yes_lbl, "callback_data": "cancel_confirm_yes"}],
                [{"text": no_lbl, "callback_data": "cancel_confirm_no"}]
            ]
        },
        "pending_action": "cancel",
    }


async def execute_cancel_node(state: ReceptionistState) -> Dict[str, Any]:
    lang = state.language or "en"
    if not state.is_confirmed:
        kept_msg = (
            f"आपकी अपॉइंटमेंट `{state.booking_code or ''}` अभी भी सक्रिय है और रद्द नहीं की गई।"
            if lang == "hi"
            else f"Appointment `{state.booking_code or ''}` remains active and was NOT cancelled."
        )
        return {
            "reply_text": kept_msg,
            "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]},
            **_clear_flow_fields(),
        }

    if not state.appointment_id:
        return {"reply_text": "No appointment selected for cancellation.", "reply_markup": None}

    conf_id = str(uuid.uuid4())
    resp = await backend.cancel_appointment(
        telegram_user_id=state.telegram_user_id,
        appointment_id=state.appointment_id,
        confirmation_id=conf_id,
    )

    if resp.get("success"):
        done_msg = (
            f"✅ आपकी अपॉइंटमेंट `{resp['bookingCode']}` सफलतापूर्वक रद्द कर दी गई है। यह स्लॉट अब खाली हो गया है।"
            if lang == "hi"
            else f"✅ Your appointment `{resp['bookingCode']}` has been successfully cancelled. The time slot is now released."
        )
        return {
            "reply_text": done_msg,
            "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]},
            **_clear_flow_fields(),
        }

    err = resp.get("error", {}).get("message", "Could not cancel appointment.")
    return {"reply_text": f"⚠️ Cancellation error: {err}", "reply_markup": None}


async def reschedule_flow_node(state: ReceptionistState) -> Dict[str, Any]:
    lang = state.language or "en"
    if not state.appointment_id or not state.doctor_id:
        verify_first = "समय बदलने से पहले कृपया अपनी अपॉइंटमेंट सत्यापित करें।" if lang == "hi" else "Please verify your appointment first before rescheduling."
        my_appt = "📋 मेरी अपॉइंटमेंट" if lang == "hi" else "📋 My Appointment"
        return {
            "reply_text": verify_first,
            "reply_markup": {"inline_keyboard": [[{"text": my_appt, "callback_data": "menu_lookup"}], _main_menu_btn(lang)]}
        }

    if not state.selected_date:
        date_msg = (
            f"🔄 *अपॉइंटमेंट `{state.booking_code}` का समय बदलें*\n\n{state.doctor_name or 'डॉक्टर'} के लिए नई तारीख चुनें:"
            if lang == "hi"
            else f"🔄 *Reschedule Appointment `{state.booking_code}`*\n\nSelect a new date for {state.doctor_name or 'your doctor'}:"
        )
        return {
            "reply_text": date_msg,
            "reply_markup": {"inline_keyboard": _date_buttons(lang)},
            "pending_action": "reschedule",
        }

    if not state.selected_slot:
        availability = await backend.get_availability(state.doctor_id, state.selected_date)
        slots = availability.get("slots", [])
        if not slots:
            no_slots = (
                f"⚠️ {state.selected_date} को कोई स्लॉट उपलब्ध नहीं है। कृपया दूसरी तारीख चुनें:"
                if lang == "hi"
                else f"⚠️ No open slots on {state.selected_date}. Please pick another date:"
            )
            return {
                "reply_text": no_slots,
                "reply_markup": {"inline_keyboard": _date_buttons(lang)},
                "selected_date": None,
            }
        slot_msg = (
            f"⏰ *{state.selected_date} के लिए नया समय चुनें:*"
            if lang == "hi"
            else f"⏰ *Select New Slot on {state.selected_date}:*"
        )
        return {
            "reply_text": slot_msg,
            "reply_markup": {"inline_keyboard": _slot_buttons(slots, lang)},
            "pending_action": "reschedule",
        }

    conf_id = str(uuid.uuid4())
    summary = (
        (
            f"🔄 *समय बदलने की पुष्टि करें:*\n"
            f"• पुराना कोड: `{state.booking_code}`\n"
            f"• डॉक्टर: {state.doctor_name or 'विशेषज्ञ'}\n"
            f"• नया समय: {state.selected_date}, {state.selected_slot_time}\n\n"
            f"क्या आप अपनी अपॉइंटमेंट इस नए समय पर बदलना चाहते हैं?"
        )
        if lang == "hi"
        else (
            f"🔄 *Confirm Reschedule:*\n"
            f"• Original Code: `{state.booking_code}`\n"
            f"• Doctor: {state.doctor_name or 'Specialist'}\n"
            f"• New Time: {state.selected_slot_time} on {state.selected_date}\n\n"
            f"Do you confirm moving your appointment to this new slot?"
        )
    )
    yes_r, no_r = ("✅ हाँ, समय बदलें", "❌ नहीं, पुराना समय रखें") if lang == "hi" else ("✅ Yes, Reschedule", "❌ No, Keep Original")
    return {
        "reply_text": summary,
        "reply_markup": {
            "inline_keyboard": [
                [{"text": yes_r, "callback_data": "resched_confirm_yes"}],
                [{"text": no_r, "callback_data": "resched_confirm_no"}]
            ]
        },
        "confirmation_id": conf_id,
        "pending_action": "reschedule",
    }


async def reschedule_execute_node(state: ReceptionistState) -> Dict[str, Any]:
    lang = state.language or "en"
    if not state.is_confirmed:
        unchanged = "समय परिवर्तन रद्द कर दिया गया। आपकी पुरानी अपॉइंटमेंट यथावत है।" if lang == "hi" else "Reschedule cancelled. Your original appointment remains unchanged."
        return {
            "reply_text": unchanged,
            "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]},
            **_clear_flow_fields(),
        }

    if not state.appointment_id or not state.selected_slot:
        return {"reply_text": "Missing appointment or new time slot.", "reply_markup": None}

    conf_id = state.confirmation_id or str(uuid.uuid4())
    resp = await backend.reschedule_appointment(
        telegram_user_id=state.telegram_user_id,
        appointment_id=state.appointment_id,
        new_starts_at=state.selected_slot,
        confirmation_id=conf_id,
    )

    if resp.get("success"):
        new_code = resp.get("newBookingCode")
        doc_disp = resp.get('doctorName', state.doctor_name)
        done_msg = (
            (
                f"✅ *अपॉइंटमेंट का समय बदल दिया गया!*\n\n"
                f"• नया बुकिंग कोड: `{new_code}`\n"
                f"• डॉक्टर: {doc_disp}\n"
                f"• नया समय: {state.selected_date}, {state.selected_slot_time}"
            )
            if lang == "hi"
            else (
                f"✅ *Appointment Rescheduled!*\n\n"
                f"• New Booking Code: `{new_code}`\n"
                f"• Doctor: {doc_disp}\n"
                f"• New Time: {state.selected_slot_time} on {state.selected_date}"
            )
        )
        return {
            "reply_text": done_msg,
            "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]},
            **_clear_flow_fields(),
            "booking_code": new_code,
        }

    err = resp.get("error", {}).get("message", "Could not reschedule appointment.")
    return {"reply_text": f"⚠️ Reschedule failed: {err}", "reply_markup": None}


async def manager_menu_node(state: ReceptionistState) -> Dict[str, Any]:
    if state.user_role != "MANAGER":
        return {
            "reply_text": "🔒 Clinic Manager access required. Send `/link <INVITE_CODE>` first to link your account.",
            "reply_markup": {"inline_keyboard": [[{"text": "🔙 Main Menu", "callback_data": "menu_start"}]]}
        }

    return {
        "reply_text": (
            f"🛠️ *Manager Console - {state.clinic_name}*\n\n"
            "Manage clinic details, doctors, schedules, escalations, or upload a policy PDF/DOCX directly in chat:"
        ),
        "reply_markup": {
            "inline_keyboard": [
                [{"text": "🏥 Update Clinic Info", "callback_data": "mgr_clinic"}],
                [{"text": "👨‍⚕️ Add New Doctor", "callback_data": "mgr_add_doc"}],
                [{"text": "🗓 Add Schedule / Leave", "callback_data": "mgr_sched"}],
                [{"text": "📬 Open Escalations", "callback_data": "mgr_escalations"}],
                [{"text": "📄 Upload Policy PDF/DOCX", "callback_data": "mgr_upload_hint"}],
                [{"text": "🔙 Main Menu", "callback_data": "menu_start"}],
            ]
        },
        **_clear_flow_fields(),
    }


async def manager_action_node(state: ReceptionistState) -> Dict[str, Any]:
    if state.user_role != "MANAGER":
        return {"reply_text": "🔒 Manager access required. Please link via `/link <CODE>` first.", "reply_markup": None}

    clinic_id = state.clinic_id or settings.DEFAULT_CLINIC_ID
    cb = state.callback_data or ""
    text = (state.user_text or "").strip()

    # Handle callback buttons
    if cb == "mgr_clinic":
        return {
            "reply_text": "🏥 Send updated clinic info as:\n`Name | Address | Phone`\n(Example: `City Care Clinic | 123 Health Ave, Jaipur | +91 98765 00000`)",
            "pending_action": "mgr_clinic",
        }
    if cb == "mgr_add_doc":
        return {
            "reply_text": "👨‍⚕️ Send new doctor details as:\n`Dr. Name | Specialty | Fee`\n(Example: `Dr. Amit Jain | Orthopedics | 700`)",
            "pending_action": "mgr_add_doc",
        }
    if cb == "mgr_sched":
        doctors = await backend.get_doctors(clinic_id)
        buttons = [[{"text": d["name"], "callback_data": f"mgr_sched_doc_{d['id']}"}] for d in doctors]
        buttons.append([{"text": "🔙 Manager Console", "callback_data": "menu_manager_menu"}])
        return {"reply_text": "🗓 Choose a doctor to add a schedule or leave date:", "reply_markup": {"inline_keyboard": buttons}}

    if cb.startswith("mgr_sched_doc_"):
        doc_id = cb.replace("mgr_sched_doc_", "")
        return {
            "reply_text": (
                "Send either:\n"
                "• **Leave Date**: `YYYY-MM-DD [Reason]` (e.g. `2026-12-20 Conference`)\n"
                "• **Single Day**: `weekday HH:MM-HH:MM [slotMins]` (e.g. `1 09:00-18:00 30`, where 0=Sun..6=Sat)\n"
                "• **Whole Week**: `1-6 09:00-18:00 30` or `mon-sat` (defaults to 09:00-18:00, 30m)"
            ),
            "manager_target_doctor_id": doc_id,
            "pending_action": "mgr_sched",
        }

    if cb == "mgr_escalations":
        items = await backend.list_escalations(state.telegram_user_id, clinic_id, "OPEN")
        if not items:
            return {"reply_text": "✅ No open escalations in the queue!", "reply_markup": {"inline_keyboard": [[{"text": "🔙 Manager Console", "callback_data": "menu_manager_menu"}]]}}
        msg = "📬 *Open Patient Escalations:*\n"
        buttons = []
        for esc in items[:5]:
            msg += f"\n• *{esc['reason']}*: {esc['summary'][:80]}"
            buttons.append([{"text": f"✅ Resolve ({esc['reason']})", "callback_data": f"esc_resolve_{esc['id']}"}])
        buttons.append([{"text": "🔙 Manager Console", "callback_data": "menu_manager_menu"}])
        return {"reply_text": msg, "reply_markup": {"inline_keyboard": buttons}}

    if cb.startswith("esc_resolve_"):
        esc_id = cb.replace("esc_resolve_", "")
        await backend.resolve_escalation(state.telegram_user_id, esc_id)
        return {
            "reply_text": "✅ Escalation marked as `RESOLVED`.",
            "reply_markup": {"inline_keyboard": [[{"text": "📬 View Escalations", "callback_data": "mgr_escalations"}], [{"text": "🔙 Manager Console", "callback_data": "menu_manager_menu"}]]}
        }

    if cb == "mgr_upload_hint":
        return {"reply_text": "📄 Drag and drop or attach any clinic policy `.pdf` or `.docx` file directly into this chat to extract a draft."}

    if cb.startswith("draft_clarify_"):
        draft_id = state.pending_draft_id or cb.replace("draft_clarify_", "")
        return {
            "reply_text": "✏️ Reply with your clarification or missing details (e.g. `Dr. Verma consultation fee is 500` or `Timings: Mon-Sat 9 AM - 7 PM`):",
            "pending_action": "clarify_draft",
            "pending_draft_id": draft_id,
        }

    # Handle text input for guided manager actions
    if state.pending_action == "clarify_draft" and state.pending_draft_id:
        draft = await backend.get_draft(state.telegram_user_id, state.pending_draft_id)
        updated_json = DocumentParser.apply_clarification(draft.get("extractedJson", {}), text)
        saved = await backend.update_draft(
            state.telegram_user_id,
            state.pending_draft_id,
            updated_json,
            updated_json.get("issues", {})
        )
        draft_id = saved.get("id", state.pending_draft_id)
        return {
            "reply_text": (
                f"📋 *Updated Draft Preview:*\n"
                f"• Timings: {updated_json.get('timings')}\n"
                f"• Rules: {len(updated_json.get('rules', []))} policies\n"
                f"• FAQs: {len(updated_json.get('faqCandidates', []))} items\n\n"
                "Approve and activate this updated draft?"
            ),
            "reply_markup": {
                "inline_keyboard": [
                    [{"text": "✅ Approve & Activate", "callback_data": f"draft_approve_{draft_id}"}],
                    [{"text": "✏️ Clarify Again", "callback_data": f"draft_clarify_{draft_id}"}],
                    [{"text": "❌ Reject Draft", "callback_data": f"draft_reject_{draft_id}"}],
                ]
            },
            "pending_action": None,
            "pending_draft_id": None,
        }

    if state.pending_action == "mgr_clinic":
        parts = [p.strip() for p in text.split("|")]
        if len(parts) < 3:
            return {"reply_text": "⚠️ Please use the format `Name | Address | Phone`."}
        updated = await backend.update_clinic_profile(
            state.telegram_user_id, clinic_id, {"name": parts[0], "address": parts[1], "phone": parts[2]}
        )
        return {
            "reply_text": f"✅ Clinic profile updated to *{updated.get('name', parts[0])}*.",
            "clinic_name": updated.get("name", parts[0]),
            "pending_action": None,
        }

    if state.pending_action == "mgr_add_doc":
        parts = [p.strip() for p in text.split("|")]
        if len(parts) < 3:
            return {"reply_text": "⚠️ Please use the format `Dr. Name | Specialty | Fee`."}
        fee = float(re.sub(r'[^\d.]', '', parts[2]) or "500")
        doc = await backend.create_doctor(state.telegram_user_id, clinic_id, parts[0], parts[1], fee)
        return {
            "reply_text": f"✅ Added *{doc.get('name')}* ({doc.get('specialty')}) - ₹{doc.get('consultationFee')}.",
            "pending_action": None,
        }

    if state.pending_action == "mgr_sched" and state.manager_target_doctor_id:
        leave_match = re.match(r'^(\d{4}-\d{2}-\d{2})(?:\s+(.*))?$', text)
        if leave_match:
            await backend.add_leave(state.telegram_user_id, state.manager_target_doctor_id, leave_match.group(1), leave_match.group(2))
            return {"reply_text": f"✅ Marked leave on `{leave_match.group(1)}`.", "pending_action": None, "manager_target_doctor_id": None}

        lower_sched = text.lower().strip()
        weekdays_to_add: List[int] = []
        start_t, end_t, slot_m = "09:00", "18:00", 30

        named_match = re.match(r'^(mon-sat|mon-fri|week|all)(?:\s+(\d{2}:\d{2})-(\d{2}:\d{2}))?(?:\s+(\d+))?$', lower_sched)
        range_match = re.match(r'^(?:weekday\s*[:=]?\s*)?([0-6])(?:\s*(?:\.\.|-|to)\s*([0-6]))?(?:\s+(\d{2}:\d{2})-(\d{2}:\d{2}))?(?:\s+(\d+))?$', lower_sched)

        if named_match:
            kw = named_match.group(1)
            weekdays_to_add = [1, 2, 3, 4, 5] if kw == "mon-fri" else ([0, 1, 2, 3, 4, 5, 6] if kw == "all" else [1, 2, 3, 4, 5, 6])
            start_t = named_match.group(2) or "09:00"
            end_t = named_match.group(3) or "18:00"
            slot_m = int(named_match.group(4) or "30")
        elif range_match:
            d1 = int(range_match.group(1))
            d2 = int(range_match.group(2)) if range_match.group(2) is not None else d1
            if d1 <= d2:
                weekdays_to_add = list(range(d1, d2 + 1))
            start_t = range_match.group(3) or "09:00"
            end_t = range_match.group(4) or "18:00"
            slot_m = int(range_match.group(5) or "30")

        if weekdays_to_add:
            for wd in weekdays_to_add:
                await backend.add_schedule(
                    state.telegram_user_id,
                    state.manager_target_doctor_id,
                    wd,
                    start_t,
                    end_t,
                    slot_m,
                )
            day_label = f"{len(weekdays_to_add)} days" if len(weekdays_to_add) > 1 else f"weekday {weekdays_to_add[0]}"
            return {
                "reply_text": f"✅ Added schedule for {day_label} (`{start_t}-{end_t}`, `{slot_m} min` slots).",
                "pending_action": None,
                "manager_target_doctor_id": None,
            }
        return {"reply_text": "⚠️ Invalid format. Use `YYYY-MM-DD [Reason]`, `1 09:00-18:00 30`, or `1-6 09:00-18:00 30`."}

    return {"reply_text": "Choose an option from `/manager`.", "pending_action": None}


async def escalation_node(state: ReceptionistState) -> Dict[str, Any]:
    clinic_id = state.clinic_id or settings.DEFAULT_CLINIC_ID
    lang = state.language or "en"
    reason = state.escalation_reason or "PATIENT_REQUEST"
    summary = f"Patient {state.patient_name or state.telegram_user_id} requested staff assistance: {state.user_text or ''}"

    try:
        esc_resp = await backend.create_escalation(
            clinic_id=clinic_id,
            reason=reason,
            summary=summary,
            telegram_user_id=state.telegram_user_id,
            patient_name=state.patient_name,
            patient_phone=state.patient_phone,
        )
        # Best-effort alert to linked clinic managers in Telegram
        for mgr_tg_id in esc_resp.get("notifyTelegramIds", []) or []:
            if str(mgr_tg_id) != str(state.telegram_user_id):
                try:
                    await tg_notifier.send_message(
                        mgr_tg_id,
                        f"🔔 *New Patient Escalation*\n• Reason: `{reason}`\n• Patient: {state.patient_name or 'Telegram User'}\n• Query: {state.user_text or 'Staff requested'}"
                    )
                except Exception:
                    pass
    except Exception:
        pass

    msg = {
        "en": (
            "📞 *Staff Assistance Request Logged*\n\n"
            "Our clinic reception team has been notified of your query and will assist you shortly.\n"
            "You can also reach clinic reception directly at **+91 98765 43210** during OPD hours."
        ),
        "hi": (
            "📞 *स्टाफ सहायता अनुरोध दर्ज*\n\n"
            "हमारी क्लिनिक रिसेप्शन टीम को आपका संदेश भेज दिया गया है। वे जल्द ही आपसे संपर्क करेंगे।\n"
            "आप ओपीडी समय में **+91 98765 43210** पर भी कॉल कर सकते हैं।"
        ),
        "hinglish": (
            "📞 *Staff Assistance Request Logged*\n\n"
            "Aapki request clinic reception team ko forward kar di gayi hai.\n"
            "Aap clinic hours me direct **+91 98765 43210** par bhi sampark kar sakte hain."
        ),
    }.get(lang)

    return {
        "reply_text": msg,
        "reply_markup": {"inline_keyboard": [_main_menu_btn(lang)]}
    }
