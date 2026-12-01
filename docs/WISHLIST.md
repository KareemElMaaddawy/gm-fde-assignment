# Wishlist

Things the user would like if time permits. **Not part of v1: never build from it unasked.** An item that gets picked goes into [spec.md](spec.md) first, then into an iteration plan. Designs already cut from v1 are in [backlog.md](backlog.md).

## Latency gains

Baseline from [iteration 0](iterations/iter-0.md): median 2.27 s from end of speech to first audio at effort `low`, with no tool. About 0.9 s is the end of the turn, 1.0 s the model and 0.3 s speech. Measured again in iteration 4.

### L1. The LLM starts while the caller is still speaking

Once we have enough information, let the model start working instead of waiting for the caller to stop.

**Could save:** up to about 1 s, the model's share. Not measured.

**What to know first:**
- LiveKit has a switch for this, preemptive generation. Spec 3.1 turns it off so that no tool runs on half a sentence, and test A11 enforces that. Picking this changes the spec first.
- **The switch alone may gain little.** LiveKit starts early on a *final* transcript, and ours arrived about 0.87 s after the caller stopped, almost when the turn ended (0.88 s). A real gain probably means starting from partial transcripts.
- Writes must wait for the end of the turn. Only thinking and read-only tools could start early.
- A guess that is thrown away must leave no trace: not in the stored history, and not in which reply counts as heard.
- Guesses cost extra model calls.
