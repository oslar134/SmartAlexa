"""Alexa request/response logic, usable both by /alexa and the web simulator.

The skill contract is real Alexa JSON, but it is driven by the same storage
functions as the web UI. That lets us test every intent on the school computer
without an Echo Dot.
"""

from __future__ import annotations

import re

import storage


def response(text: str, reprompt: str | None = None, end: bool = True, attributes=None) -> dict:
    result = {
        "version": "1.0",
        "sessionAttributes": attributes or {},
        "response": {
            "outputSpeech": {"type": "PlainText", "text": text},
            "shouldEndSession": end,
        },
    }
    if reprompt:
        result["response"]["reprompt"] = {
            "outputSpeech": {"type": "PlainText", "text": reprompt}
        }
    return result


def speech_text(result: dict) -> str:
    return result.get("response", {}).get("outputSpeech", {}).get("text", "")


def _slots(intent: dict) -> dict[str, str | None]:
    raw = intent.get("slots") or {}
    return {
        key: (value.get("value") if isinstance(value, dict) else value)
        for key, value in raw.items()
    }


def _find_car(name: str | None, attributes: dict) -> dict | None:
    cars = storage.list_cars()
    if name:
        wanted = name.strip().lower()
        for car in cars:
            if wanted in car["name"].lower() or (
                car.get("registration") and wanted in car["registration"].lower()
            ):
                return car
    selected = attributes.get("car_id")
    if selected:
        for car in cars:
            if car["id"] == selected:
                return car
    return cars[0] if len(cars) == 1 else None


def handle(request: dict) -> dict:
    """Handle a raw Alexa request envelope."""
    if not isinstance(request, dict):
        raise ValueError("Begäran måste vara ett JSON-objekt.")
    details = request.get("request") or {}
    request_type = details.get("type", "IntentRequest")
    attributes = dict((request.get("session") or {}).get("attributes") or {})

    if request_type == "LaunchRequest":
        count = len(storage.list_cars())
        text = (
            "Hej! SmartAlexa är redo. "
            + (f"Du har {count} bilar. " if count else "Du har inga bilar ännu. ")
            + "Säg till exempel 'senaste reparation på Volvon' eller 'logga bromsar'."
        )
        return response(text, "Vad vill du veta?", end=False, attributes=attributes)

    intent = details.get("intent") or {}
    name = intent.get("name") or request_type
    slots = _slots(intent)

    if name in {"AMAZON.CancelIntent", "AMAZON.StopIntent"}:
        return response("Okej, hej då!")

    if name == "AMAZON.HelpIntent":
        return response(
            "Du kan fråga om en bil, be om senaste reparationen eller logga en ny. "
            "Till exempel: 'logga bromsar på Volvon, 42000 km, 1200 kronor'.",
            "Vad vill du göra?",
            end=False,
            attributes=attributes,
        )

    if name == "CreateProject":
        project_name = str(slots.get("name") or "").strip()
        if not project_name:
            return response(
                "Vad ska projektet heta?", "Säg ett namn.", end=False, attributes=attributes
            )
        try:
            storage.create_project(project_name)
        except ValueError as exc:
            return response(str(exc), end=True, attributes=attributes)
        return response(f"Projektet {project_name} är skapat.", attributes=attributes)

    car = _find_car(slots.get("car"), attributes)
    if car:
        attributes["car_id"] = car["id"]

    if name == "AskAboutCar":
        if not car:
            return response(
                "Jag hittade ingen bil. Lägg till en bil i webbgränssnittet först."
            )
        tree = storage.list_nodes(car["project_id"])
        active = [node for node in tree if not node["deleted_at"]]
        last = max(active, key=lambda n: (n["performed_at"], n["id"])) if active else None
        details_text = " • ".join(
            part
            for part in [car.get("registration"), str(car["model_year"]) if car.get("model_year") else None]
            if part
        )
        text = f"{car['name']}"
        if details_text:
            text += f" ({details_text})"
        text += f" har {len(active)} reparationer."
        if last:
            text += f" Senaste var {last['title']} den {last['performed_at']}."
        return response(text, attributes=attributes)

    if name == "LastRepair":
        if not car:
            return response("Jag vet inte vilken bil du menar. Prova att säga bilens namn.")
        tree = storage.list_nodes(car["project_id"])
        active = [node for node in tree if not node["deleted_at"]]
        if not active:
            return response(f"Det finns inga reparationer för {car['name']} ännu.")
        last = max(active, key=lambda n: (n["performed_at"], n["id"]))
        cost = f" och kostade {last['cost_sek']} kronor" if last["cost_sek"] else ""
        return response(
            f"Senaste reparationen på {car['name']} var {last['title']} "
            f"den {last['performed_at']}{cost}.",
            attributes=attributes,
        )

    if name == "LogRepair":
        if not car:
            return response(
                "Vilken bil gäller det?", "Säg bilens namn och vad som hände.", end=False,
                attributes=attributes,
            )
        title = str(slots.get("title") or "").strip()
        if not title:
            return response(
                "Vad hände med bilen?", "Till exempel: bytte bromsskivor.", end=False,
                attributes=attributes,
            )
        repair = {
            "title": title,
            "description": str(slots.get("description") or title),
            "system": slots.get("system"),
            "performed_at": slots.get("date") or "",
            "mileage_km": slots.get("km"),
            "cost_sek": slots.get("cost"),
        }
        try:
            node = storage.create_node_from_chat(car["project_id"], repair)
        except ValueError as exc:
            return response(str(exc), end=True, attributes=attributes)
        system = next(
            (s for s in storage.list_systems(car["project_id"]) if s["id"] == node["system_id"]),
            None,
        )
        where = f" under {system['name']}" if system else ""
        return response(f"Sparat: {node['title']}{where} på {car['name']}.", attributes=attributes)

    return response(
        "Jag förstod inte riktigt. Du kan säga 'senaste reparation', "
        "'berätta om bilen' eller 'logga bromsar'.",
        "Vad vill du göra?",
        end=False,
        attributes=attributes,
    )


def simulate(utterance: str, project_id: int | None = None) -> dict:
    """Turn a written Swedish command into an Alexa request and handle it."""
    text = str(utterance or "").strip()
    if not text:
        raise ValueError("Säg eller skriv ett kommando.")

    lower = text.lower()
    cars = storage.list_cars()
    car = next((c for c in cars if c["name"].lower() in lower), None)
    if project_id:
        car = next((c for c in cars if c["project_id"] == project_id), car) or car

    systems = []
    for item in cars:
        systems.extend(storage.list_systems(item["project_id"]))
    system = next(
        (s for s in systems if s["name"].lower() in lower),
        None,
    )

    km = re.search(r"(\d+)\s*km", lower)
    cost = re.search(r"(\d+)\s*(kr|kronor)", lower)

    if "senaste" in lower or "sista reparation" in lower:
        name, slots = "LastRepair", {}
    elif "berätta" in lower or "status" in lower or "hur mår" in lower:
        name, slots = "AskAboutCar", {}
    elif "nytt projekt" in lower or "skapa projekt" in lower:
        name = "CreateProject"
        slots = {"name": re.sub(
            r"^(skapa|nytt)\s+projekt\s*(heter\s*)?", "", text, flags=re.I
        ).strip()}
    elif re.search(r"\b(logga|registrera|spara|byt|bytte|reparation)\b", lower):
        name = "LogRepair"
        title = re.sub(
            r"\b(logga|registrera|spara)\b", "", text, flags=re.I
        )
        if car:
            title = re.sub(re.escape(car["name"]), "", title, flags=re.I)
        if system:
            title = re.sub(re.escape(system["name"]), "", title, flags=re.I)
        title = re.sub(r"\b(på|i)\b.*$", "", title, flags=re.I)
        title = re.sub(r"\d+\s*(km|kr|kronor)", "", title, flags=re.I)
        slots = {
            "title": " ".join(title.split()) or "Reparation",
            "system": system["name"] if system else None,
            "km": km.group(1) if km else None,
            "cost": cost.group(1) if cost else None,
        }
    else:
        name, slots = "UnknownIntent", {}

    slots = {key: value for key, value in slots.items() if value is not None}
    if car:
        slots["car"] = car["name"]
    request = {
        "request": {"type": "IntentRequest", "intent": {"name": name, "slots": slots}},
        "session": {"attributes": {"car_id": car["id"]} if car else {}},
    }
    return handle(request)
