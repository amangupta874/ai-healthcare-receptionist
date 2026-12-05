import logging
import pytest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from app.main import app, RedactingLogFilter, _user_rate_buckets
from app.config import settings
from app.documents.parser import DocumentParser
from app.graph.state import ReceptionistState
from app.graph.workflow import workflow_app


@pytest.mark.asyncio
async def test_multiturn_booking_preserves_state_across_webhook_turns():
    _user_rate_buckets.clear()
    headers = {"x-telegram-bot-api-secret-token": settings.TELEGRAM_WEBHOOK_SECRET} if settings.TELEGRAM_WEBHOOK_SECRET else {}
    client = TestClient(app)

    def _msg(uid: int, text: str):
        return {
            "update_id": uid,
            "message": {
                "message_id": uid,
                "date": 1700000000,
                "from": {"id": 777001, "is_bot": False, "first_name": "Ravi"},
                "chat": {"id": 777001, "type": "private"},
                "text": text,
            },
        }

    def _cb(uid: int, data: str):
        return {
            "update_id": uid,
            "callback_query": {
                "id": f"cb_{uid}",
                "from": {"id": 777001, "is_bot": False, "first_name": "Ravi"},
                "message": {"message_id": uid, "date": 1700000000, "chat": {"id": 777001, "type": "private"}},
                "data": data,
            },
        }

    with patch("app.graph.nodes.backend.get_availability", new_callable=AsyncMock) as mock_avail, \
         patch("app.graph.nodes.backend.book_appointment", new_callable=AsyncMock) as mock_book, \
         patch("app.main.tg_client.send_message", new_callable=AsyncMock) as mock_tg_send:
        mock_avail.return_value = {
            "slots": [{"startsAt": "2026-12-10T04:30:00.000Z", "endsAt": "2026-12-10T05:00:00.000Z", "formattedTime": "10:00 AM"}]
        }
        mock_book.return_value = {
            "appointmentId": "appt-live-1",
            "bookingCode": "APT-9Z2K",
            "doctorName": "Dr. Priya Sharma",
            "status": "BOOKED",
        }

        assert client.post("/webhook", json=_cb(1, "doc_doc1"), headers=headers).status_code == 200
        assert "Select Date" in mock_tg_send.call_args.kwargs["text"]

        assert client.post("/webhook", json=_cb(2, "date_2026-12-10"), headers=headers).status_code == 200
        assert "Available Slots" in mock_tg_send.call_args.kwargs["text"]

        assert client.post("/webhook", json=_cb(3, "slot_2026-12-10T04:30:00.000Z|10:00 AM"), headers=headers).status_code == 200
        assert "Full Name" in mock_tg_send.call_args.kwargs["text"]

        assert client.post("/webhook", json=_msg(4, "Ravi Kumar, 9876543210"), headers=headers).status_code == 200
        confirm_text = mock_tg_send.call_args.kwargs["text"]
        assert "Please Confirm Your Appointment" in confirm_text
        assert "Dr. Priya Sharma" in confirm_text
        assert "₹600" in confirm_text
        assert mock_book.call_count == 0  # MUST NOT book before explicit confirmation

        assert client.post("/webhook", json=_cb(5, "confirm_yes"), headers=headers).status_code == 200
        assert "APT-9Z2K" in mock_tg_send.call_args.kwargs["text"]
        mock_book.assert_called_once()


@pytest.mark.asyncio
async def test_verified_reschedule_and_cancel_confirmation_interrupt():
    with patch("app.graph.nodes.backend.verify_appointment", new_callable=AsyncMock) as mock_verify, \
         patch("app.graph.nodes.backend.get_availability", new_callable=AsyncMock) as mock_avail, \
         patch("app.graph.nodes.backend.reschedule_appointment", new_callable=AsyncMock) as mock_resched, \
         patch("app.graph.nodes.backend.cancel_appointment", new_callable=AsyncMock) as mock_cancel:

        mock_verify.return_value = {
            "verified": True,
            "appointment": {
                "id": "appt-100",
                "bookingCode": "APT-1111",
                "doctorId": "doc1",
                "doctorName": "Dr. Priya Sharma",
                "specialty": "Cardiology",
                "status": "BOOKED",
                "startsAt": "2026-12-10T04:30:00Z",
            },
        }
        mock_avail.return_value = {
            "slots": [{"startsAt": "2026-12-11T05:30:00Z", "endsAt": "2026-12-11T06:00:00Z", "formattedTime": "11:00 AM"}]
        }
        mock_resched.return_value = {
            "success": True,
            "newBookingCode": "APT-2222",
            "doctorName": "Dr. Priya Sharma",
            "status": "BOOKED",
        }
        mock_cancel.return_value = {"success": True, "bookingCode": "APT-1111", "status": "CANCELLED"}

        cfg = {"configurable": {"thread_id": "resched_cancel_thread"}}
        # 1. Lookup
        res = await workflow_app.ainvoke({"telegram_user_id": "u1", "chat_id": 9001, "user_text": "APT-1111 9876543210"}, config=cfg)
        assert "APT-1111" in res["reply_text"]
        flat = [b["callback_data"] for r in res["reply_markup"]["inline_keyboard"] for b in r]
        assert "resched_start" in flat
        assert "cancel_prompt" in flat

        # 2. Cancel prompt interrupt does NOT cancel immediately
        res = await workflow_app.ainvoke({"telegram_user_id": "u1", "chat_id": 9001, "user_text": "", "callback_data": "cancel_prompt", "intent": None}, config=cfg)
        assert "Are you sure" in res["reply_text"]
        assert mock_cancel.call_count == 0

        # 3. Cancel confirmation NO keeps it
        res = await workflow_app.ainvoke({"telegram_user_id": "u1", "chat_id": 9001, "user_text": "", "callback_data": "cancel_confirm_no", "intent": None}, config=cfg)
        assert "NOT cancelled" in res["reply_text"]
        assert mock_cancel.call_count == 0

        # 4. Reschedule path
        res = await workflow_app.ainvoke({"telegram_user_id": "u1", "chat_id": 9001, "user_text": "APT-1111 9876543210", "callback_data": None, "intent": None}, config=cfg)
        res = await workflow_app.ainvoke({"telegram_user_id": "u1", "chat_id": 9001, "user_text": "", "callback_data": "resched_start", "intent": None}, config=cfg)
        assert "Reschedule Appointment" in res["reply_text"]
        res = await workflow_app.ainvoke({"telegram_user_id": "u1", "chat_id": 9001, "user_text": "", "callback_data": "date_2026-12-11", "intent": None}, config=cfg)
        assert "Select New Slot" in res["reply_text"]
        res = await workflow_app.ainvoke({"telegram_user_id": "u1", "chat_id": 9001, "user_text": "", "callback_data": "slot_2026-12-11T05:30:00Z|11:00 AM", "intent": None}, config=cfg)
        assert "Confirm Reschedule" in res["reply_text"]
        assert mock_resched.call_count == 0

        res = await workflow_app.ainvoke({"telegram_user_id": "u1", "chat_id": 9001, "user_text": "", "callback_data": "resched_confirm_yes", "intent": None}, config=cfg)
        assert "APT-2222" in res["reply_text"]
        mock_resched.assert_called_once()


@pytest.mark.asyncio
async def test_manager_console_and_draft_clarify_workflow():
    with patch("app.graph.nodes.backend.resolve_identity", new_callable=AsyncMock) as mock_id, \
         patch("app.graph.nodes.backend.get_draft", new_callable=AsyncMock) as mock_get_draft, \
         patch("app.graph.nodes.backend.update_draft", new_callable=AsyncMock) as mock_upd_draft:

        # 1. Patient denied manager console
        mock_id.return_value = {"role": "PATIENT", "clinicId": "11111111-1111-1111-1111-111111111111"}
        res = await workflow_app.ainvoke(ReceptionistState(telegram_user_id="p1", chat_id=9101, user_text="/manager"), config={"configurable": {"thread_id": "mgr_deny"}})
        assert "Manager access required" in res["reply_text"]

        # 2. Manager granted & clarify draft flow works
        mock_id.return_value = {"role": "MANAGER", "clinicId": "11111111-1111-1111-1111-111111111111"}
        mock_get_draft.return_value = {
            "id": "draft-1",
            "extractedJson": {"timings": None, "doctors": [{"name": "Dr. Verma", "specialty": "Dental", "consultationFee": None}], "rules": [], "faqCandidates": [], "issues": {"missing": ["Fee missing"], "conflicts": []}},
        }
        mock_upd_draft.return_value = {"id": "draft-1"}

        cfg = {"configurable": {"thread_id": "mgr_allow"}}
        res = await workflow_app.ainvoke({"telegram_user_id": "m1", "chat_id": 9102, "user_text": "/manager", "callback_data": None, "intent": None}, config=cfg)
        assert "Manager Console" in res["reply_text"]

        res = await workflow_app.ainvoke({"telegram_user_id": "m1", "chat_id": 9102, "user_text": "", "callback_data": "draft_clarify_draft-1", "intent": None}, config=cfg)
        assert "Reply with your clarification" in res["reply_text"]

        res = await workflow_app.ainvoke({"telegram_user_id": "m1", "chat_id": 9102, "user_text": "Dr. Verma consultation fee is 500", "callback_data": None, "intent": None}, config=cfg)
        assert "Updated Draft Preview" in res["reply_text"]
        mock_upd_draft.assert_called_once()


def test_rate_limiter_and_log_redaction():
    _user_rate_buckets.clear()
    headers = {"x-telegram-bot-api-secret-token": settings.TELEGRAM_WEBHOOK_SECRET} if settings.TELEGRAM_WEBHOOK_SECRET else {}
    client = TestClient(app)

    payload = {
        "update_id": 999,
        "message": {
            "message_id": 999,
            "date": 1700000000,
            "from": {"id": 888999, "is_bot": False, "first_name": "Flood"},
            "chat": {"id": 888999, "type": "private"},
            "text": "What are the clinic timings?",
        },
    }

    with patch("app.main.tg_client.send_message", new_callable=AsyncMock):
        for _ in range(20):
            resp = client.post("/webhook", json=payload, headers=headers)
            assert resp.status_code == 200
            assert resp.json()["status"] == "success"

        blocked = client.post("/webhook", json=payload, headers=headers)
        assert blocked.status_code == 200
        assert blocked.json()["status"] == "rate_limited"

    # Log filter redacts bot tokens and mobile numbers
    filt = RedactingLogFilter()
    rec = logging.LogRecord("httpx", logging.INFO, "", 0, "POST https://api.telegram.org/bot123456:ABC_xyz/sendMessage phone 9876543210", None, None)
    filt.filter(rec)
    assert "ABC_xyz" not in rec.msg
    assert "9876543210" not in rec.msg
    assert "bot[REDACTED]" in rec.msg
    assert "[PHONE_REDACTED]" in rec.msg


def test_document_clarification_fallback():
    draft = {"timings": None, "doctors": [{"name": "Dr. Patel", "specialty": "Pediatrics", "consultationFee": None}], "rules": [], "faqCandidates": [], "issues": {"missing": ["Doctor fee missing"], "conflicts": []}}
    updated = DocumentParser.apply_clarification(draft, "Dr. Patel fee is 650")
    assert updated["doctors"][0]["consultationFee"] == 650.0
    assert updated["issues"]["missing"] == []


@pytest.mark.asyncio
async def test_language_selection_locks_entire_conversation_in_hindi():
    _user_rate_buckets.clear()
    headers = {"x-telegram-bot-api-secret-token": settings.TELEGRAM_WEBHOOK_SECRET} if settings.TELEGRAM_WEBHOOK_SECRET else {}
    client = TestClient(app)

    def _msg(uid: int, text: str):
        return {
            "update_id": uid,
            "message": {
                "message_id": uid,
                "date": 1700000000,
                "from": {"id": 654321, "is_bot": False, "first_name": "Aman"},
                "chat": {"id": 654321, "type": "private"},
                "text": text,
            },
        }

    def _cb(uid: int, data: str):
        return {
            "update_id": uid,
            "callback_query": {
                "id": f"cb_{uid}",
                "from": {"id": 654321, "is_bot": False, "first_name": "Aman"},
                "message": {"message_id": uid, "date": 1700000000, "chat": {"id": 654321, "type": "private"}},
                "data": data,
            },
        }

    with patch("app.graph.nodes.backend.get_availability", new_callable=AsyncMock) as mock_avail, \
         patch("app.main.tg_client.send_message", new_callable=AsyncMock) as mock_tg_send:
        mock_avail.return_value = {
            "slots": [{"startsAt": "2026-12-10T04:30:00.000Z", "endsAt": "2026-12-10T05:00:00.000Z", "formattedTime": "10:00 AM"}]
        }

        # 1. /start asks for English or Hindi
        assert client.post("/webhook", json=_msg(1, "/start"), headers=headers).status_code == 200
        start_call = mock_tg_send.call_args.kwargs
        assert "preferred language" in start_call["text"] and "भाषा चुनें" in start_call["text"]
        btns = [b["callback_data"] for r in start_call["reply_markup"]["inline_keyboard"] for b in r]
        assert btns == ["lang_en", "lang_hi"]

        # 2. Choosing Hindi shows full Hindi menu
        assert client.post("/webhook", json=_cb(2, "lang_hi"), headers=headers).status_code == 200
        hi_menu = mock_tg_send.call_args.kwargs
        assert "गोपनीयता सूचना" in hi_menu["text"]
        hi_btn_texts = [b["text"] for r in hi_menu["reply_markup"]["inline_keyboard"] for b in r]
        assert any("अपॉइंटमेंट बुक करें" in t for t in hi_btn_texts)

        # 3. Even an English-worded FAQ stays locked in Hindi
        assert client.post("/webhook", json=_msg(3, "What are the clinic timings?"), headers=headers).status_code == 200
        faq_call = mock_tg_send.call_args.kwargs
        assert "सोमवार से शनिवार" in faq_call["text"]

        # 4. Booking contact input with English letters stays locked in Hindi
        assert client.post("/webhook", json=_cb(4, "doc_doc1"), headers=headers).status_code == 200
        assert "तारीख चुनें" in mock_tg_send.call_args.kwargs["text"]
        assert client.post("/webhook", json=_cb(5, "date_2026-12-10"), headers=headers).status_code == 200
        assert client.post("/webhook", json=_cb(6, "slot_2026-12-10T04:30:00.000Z|10:00 AM"), headers=headers).status_code == 200
        assert "पूरा नाम" in mock_tg_send.call_args.kwargs["text"]
        assert client.post("/webhook", json=_msg(7, "Ravi Kumar, 9876543210"), headers=headers).status_code == 200
        assert "पुष्टि करें" in mock_tg_send.call_args.kwargs["text"]


@pytest.mark.asyncio
async def test_clinic_and_hospital_switcher():
    _user_rate_buckets.clear()
    headers = {"x-telegram-bot-api-secret-token": settings.TELEGRAM_WEBHOOK_SECRET} if settings.TELEGRAM_WEBHOOK_SECRET else {}
    client = TestClient(app)

    def _msg(uid: int, text: str):
        return {
            "update_id": uid,
            "message": {
                "message_id": uid,
                "date": 1700000000,
                "from": {"id": 999111, "is_bot": False, "first_name": "Patient"},
                "chat": {"id": 999111, "type": "private"},
                "text": text,
            },
        }

    def _cb(uid: int, data: str):
        return {
            "update_id": uid,
            "callback_query": {
                "id": f"cb_{uid}",
                "from": {"id": 999111, "is_bot": False, "first_name": "Patient"},
                "message": {"message_id": uid, "date": 1700000000, "chat": {"id": 999111, "type": "private"}},
                "data": data,
            },
        }

    with patch("app.graph.nodes.backend.resolve_identity", new_callable=AsyncMock) as mock_id, \
         patch("app.graph.nodes.backend.get_doctors", new_callable=AsyncMock) as mock_docs, \
         patch("app.graph.nodes.backend.get_clinic_profile", new_callable=AsyncMock) as mock_profile, \
         patch("app.main.tg_client.send_message", new_callable=AsyncMock) as mock_tg_send:
        # Even a Manager account linked to City Care should be able to browse Apex Hospital
        mock_id.return_value = {"role": "MANAGER", "clinicId": "11111111-1111-1111-1111-111111111111"}
        mock_docs.return_value = [{"id": "doc_apex_1", "name": "Dr. Meera Nair", "specialty": "Orthopedics", "consultationFee": 800}]
        mock_profile.side_effect = lambda cid: (
            {"id": cid, "name": "Apex Multi-Specialty Hospital"}
            if cid == "55555555-5555-5555-5555-555555555555"
            else {"id": cid, "name": "City Care Clinic"}
        )

        # 1. Typing "Switch Clinic / Hospital" opens hospital selector (does not escalate)
        assert client.post("/webhook", json=_msg(1, "Switch Clinic / Hospital"), headers=headers).status_code == 200
        choose_call = mock_tg_send.call_args.kwargs
        assert "Select Clinic or Hospital" in choose_call["text"]
        cb_data = [b["callback_data"] for r in choose_call["reply_markup"]["inline_keyboard"] for b in r]
        assert "clinic_set_55555555-5555-5555-5555-555555555555" in cb_data

        # 2. Pick Apex Multi-Specialty Hospital -> menu greets with new hospital name
        assert client.post("/webhook", json=_cb(2, "clinic_set_55555555-5555-5555-5555-555555555555"), headers=headers).status_code == 200
        menu_call = mock_tg_send.call_args.kwargs
        assert "Apex Multi-Specialty Hospital" in menu_call["text"]

        # 3. Next turn stays in Apex Hospital (does not revert to manager's City Care Clinic)
        assert client.post("/webhook", json=_cb(3, "menu_doctors"), headers=headers).status_code == 200
        mock_docs.assert_awaited_with("55555555-5555-5555-5555-555555555555", specialty=None)
        assert "Dr. Meera Nair" in mock_tg_send.call_args.kwargs["text"]


@pytest.mark.asyncio
async def test_in_chat_clinic_registration():
    _user_rate_buckets.clear()
    headers = {"x-telegram-bot-api-secret-token": settings.TELEGRAM_WEBHOOK_SECRET} if settings.TELEGRAM_WEBHOOK_SECRET else {}
    client = TestClient(app)

    def _msg(uid: int, text: str):
        return {
            "update_id": uid,
            "message": {
                "message_id": uid,
                "date": 1700000000,
                "from": {"id": 777444, "is_bot": False, "first_name": "Teacher"},
                "chat": {"id": 777444, "type": "private"},
                "text": text,
            },
        }

    def _cb(uid: int, data: str):
        return {
            "update_id": uid,
            "callback_query": {
                "id": f"cb_{uid}",
                "from": {"id": 777444, "is_bot": False, "first_name": "Teacher"},
                "message": {"message_id": uid, "date": 1700000000, "chat": {"id": 777444, "type": "private"}},
                "data": data,
            },
        }

    with patch("app.main.tg_client.send_message", new_callable=AsyncMock) as mock_tg_send:
        # 1. Switch clinic screen includes Register button
        assert client.post("/webhook", json=_cb(1, "clinic_choose"), headers=headers).status_code == 200
        btns = [b["callback_data"] for r in mock_tg_send.call_args.kwargs["reply_markup"]["inline_keyboard"] for b in r]
        assert "clinic_register" in btns

        # 2. Tap Register -> prompts Name | Address | Phone
        assert client.post("/webhook", json=_cb(2, "clinic_register"), headers=headers).status_code == 200
        assert "Name | Address | Phone" in mock_tg_send.call_args.kwargs["text"]

        # 3. Submit details -> creates clinic, links user as MANAGER, offers Manager Console
        assert client.post("/webhook", json=_msg(3, "Metro Care Hospital | Sector 18, Noida | +91 98111 22334"), headers=headers).status_code == 200
        done_call = mock_tg_send.call_args.kwargs
        assert "Metro Care Hospital" in done_call["text"]
        assert "METRO123" in done_call["text"]
        done_btns = [b["callback_data"] for r in done_call["reply_markup"]["inline_keyboard"] for b in r]
        assert "menu_manager_menu" in done_btns


