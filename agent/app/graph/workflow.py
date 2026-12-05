from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver
from app.graph.state import ReceptionistState
from app.graph.nodes import (
    ingest_node,
    safety_gate_node,
    safety_refusal_node,
    intent_router_node,
    language_prompt_node,
    clinic_selector_node,
    clinic_register_node,
    start_menu_node,
    doctor_discovery_node,
    faq_node,
    booking_flow_node,
    booking_execute_node,
    appointment_support_node,
    cancel_prompt_node,
    execute_cancel_node,
    reschedule_flow_node,
    reschedule_execute_node,
    manager_menu_node,
    manager_action_node,
    escalation_node,
)


def route_after_safety(state: ReceptionistState) -> str:
    if not state.is_safe:
        return "safety_refusal"
    return "intent_router"


def route_intent(state: ReceptionistState) -> str:
    intent = state.intent or "unknown"

    if intent == "safety_refusal":
        return "safety_refusal"
    if intent in ["start", "lang_choose"]:
        return "language_prompt"
    if intent == "clinic_choose":
        return "clinic_selector"
    if intent == "clinic_register":
        return "clinic_register"
    if intent in ["menu", "cancel_flow"]:
        return "start_menu"
    if intent == "doctors":
        return "doctor_discovery"
    if intent == "faq":
        return "faq"
    if intent in ["select_doctor", "book"]:
        return "booking_flow"
    if intent in ["select_date", "select_slot"]:
        return "reschedule_flow" if state.pending_action == "reschedule" else "booking_flow"
    if intent == "confirm_booking":
        return "booking_execute"
    if intent in ["lookup", "cancel", "reschedule"]:
        return "appointment_support"
    if intent == "cancel_prompt":
        return "cancel_prompt"
    if intent == "execute_cancel":
        return "execute_cancel"
    if intent == "resched_start":
        return "reschedule_flow"
    if intent == "execute_reschedule":
        return "reschedule_execute"
    if intent == "manager_menu":
        return "manager_menu"
    if intent == "manager_action":
        return "manager_action"
    if intent in ["talk_to_staff", "staff", "menu_staff", "unknown"]:
        return "escalation"
    return "start_menu"


def route_after_faq(state: ReceptionistState) -> str:
    if state.escalate_to_staff:
        return "escalation"
    return END


def build_workflow():
    builder = StateGraph(ReceptionistState)

    builder.add_node("ingest", ingest_node)
    builder.add_node("safety_gate", safety_gate_node)
    builder.add_node("safety_refusal", safety_refusal_node)
    builder.add_node("intent_router", intent_router_node)
    builder.add_node("language_prompt", language_prompt_node)
    builder.add_node("clinic_selector", clinic_selector_node)
    builder.add_node("clinic_register", clinic_register_node)
    builder.add_node("start_menu", start_menu_node)
    builder.add_node("doctor_discovery", doctor_discovery_node)
    builder.add_node("faq", faq_node)
    builder.add_node("booking_flow", booking_flow_node)
    builder.add_node("booking_execute", booking_execute_node)
    builder.add_node("appointment_support", appointment_support_node)
    builder.add_node("cancel_prompt", cancel_prompt_node)
    builder.add_node("execute_cancel", execute_cancel_node)
    builder.add_node("reschedule_flow", reschedule_flow_node)
    builder.add_node("reschedule_execute", reschedule_execute_node)
    builder.add_node("manager_menu", manager_menu_node)
    builder.add_node("manager_action", manager_action_node)
    builder.add_node("escalation", escalation_node)

    builder.add_edge(START, "ingest")
    builder.add_edge("ingest", "safety_gate")

    builder.add_conditional_edges(
        "safety_gate",
        route_after_safety,
        {
            "safety_refusal": "safety_refusal",
            "intent_router": "intent_router",
        },
    )

    builder.add_conditional_edges(
        "intent_router",
        route_intent,
        {
            "safety_refusal": "safety_refusal",
            "language_prompt": "language_prompt",
            "clinic_selector": "clinic_selector",
            "clinic_register": "clinic_register",
            "start_menu": "start_menu",
            "doctor_discovery": "doctor_discovery",
            "faq": "faq",
            "booking_flow": "booking_flow",
            "booking_execute": "booking_execute",
            "appointment_support": "appointment_support",
            "cancel_prompt": "cancel_prompt",
            "execute_cancel": "execute_cancel",
            "reschedule_flow": "reschedule_flow",
            "reschedule_execute": "reschedule_execute",
            "manager_menu": "manager_menu",
            "manager_action": "manager_action",
            "escalation": "escalation",
        },
    )

    builder.add_conditional_edges(
        "faq",
        route_after_faq,
        {"escalation": "escalation", END: END},
    )

    for terminal_node in (
        "safety_refusal",
        "language_prompt",
        "clinic_selector",
        "clinic_register",
        "start_menu",
        "doctor_discovery",
        "booking_flow",
        "booking_execute",
        "appointment_support",
        "cancel_prompt",
        "execute_cancel",
        "reschedule_flow",
        "reschedule_execute",
        "manager_menu",
        "manager_action",
        "escalation",
    ):
        builder.add_edge(terminal_node, END)

    checkpointer = MemorySaver()
    return builder.compile(checkpointer=checkpointer)


workflow_app = build_workflow()
