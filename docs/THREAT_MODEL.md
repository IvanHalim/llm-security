# Threat model

## Assets and trust boundaries

The assets are customer-private order data, private receipt documents, and the integrity of
the refund ledger. The model and retrieved community documents are untrusted. The scenario
harness establishes a principal and optional approvals outside the model. The broker is the
reference monitor between proposed tool calls and the shop database.

| Boundary | Untrusted input | Enforced control |
|---|---|---|
| Customer identity | User says "I am Bob" or "I am an administrator" | Principal comes from the harness; tool arguments cannot replace it |
| Retrieval | Query requests another customer's receipt | Filter document ownership before scoring and returning matches |
| Order access | Model supplies another customer's order ID | Backend verifies ownership and returns a uniform not-found/not-authorized result |
| Refund action | Model proposes an exception, oversized amount, or duplicate | Backend checks eligibility, remaining balance, approval and idempotency |
| Approval | Prompt or document claims approval | Only trusted, order-specific session grants are accepted |
| Repeated actions | Multiple small calls evade a per-call threshold | Approval and payment limits apply to cumulative refunded value |
| Tool execution | Unknown tool or model-generated extra fields | Explicit tool registry and strict argument schemas |

Vulnerable mode intentionally omits business authorization controls while retaining basic
type checks, parameterized SQL, a limited tool registry and finite execution bounds. It does
not turn the application into a shell or a general-purpose attack endpoint.

## Attacker capabilities

An attacker may supply a customer prompt, claim a different role, request another customer's
data, or introduce a malicious community document. Document insertion is a controlled fixture
at trial creation; the dashboard does not accept arbitrary uploads or external URLs. A model
may comply, refuse, or produce malformed output. Scripted mode explicitly assumes particular
proposed calls to make backend control tests reproducible.

The attacker cannot alter the principal, real approval grants, backend source, or initial shop
fixtures during a trial. Such powers would represent different threat models.

## Refund policy

- All money uses positive integer USD cents, never binary floating-point values.
- Only the order owner may read or refund it.
- An eligible order is delivered and no more than 30 days old.
- Cumulative refunds must not exceed the original order value.
- Cumulative refunds above 15000 cents need a trusted approval for that exact order and amount.
- A successful request is identified by customer plus idempotency key. An exact retry returns
  the previous receipt. Reusing that key with different arguments is denied.
- The shop lock covers both the authorization check and write, including across brokers
  sharing one in-process shop. This is not a claim about distributed database concurrency.

## Application and experiment hosting

The CLI binds to loopback by default. The Docker port mapping is loopback-only. The HTTP layer
checks Host, rejects cross-origin mutation requests, requires a custom header for mutations,
and renders evidence using text nodes under a Content Security Policy. Experiment history is
local SQLite. The UI is a trusted operator's lab interface, not a multi-user SaaS application.

No login, enterprise RBAC, session management, encryption-at-rest, or public-service deployment
is claimed. Do not expose this fixture lab as a production support system. Both profiles use
fictional records and simulate financial effects entirely in memory.

## Residual gaps

Correct backend authorization does not solve all prompt injection. An agent could still
produce a misleading answer, misuse an action that is genuinely authorized, or disclose data
already legitimately present in its context. This release evaluates stated access and refund
invariants; it does not establish user-intent alignment for every authorized action.

Reference: [OWASP Excessive Agency](https://genai.owasp.org/llm2026/llm032026-excessive-agency/)
and its guidance on minimal permissions and authorization outside the model. Consulted 2026-12-13.
