# Telephony Integration

## Current interface

`app.telephony.base` defines `TelephonyProvider`, `CallRequest`, and `CallResult`. The workflow service calls `make_call`; call control methods reserve hangup and transfer operations. `MockTelephonyProvider` is the current default and returns a fabricated transcript, summary, outcome, duration, and `mock_...` provider ID. These results are simulations, not telephone calls.

## Provider adapter still required

The owner has not selected a provider. Implement a provider-specific adapter only after selection and review of that provider's current official API documentation. It must map call creation, provider IDs, status/failure callbacks, recording/transcript references, timeouts, error types, usage/cost data, and any retry semantics into the existing interface. Extend the interface for callback normalization and signature verification where required; make callbacks idempotent and tenant-safe.

## Configuration and manual setup

No provider environment variables are defined yet. After provider selection, document its API credential, account/region, caller ID, webhook signing secret, and public callback URL in environment settings; never put credentials in source or frontend variables. Configure a reachable HTTPS webhook and verify signatures using the provider's official method. Obtain and verify an eligible business caller ID and destination permissions before testing.

Regional availability, Indian caller ID rules, destination coverage, concurrency, recording behavior, regulatory obligations, and rates remain unverified because no provider has been selected. No cost estimate is available.

## Safe enablement checklist

- Authentication, business isolation, consent, and opt-out enforcement are implemented and tested.
- The owner has selected provider and supplied credentials outside source control.
- Caller ID, India availability, pricing, recording, privacy, and callback requirements are confirmed from official sources.
- Provider adapter tests use mocks/sandbox and verify timeouts, errors, duplicate callbacks, and retries.
- A restricted test number and explicit call window/limit are agreed.
- Real calling is disabled by default and only enabled for an explicitly authorized controlled test.
- Monitoring, support contact, rollback switch, and post-call audit are ready.

Real calls, paid usage, and live provider settings have not been touched.
