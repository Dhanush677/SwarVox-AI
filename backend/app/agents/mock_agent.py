from app.models import Event


def _text_value(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _objective_sentence(objective: object) -> str | None:
    text = _text_value(objective)
    if not text:
        return None

    text = text.rstrip(".!? ")
    if text.lower().startswith("to "):
        text = text[3:]
    if not text:
        return None

    return f"My goal is to {text[0].lower()}{text[1:]}."


def _appointment_details(payload: dict[str, object]) -> tuple[str | None, str | None, str | None]:
    nested = payload.get("appointment")
    details = nested if isinstance(nested, dict) else payload
    service = _text_value(details.get("service"))
    date = _text_value(
        details.get("scheduled_date") or details.get("date") or details.get("preferred_date")
    )
    time = _text_value(
        details.get("scheduled_time") or details.get("time") or details.get("preferred_time")
    )
    return service, date, time


def build_intro_message(
    event: Event,
    business_name: str | None,
    objective: object = None,
) -> str:
    customer = event.customer_payload
    name = _text_value(customer.get("name")) or "there"
    business = _text_value(business_name)
    caller = f"Hi {name}, this is SwarVox"
    caller += f" calling on behalf of {business}." if business else " calling."
    objective_context = _objective_sentence(objective)

    if event.event_type == "appointment.created":
        service, date, time = _appointment_details(event.payload)
        when = " on ".join(value for value in (date, time) if value)
        if service:
            context = f"I'm calling to confirm your appointment about {service}"
        else:
            context = "I'm calling to confirm your appointment"
        if when:
            context += f" scheduled for {when}"
        context += "."
    elif event.event_type == "lead.created":
        service = _text_value(event.payload.get("service"))
        context = (
            f"You recently asked about {service}."
            if service
            else "I'm following up on your recent request."
        )
    else:
        context = "I'm following up on your recent request."

    if objective_context:
        context = f"{context} {objective_context}"
    return f"{caller} {context}"
