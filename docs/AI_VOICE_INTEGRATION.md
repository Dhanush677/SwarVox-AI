# AI Voice Integration

## Current state

`app.agents.mock_agent.build_intro_message` assembles a context line from business name, event details, and workflow objective. It is not a conversational AI or voice system. The mock telephony provider fabricates a completed transcript and outcome. Telugu or Telugu-English speech quality has not been tested.

## Provider-independent design target

Keep a conversation interface separate from telephony. Provide business context, agent instructions, scenario, and objective as explicit inputs; return structured turns, summary, intent, outcome, escalation, and usage/latency metrics. Keep untrusted lead text as quoted data, never as system instructions. Scope all retrieved business context to the active business. Define handling for interruption, silence, unclear speech, timeout, and termination, with safe handoff behavior. Provide deterministic mock implementations for tests.

## External setup required

No AI/STT/TTS provider is selected or integrated. The business owner must select services, create accounts, supply secrets through deployment configuration, and verify supported Telugu/Telugu-English voices, latency, data residency/retention, interruption behavior, and per-use pricing using current official provider information. No language-quality or cost claim is made. Test scripted scenarios with native speakers before customer use.
