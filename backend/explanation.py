"""Optional language assistance over deterministic recovery facts.

The model can select a wording style and reorder approved fact sentences.
All rendered facts, drafts and action deadlines come from server calculations.
"""

from __future__ import annotations

import json
from datetime import datetime

import requests

from .llm import ModelConfig, gemini_json, opencode_json, provider_configs, safe_failure


def _money(amount: int) -> str:
    return f"₹{amount:,}"


def _time(value: str) -> str:
    return datetime.fromisoformat(value).strftime("%d %b %Y, %H:%M IST")


def _plan(decision: dict, selected: dict | None) -> dict | None:
    candidates = decision.get("viable", []) if decision["state"] == "replace" else []
    if decision["state"] == "keep":
        candidates = [decision["keep_plan"]]
    if selected is None:
        return candidates[0] if decision["state"] == "keep" else None
    for candidate in candidates:
        if candidate["id"] == selected.get("id"):
            return candidate
    raise ValueError(
        "Select a currently feasible plan before requesting an explanation."
    )


def _facts(decision: dict, plan: dict | None) -> dict[str, tuple[str, str]]:
    state = decision["state"]
    result = {
        "status": {
            "replace": (
                "The original coach is unreachable under the revised estimate. Compare the feasible replacements.",
                "On the revised estimate, you would miss the original coach. Feasible replacement options are available.",
            ),
            "keep": (
                "The original coach remains reachable with the transfer buffer.",
                "You can keep the original coach with the required transfer time.",
            ),
            "escalate": (
                "No replacement satisfies every travel constraint.",
                "There is no feasible replacement within the current constraints.",
            ),
            "cancelled": (
                "The inbound flight is cancelled. A replacement inbound journey must be confirmed.",
                "First confirm another way into Delhi. The inbound flight is cancelled.",
            ),
            "clarify": (
                "A revised arrival time is required before evaluating connections.",
                "Please confirm the revised arrival so we can check your connections.",
            ),
        }[state]
    }
    if decision.get("readiness"):
        when = _time(decision["readiness"])
        result["readiness"] = (
            f"Estimated Delhi readiness is {when}, including the transfer buffer.",
            f"With the required transfer time, you could be ready in Delhi at {when}.",
        )
    if plan:
        cash = _money(plan["cash_inr"])
        arrival = _time(plan["arrival"])
        result["plan"] = (
            f"The reviewed plan arrives in Manali at {arrival}. New party spending is {cash}.",
            f"With this plan, you would reach Manali at {arrival} and spend an additional {cash} for the party.",
        )
        if plan.get("hotel_contact"):
            result["hotel"] = (
                f"The estimated hotel arrival of {_time(plan['hotel_arrival'])} exceeds the room hold deadline.",
                f"Ask the hotel about holding the room until {_time(plan['hotel_arrival'])}. Your estimated arrival is after its current hold deadline.",
            )
        if plan.get("activity_at_risk"):
            result["activity"] = (
                f"Estimated activity readiness at {_time(plan['activity_ready'])} exceeds the activity start.",
                f"You may miss the activity because your estimated readiness is {_time(plan['activity_ready'])}.",
            )
        at_risk = _money(plan["total_at_risk_inr"])
        result["exposure"] = (
            f"Prepaid amounts at risk total {at_risk}.",
            f"A total of {at_risk} in prepaid bookings is currently at risk.",
        )
    elif decision.get("budget_shortfall_inr") is not None:
        shortfall = _money(decision["budget_shortfall_inr"])
        result["shortfall"] = (
            f"The minimum shortfall among otherwise feasible quotes is {shortfall}.",
            f"You would need at least {shortfall} more for an otherwise feasible quote.",
        )
    if decision.get("potential_refund_inr") is not None:
        refund = _money(decision["potential_refund_inr"])
        result["refund"] = (
            f"A possible coach refund of {refund} requires supplier approval. New spending remains unchanged.",
            f"You may request a coach refund of {refund}, subject to supplier approval. Budget for the full new fare.",
        )
    result["policy"] = {
        "review": (
            "Fictional clause D1 reaches the review threshold. Actual carrier delay evidence is required.",
            "The estimated delay qualifies for review under fictional D1. Obtain actual carrier evidence before any assessment.",
        ),
        "below_threshold": (
            "The estimated delay is below fictional clause D1's review threshold.",
            "The reported delay is below the review threshold in fictional clause D1.",
        ),
        "separate_review": (
            "Fictional D1 requires a separate cancellation review.",
            "Ask for a separate review of the cancellation under fictional D1.",
        ),
        "unknown": (
            "Policy coverage remains unknown. Obtain the applicable terms and human review.",
            "Confirm the applicable terms with a human reviewer to assess coverage.",
        ),
    }[decision["policy_check"]]
    return result


def _tasks(
    decision: dict, plan: dict | None, request: dict
) -> tuple[list[dict], list[dict]]:
    case = request["case"]
    bookings = {booking["kind"]: booking for booking in request["bookings"]}
    actions, drafts = [], []
    as_of = datetime.fromisoformat(decision["clock"])

    def task(identifier: str, text: str, deadline: str | None = None) -> None:
        actions.append({"id": identifier, "text": text, "deadline": deadline})

    def draft(identifier: str, kind: str, subject: str, body: str) -> None:
        drafts.append(
            {
                "id": identifier,
                "recipient": kind,
                "subject": subject,
                "body": "Hello, " + body + " Thank you.",
            }
        )

    if decision["state"] == "cancelled":
        task(
            "inbound",
            "Contact the flight provider to confirm an alternative inbound journey.",
        )
        draft(
            "inbound",
            "Flight provider",
            "Request alternative inbound journey",
            f"My flight booking {bookings['Flight']['id']} is shown as cancelled. Could you confirm available inbound alternatives and applicable booking terms?",
        )
    elif decision["state"] == "clarify":
        task("arrival", "Obtain the revised flight arrival time.")
        draft(
            "arrival",
            "Flight provider",
            "Request updated arrival time",
            f"Could you confirm the revised arrival time for flight booking {bookings['Flight']['id']}?",
        )
    elif decision["state"] == "escalate":
        task(
            "support",
            "Review unavailable options and ask travel support for feasible alternatives.",
        )
    elif decision["state"] == "replace" and not plan:
        earliest_expiry = min(quote["expires"] for quote in decision["viable"])
        task(
            "compare",
            "Review the eligible quotes and choose your preferred option before the first quote expires.",
            earliest_expiry,
        )
    if plan:
        if plan.get("expires"):
            task(
                "quote",
                "Ask the supplier to confirm quote availability before its expiry.",
                plan["expires"],
            )
        if plan.get("hotel_contact"):
            estimated = _time(plan["hotel_arrival"])
            if datetime.fromisoformat(case["hold_until"]) <= as_of:
                message = f"The hotel hold deadline has passed. Contact the hotel now about availability until {estimated} before paying for a replacement."
            else:
                message = f"Before committing to or paying for a replacement, request written confirmation that the hotel will hold the room until {estimated}."
            task("hotel", message, case["hold_until"])
            draft(
                "hotel",
                "Hotel",
                "Request written late check-in confirmation",
                f"I have hotel booking {bookings['Hotel']['id']}. Disruption has changed my estimated hotel arrival to {estimated}. Could you confirm in writing whether the room can be held until then, and whether any additional conditions apply?",
            )
        if plan.get("activity_at_risk"):
            ready = _time(plan["activity_ready"])
            deadline = bookings["Activity"]["start"]
            timing = (
                "The activity start has passed. Contact the provider now"
                if datetime.fromisoformat(deadline) <= as_of
                else "Contact the activity provider"
            )
            task(
                "activity",
                f"{timing} about readiness at {ready}. Ask whether rescheduling is possible.",
                deadline,
            )
            draft(
                "activity",
                "Activity provider",
                "Request options for a potentially missed activity",
                f"I have activity booking {bookings['Activity']['id']}. My estimated readiness is {ready}. Could you confirm whether later participation or rescheduling is available, and any relevant terms?",
            )
    if decision.get("potential_refund_inr") is not None:
        task(
            "refund",
            "Request a possible coach refund before the cutoff.",
            case["refund_cutoff"],
        )
        draft(
            "refund",
            "Coach provider",
            "Request coach refund review",
            f"My coach booking {bookings['Coach']['id']} may be missed due to a flight disruption. Could you review my refund eligibility and confirm the applicable terms in writing?",
        )
    if decision["policy_check"] in ("review", "separate_review"):
        task(
            "evidence",
            "Obtain written carrier evidence of the actual delay or cancellation for human policy review.",
        )
        draft(
            "evidence",
            "Flight provider",
            "Request written disruption evidence",
            f"Could you supply written confirmation of the disruption and actual outcome for flight booking {bookings['Flight']['id']}?",
        )
    elif decision["policy_check"] == "unknown":
        task(
            "policy",
            "Obtain the relevant policy wording and ask a human reviewer to assess coverage.",
        )
    # Stable ordering makes imminent deadlines visible and preserves all tasks.
    actions.sort(
        key=lambda action: (
            action["deadline"] is None,
            datetime.fromisoformat(action["deadline"])
            if action["deadline"]
            else datetime.max,
        )
    )
    return actions, drafts


def _choose_wording(
    facts: dict, state: str, config: ModelConfig
) -> tuple[int, list[str], dict]:
    if not config.key:
        raise ValueError("No model API key configured.")
    topics = list(facts)
    # The model receives only approved sentence alternatives and state. It
    # cannot write arbitrary text or change numbers, policy, or destinations.
    payload = {
        "model": config.model,
        "instructions": (
            "Choose a concise or reassuring wording style for all supplied facts. "
            "Return all fact IDs exactly once in a helpful reading order, starting "
            "with status. Only select the provided wording and facts."
        ),
        "input": json.dumps(
            {
                "state": state,
                "approved_facts": {
                    name: {"concise": variants[0], "reassuring": variants[1]}
                    for name, variants in facts.items()
                },
            },
            ensure_ascii=False,
        ),
        "text": {
            "format": {
                "type": "json_schema",
                "name": "explanation_selection",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {
                        "style": {"type": "string", "enum": ["concise", "reassuring"]},
                        "order": {
                            "type": "array",
                            "items": {"type": "string", "enum": topics},
                        },
                    },
                    "required": ["style", "order"],
                    "additionalProperties": False,
                },
            }
        },
        "max_output_tokens": 256,
        "store": False,
    }
    if config.provider == "opencode":
        choice, metadata = opencode_json(
            config,
            payload["instructions"],
            payload["input"],
            payload["text"]["format"]["schema"],
            1024,
            (5, 30),
        )
    elif config.provider == "gemini":
        choice, metadata = gemini_json(
            config,
            payload["instructions"],
            payload["input"],
            payload["text"]["format"]["schema"],
            1024,
            (5, 30),
        )
    else:
        response = requests.post(
            "https://api.openai.com/v1/responses",
            headers={"Authorization": f"Bearer {config.key}"},
            json=payload,
            timeout=(5, 15),
        )
        response.raise_for_status()
        envelope = response.json()
        if envelope.get("status") != "completed":
            raise ValueError("Model explanation incomplete.")
        text = "".join(
            part["text"]
            for item in envelope.get("output", [])
            if item.get("type") == "message"
            for part in item.get("content", [])
            if part.get("type") == "output_text"
        )
        choice = json.loads(text)
        metadata = {
            "provider": config.provider,
            "model": config.model,
            "model_version": envelope.get("model"),
        }
    style = choice["style"]
    order = choice["order"]
    if style not in ("concise", "reassuring") or not isinstance(order, list):
        raise ValueError("Invalid wording selection.")
    if len(order) != len(topics) or set(order) != set(topics) or order[0] != "status":
        raise ValueError("Invalid fact ordering.")
    return int(style == "reassuring"), order, metadata


def explain(
    decision: dict, selected: dict | None, request: dict, live: bool = False
) -> dict:
    """Explain a server-calculated decision using approved language.

    The request and decision must originate from validated server data.
    """
    plan = _plan(decision, selected)
    facts = _facts(decision, plan)
    actions, drafts = _tasks(decision, plan, request)
    style, order = 0, list(facts)
    mode, warnings = "offline", []
    metadata = {}
    if live:
        failures = []
        for config in provider_configs():
            try:
                style, order, metadata = _choose_wording(
                    facts, decision["state"], config
                )
                mode = "live"
                if failures:
                    warnings.append(
                        f"Primary provider unavailable ({'; '.join(failures)}). Used {config.provider} fallback."
                    )
                break
            except (
                requests.RequestException,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                IndexError,
            ) as exc:
                failures.append(f"{config.provider}: {safe_failure(exc)}")
        if mode == "offline":
            warnings.append(
                "Live wording assistance unavailable. Showing the rule-based explanation."
            )
    result = {
        "summary": " ".join(facts[topic][style] for topic in order),
        "next_actions": actions,
        "provider_drafts": drafts,
        "mode": mode,
        "warnings": warnings,
    }
    if metadata:
        result["model_metadata"] = metadata
    return result
