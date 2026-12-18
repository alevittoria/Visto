"""Versioned strict technical decision schema and decoder; no UI verdict rules."""

from uuid import uuid4

from visto.adapters.command_codec import decode_command
from visto.application.context import AgentContext
from visto.domain.models import (
    Act,
    AgentDecision,
    AskUser,
    Assessment,
    Conclude,
    EffectAssessment,
    EffectVerdict,
    Finding,
    ModelUsage,
    ObserveAfter,
    SemanticVerdict,
    ViewAttachments,
)
from visto.domain.validation import validate_decision


def obj(**properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


STRING = {"type": "string", "maxLength": 8000}
INTEGER = {"type": "integer", "minimum": 0, "maximum": 3600000}
EVIDENCE = {"type": "array", "items": STRING, "minItems": 1, "maxItems": 8}
CITATIONS = {"type": "array", "items": STRING, "minItems": 0, "maxItems": 8}


def enum(*values):
    return {"type": "string", "enum": list(values)}


COMMAND = {
    "anyOf": [
        obj(kind=enum("tap"), x=INTEGER, y=INTEGER),
        obj(kind=enum("long_press"), x=INTEGER, y=INTEGER, duration_ms=INTEGER),
        obj(
            kind=enum("swipe"),
            start_x=INTEGER,
            start_y=INTEGER,
            end_x=INTEGER,
            end_y=INTEGER,
            duration_ms=INTEGER,
        ),
        obj(kind=enum("type_text"), text=STRING),
        obj(kind=enum("back")),
        obj(kind=enum("home")),
        obj(kind=enum("enter")),
    ]
}
SCHEMA = obj(
    rationale=STRING,
    working_plan=STRING,
    previous_effect={
        "anyOf": [
            {"type": "null"},
            obj(
                action_id=STRING,
                verdict=enum("achieved", "not_achieved", "unclear"),
                explanation=STRING,
                observation_ids=EVIDENCE,
            ),
        ]
    },
    next={
        "anyOf": [
            obj(kind=enum("act"), command=COMMAND, timeout_ms=INTEGER),
            obj(kind=enum("observe_after"), delay_ms=INTEGER),
            obj(kind=enum("ask_user"), question=STRING),
            obj(
                kind=enum("view_attachments"),
                attachment_ids={"type": "array", "items": STRING, "minItems": 1, "maxItems": 4},
            ),
            obj(
                kind=enum("conclude"),
                verdict=enum("passed", "failed", "inconclusive"),
                explanation=STRING,
                observation_ids=EVIDENCE,
                findings={
                    "type": "array",
                    "items": obj(
                        explanation=STRING, observation_ids=CITATIONS, attachment_ids=CITATIONS
                    ),
                    "minItems": 0,
                    "maxItems": 20,
                },
            ),
        ]
    },
)


def check_schema(value, schema):
    """Validate our deliberately small JSON-schema subset before constructing values."""
    if "anyOf" in schema:
        for variant in schema["anyOf"]:
            try:
                check_schema(value, variant)
                return
            except ValueError:
                pass
        raise ValueError("No supported decision variant")
    kind = schema["type"]
    if kind == "null":
        valid = value is None
    elif kind == "object":
        valid = type(value) is dict and set(value) == set(schema["properties"])
        if valid:
            for key, child in schema["properties"].items():
                check_schema(value[key], child)
    elif kind == "string":
        valid = type(value) is str and len(value) <= schema.get("maxLength", 8000)
    elif kind == "integer":
        valid = type(value) is int and schema["minimum"] <= value <= schema["maximum"]
    elif kind == "array":
        valid = type(value) is list and schema["minItems"] <= len(value) <= schema["maxItems"]
        if valid:
            for item in value:
                check_schema(item, schema["items"])
    else:
        raise ValueError("Unsupported schema")
    if not valid or ("enum" in schema and value not in schema["enum"]):
        raise ValueError("Malformed decision field")


def _references(context: AgentContext) -> dict[str, str]:
    """The short labels presented this turn, mapped back to real identifiers.

    The model cites labels (O1..., A1); real identifiers are also accepted so a
    decision that echoes one is never rejected for style. Unknown references stay
    unresolved and fail validation, which stays strict.
    """
    labels = {
        f"O{i + 1}": image.observation.observation_id
        for i, image in enumerate(context.images)
    }
    if context.previous_action is not None:
        labels["A1"] = context.previous_action.action_id
    return labels


def decode_decision(
    payload, context: AgentContext, usage: ModelUsage, to_source=lambda command: command
) -> AgentDecision:
    """`to_source` maps a command from the presented image's pixels to the screenshot's."""
    check_schema(payload, SCHEMA)
    refs = _references(context)

    def real(reference):
        return refs.get(reference, reference)

    decision_id = uuid4().hex
    run_id = context.run.run_id
    nxt = payload["next"]
    match nxt["kind"]:
        case "act":
            choice = Act(to_source(decode_command(nxt["command"])), nxt["timeout_ms"])
        case "observe_after":
            choice = ObserveAfter(nxt["delay_ms"])
        case "ask_user":
            choice = AskUser(nxt["question"])
        case "view_attachments":
            choice = ViewAttachments(tuple(nxt["attachment_ids"]))
        case "conclude":
            choice = Conclude(
                Assessment(
                    run_id,
                    decision_id,
                    SemanticVerdict(nxt["verdict"]),
                    nxt["explanation"],
                    tuple(real(i) for i in nxt["observation_ids"]),
                    tuple(
                        Finding(
                            item["explanation"],
                            tuple(real(i) for i in item["observation_ids"]),
                            tuple(real(i) for i in item["attachment_ids"]),
                        )
                        for item in nxt["findings"]
                    ),
                )
            )
    effect = payload["previous_effect"]
    if effect is not None:
        effect = EffectAssessment(
            real(effect["action_id"]),
            EffectVerdict(effect["verdict"]),
            effect["explanation"],
            tuple(real(i) for i in effect["observation_ids"]),
        )
    decision = AgentDecision(
        decision_id,
        run_id,
        context.current_observation_id,
        tuple(i.observation.observation_id for i in context.images),
        choice,
        payload["rationale"],
        payload["working_plan"],
        context.run.configuration.identity,
        usage,
        effect,
        tuple(a.page.attachment_id for a in context.attachments),
    )
    validate_decision(
        decision,
        context.run,
        tuple(i.observation for i in context.images),
        context.current_observation_id,
        context.previous_action,
        context.seen_attachment_ids,
        context.seen_observation_ids,
    )
    return decision


def without_keywords(schema, keywords: frozenset[str]):
    """A copy of the schema without the named constraint keywords.

    Some providers reject bounds such as `maxLength`; the full schema is still
    enforced locally by `check_schema` on every decoded decision.
    """
    if isinstance(schema, dict):
        result = {}
        for key, value in schema.items():
            if key == "properties":
                # Property names are data, never keywords.
                result[key] = {name: without_keywords(v, keywords) for name, v in value.items()}
            elif key not in keywords:
                result[key] = without_keywords(value, keywords)
        return result
    if isinstance(schema, list):
        return [without_keywords(item, keywords) for item in schema]
    return schema
