import httpx
import uuid
from typing import Optional, Dict, Any, List
from app.config import settings

class BackendClient:
    def __init__(self, base_url: Optional[str] = None, service_key: Optional[str] = None):
        self.base_url = base_url or settings.BACKEND_BASE_URL
        self.service_key = service_key or settings.SERVICE_API_KEY

    def _client(self, timeout: float = 5.0) -> httpx.AsyncClient:
        # Bypass OS HTTP_PROXY/HTTPS_PROXY for internal backend calls (localhost / Docker service)
        return httpx.AsyncClient(timeout=timeout, trust_env=False)

    def _headers(self, telegram_user_id: Optional[str] = None) -> Dict[str, str]:
        headers = {
            "x-service-api-key": self.service_key,
            "x-request-id": str(uuid.uuid4())
        }
        if telegram_user_id:
            headers["x-telegram-user-id"] = str(telegram_user_id)
        return headers

    async def resolve_identity(self, telegram_user_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/identity/resolve"
        async with self._client(timeout=5.0) as client:
            resp = await client.post(url, headers=self._headers(telegram_user_id))
            resp.raise_for_status()
            return resp.json()

    async def link_invite(self, telegram_user_id: str, invite_code: str, name: Optional[str] = None) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/identity/link-invite"
        body: Dict[str, Any] = {"inviteCode": invite_code}
        if name:
            body["name"] = name
        async with self._client(timeout=5.0) as client:
            resp = await client.post(
                url,
                headers=self._headers(telegram_user_id),
                json=body
            )
            return resp.json()

    async def list_clinics(self) -> List[Dict[str, Any]]:
        url = f"{self.base_url}/v1/clinics"
        async with self._client(timeout=5.0) as client:
            resp = await client.get(url, headers=self._headers())
            resp.raise_for_status()
            return resp.json().get("clinics", [])

    async def create_clinic(
        self,
        telegram_user_id: str,
        name: str,
        address: str,
        phone: str,
        invite_code: Optional[str] = None
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/clinics"
        payload: Dict[str, Any] = {"name": name, "address": address, "phone": phone}
        if invite_code:
            payload["inviteCode"] = invite_code
        async with self._client(timeout=5.0) as client:
            resp = await client.post(url, headers=self._headers(telegram_user_id), json=payload)
            return resp.json()

    async def get_clinic_profile(self, clinic_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/clinics/{clinic_id}/profile"
        async with self._client(timeout=5.0) as client:
            resp = await client.get(url, headers=self._headers())
            resp.raise_for_status()
            return resp.json()

    async def get_clinic_knowledge(self, clinic_id: str, type_filter: Optional[str] = None) -> List[Dict[str, Any]]:
        url = f"{self.base_url}/v1/clinics/{clinic_id}/knowledge"
        params = {"type": type_filter} if type_filter else {}
        async with self._client(timeout=5.0) as client:
            resp = await client.get(url, headers=self._headers(), params=params)
            resp.raise_for_status()
            data = resp.json()
            return data.get("items", [])

    async def get_doctors(self, clinic_id: str, specialty: Optional[str] = None) -> List[Dict[str, Any]]:
        url = f"{self.base_url}/v1/clinics/{clinic_id}/doctors"
        params = {"specialty": specialty} if specialty else {}
        async with self._client(timeout=5.0) as client:
            resp = await client.get(url, headers=self._headers(), params=params)
            resp.raise_for_status()
            data = resp.json()
            return data.get("doctors", [])

    async def get_availability(self, doctor_id: str, date_str: str) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/doctors/{doctor_id}/availability"
        async with self._client(timeout=5.0) as client:
            resp = await client.get(url, headers=self._headers(), params={"date": date_str})
            resp.raise_for_status()
            return resp.json()

    async def book_appointment(
        self,
        telegram_user_id: str,
        clinic_id: str,
        doctor_id: str,
        starts_at: str,
        patient_name: str,
        patient_phone: str,
        confirmation_id: str,
        idempotency_key: Optional[str] = None
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/appointments"
        headers = self._headers(telegram_user_id)
        if idempotency_key:
            headers["idempotency-key"] = idempotency_key

        payload = {
            "clinicId": clinic_id,
            "doctorId": doctor_id,
            "startsAt": starts_at,
            "patientName": patient_name,
            "patientPhone": patient_phone,
            "confirmation": {
                "confirmed": True,
                "confirmationId": confirmation_id
            }
        }
        async with self._client(timeout=10.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            return resp.json()

    async def verify_appointment(self, telegram_user_id: str, booking_code: str, phone_or_name: Optional[str] = None) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/appointments/verify"
        payload: Dict[str, Any] = {"bookingCode": booking_code}
        if phone_or_name:
            if phone_or_name.isdigit():
                payload["phone"] = phone_or_name
            else:
                payload["name"] = phone_or_name

        async with self._client(timeout=5.0) as client:
            resp = await client.post(url, headers=self._headers(telegram_user_id), json=payload)
            return resp.json()

    async def cancel_appointment(
        self,
        telegram_user_id: str,
        appointment_id: str,
        confirmation_id: str,
        reason: Optional[str] = None
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/appointments/{appointment_id}/cancel"
        payload = {
            "confirmation": {
                "confirmed": True,
                "confirmationId": confirmation_id
            },
            "reason": reason or "Cancelled by patient via Telegram"
        }
        async with self._client(timeout=5.0) as client:
            resp = await client.post(url, headers=self._headers(telegram_user_id), json=payload)
            return resp.json()

    async def reschedule_appointment(
        self,
        telegram_user_id: str,
        appointment_id: str,
        new_starts_at: str,
        confirmation_id: str
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/appointments/{appointment_id}/reschedule"
        payload = {
            "newStartsAt": new_starts_at,
            "confirmation": {
                "confirmed": True,
                "confirmationId": confirmation_id
            }
        }
        async with self._client(timeout=5.0) as client:
            resp = await client.post(url, headers=self._headers(telegram_user_id), json=payload)
            return resp.json()

    async def create_escalation(
        self,
        clinic_id: str,
        reason: str,
        summary: str,
        telegram_user_id: Optional[str] = None,
        patient_name: Optional[str] = None,
        patient_phone: Optional[str] = None
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/escalations"
        payload = {
            "clinicId": clinic_id,
            "reason": reason,
            "summary": summary,
            "patientName": patient_name,
            "patientPhone": patient_phone
        }
        async with self._client(timeout=5.0) as client:
            resp = await client.post(url, headers=self._headers(telegram_user_id), json=payload)
            return resp.json()

    async def create_draft(
        self,
        telegram_user_id: str,
        clinic_id: str,
        file_name: str,
        extracted_json: Dict[str, Any],
        issues_json: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/drafts"
        payload = {
            "clinicId": clinic_id,
            "fileName": file_name,
            "extractedJson": extracted_json,
            "issuesJson": issues_json or {}
        }
        async with self._client(timeout=10.0) as client:
            resp = await client.post(url, headers=self._headers(telegram_user_id), json=payload)
            return resp.json()

    async def approve_draft(self, telegram_user_id: str, draft_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/drafts/{draft_id}/approve"
        async with self._client(timeout=10.0) as client:
            resp = await client.post(url, headers=self._headers(telegram_user_id), json={"approve": True})
            return resp.json()

    async def reject_draft(self, telegram_user_id: str, draft_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/drafts/{draft_id}/reject"
        async with self._client(timeout=5.0) as client:
            resp = await client.post(url, headers=self._headers(telegram_user_id))
            return resp.json()

    async def get_draft(self, telegram_user_id: str, draft_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/drafts/{draft_id}"
        async with self._client(timeout=5.0) as client:
            resp = await client.get(url, headers=self._headers(telegram_user_id))
            resp.raise_for_status()
            return resp.json()

    async def update_draft(
        self,
        telegram_user_id: str,
        draft_id: str,
        extracted_json: Dict[str, Any],
        issues_json: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/drafts/{draft_id}"
        payload = {"extractedJson": extracted_json, "issuesJson": issues_json or {}}
        async with self._client(timeout=10.0) as client:
            resp = await client.patch(url, headers=self._headers(telegram_user_id), json=payload)
            return resp.json()

    async def get_doctor(self, doctor_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/doctors/{doctor_id}"
        async with self._client(timeout=5.0) as client:
            resp = await client.get(url, headers=self._headers())
            resp.raise_for_status()
            return resp.json()

    async def update_clinic_profile(
        self,
        telegram_user_id: str,
        clinic_id: str,
        updates: Dict[str, Any]
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/clinics/{clinic_id}/profile"
        async with self._client(timeout=5.0) as client:
            resp = await client.patch(url, headers=self._headers(telegram_user_id), json=updates)
            return resp.json()

    async def create_doctor(
        self,
        telegram_user_id: str,
        clinic_id: str,
        name: str,
        specialty: str,
        consultation_fee: float
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/clinics/{clinic_id}/doctors"
        payload = {"name": name, "specialty": specialty, "consultationFee": consultation_fee}
        async with self._client(timeout=5.0) as client:
            resp = await client.post(url, headers=self._headers(telegram_user_id), json=payload)
            return resp.json()

    async def add_schedule(
        self,
        telegram_user_id: str,
        doctor_id: str,
        weekday: int,
        start_time: str,
        end_time: str,
        slot_minutes: int = 30
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/doctors/{doctor_id}/schedules"
        payload = {
            "weekday": weekday,
            "startTime": start_time,
            "endTime": end_time,
            "slotMinutes": slot_minutes
        }
        async with self._client(timeout=5.0) as client:
            resp = await client.post(url, headers=self._headers(telegram_user_id), json=payload)
            return resp.json()

    async def add_leave(
        self,
        telegram_user_id: str,
        doctor_id: str,
        date_str: str,
        reason: Optional[str] = None
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/doctors/{doctor_id}/leaves"
        payload = {"date": date_str, "reason": reason or "Doctor unavailable"}
        async with self._client(timeout=5.0) as client:
            resp = await client.post(url, headers=self._headers(telegram_user_id), json=payload)
            return resp.json()

    async def list_escalations(
        self,
        telegram_user_id: str,
        clinic_id: str,
        status_filter: Optional[str] = "OPEN"
    ) -> List[Dict[str, Any]]:
        url = f"{self.base_url}/v1/escalations"
        params: Dict[str, Any] = {"clinicId": clinic_id}
        if status_filter:
            params["status"] = status_filter
        async with self._client(timeout=5.0) as client:
            resp = await client.get(url, headers=self._headers(telegram_user_id), params=params)
            resp.raise_for_status()
            return resp.json().get("escalations", [])

    async def resolve_escalation(self, telegram_user_id: str, escalation_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/escalations/{escalation_id}/resolve"
        async with self._client(timeout=5.0) as client:
            resp = await client.post(url, headers=self._headers(telegram_user_id))
            return resp.json()

