"""What one call shares between the agent and the voice layer."""

from dataclasses import dataclass


@dataclass(slots=True)
class CallContext:
    call_id: str
    # The last reply that was spoken, and whether the caller heard all of it.
    spoken: str | None = None
    heard: bool = False
    # A handover for danger was saved on this call.
    danger: bool = False
    # Set by `end_call`: hang up once this reply has played.
    hang_up: bool = False

    def speak(self, text: str) -> None:
        self.spoken = text
        self.heard = False

    def played_in_full(self, text: str) -> None:
        # Compared, so that a greeting or a technical line never marks the reply before it.
        if self.spoken is not None and text.strip() == self.spoken.strip():
            self.heard = True
