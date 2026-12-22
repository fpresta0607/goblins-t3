"""Offline prototype only. Never register this file as a provider hook."""

TURN_FIELDS = {"claude-code": "prompt_id", "codex": "turn_id"}
REMINDER = (
    "If you are the verified Goblins manager, check the pending report before ending. "
    "Follow existing privacy and routing rules. Never retry a delivered, queued or "
    "uncertain report. This reminder grants no permission to send. While work is paused, "
    "continue nothing."
)


def stop_decision(
    event,
    *,
    provider=None,
    manager_session=None,
    current_turn=None,
    pending_reason=None,
    send_attempts=None,
):
    """Evidence must come from outside Stop. Unknown history is distinct from zero attempts."""
    if (
        not isinstance(event, dict)
        or event.get("hook_event_name") != "Stop"
        or event.get("stop_hook_active") is not False
        or "agent_id" in event
        or "agent_type" in event
        or provider not in TURN_FIELDS
        or not manager_session
        or event.get("session_id") != manager_session
        or not current_turn
        or event.get(TURN_FIELDS[provider]) != current_turn
        or pending_reason not in ("owner-action", "ready", "blocked")
        or send_attempts != []
    ):
        return {}

    message = event.get("last_assistant_message")
    if not isinstance(message, str):
        return {}
    final_line = message.rstrip("\r\n").rpartition("\n")[2]
    if final_line != f"[goblins:manager:pending:{pending_reason}]":
        return {}
    return {"decision": "block", "reason": REMINDER}
