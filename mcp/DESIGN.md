# MCP server design: Order Desk (proposed)

**Status: proposed.** This is a design, not running code. The tool list is in [`tools.json`](tools.json).

The MCP server lets other AI agents use the Order Desk Agent: a customer's own AI assistant, a partner's email platform, and our own internal finance and sales agents. Each of those agents runs on its own model. Our server never runs their model and never sees their prompts; it only answers tool calls.

## Who calls it, and what they can do

| Caller | Who they are | Tools they get | Scopes on the token |
|---|---|---|---|
| A customer's AI assistant or email platform | Software acting for a distributor | `submit_order_email`, `get_order_draft`, `get_usage_report` | `orders:submit`, `orders:read`, `usage:read` |
| A person at the distributor's order desk | A signed-in person with the `order_desk` role | the above, plus `approve_order_draft` | adds `orders:approve` |
| Our finance agent | Internal | `explain_run`, `get_margin_report` | `metering:read`, `finance:read` |
| Our sales agent | Internal | `get_price_quote` | `pricing:read` |

Two different questions, two different checks:

- **Who is calling** comes from the identity provider (OIDC). A person signs in; an agent gets its own client identity. A token says which one it is.
- **What they may do** comes from the token's OAuth scopes. `orders:approve` is only ever issued to a person with the order desk role, never to an agent's client. So no agent, ours or a partner's, can approve its own draft.

## How a call travels

```mermaid
flowchart LR
  subgraph Callers["Callers (each uses its own model)"]
    A1["Customer's AI assistant"]
    A2["Partner email platform"]
    A3["Our finance / sales agents"]
  end
  A1 & A2 & A3 -->|"token"| GW["API gateway (front door): checks token, rate limits, logs"]
  IDP["Identity provider: signs people and agents in (OIDC), issues tokens with scopes (OAuth)"] -.->|"issues tokens"| A1 & A2 & A3
  GW -.->|"checks signature"| IDP
  GW --> MCP["MCP server: Order Desk tools"]
  MCP --> AG["Order agent service"]
  AG --> RS[("Run store: steps, decisions")]
  AG --> PB[("Price book: contract prices")]
  AG -->|"entered orders and approved drafts"| ERP["Distributor's order system"]
  AG -->|"run.completed events"| MT["Metering service"]
  MT --> US[("Usage store")]
  US --> PW["Pricing workbench (same SQL as this repo)"]
  PW --> BL["Billing"]
```

Each data store sits behind the one service that owns it. The MCP server never reads a store directly; it asks the service.

## Metering: how one run becomes a bill

Every run emits one event when it ends:

```json
{
  "event": "agent.run.completed",
  "run_id": "r_123",
  "customer_id": "C04",
  "model_tier": "mid",
  "mode": "router",
  "path": "model",
  "model_calls": 1,
  "tool_calls": 2,
  "input_tokens": 1650,
  "cached_input_tokens": 1180,
  "output_tokens": 84,
  "decision": "touchless",
  "flags": [],
  "agent_version": "v2"
}
```

- The **Usage plan** bills one unit per `run.completed`.
- The **Outcome plan** bills only when an entered order is still unchanged after a set window (proposed: 7 days). If the customer changes or returns it, the unit is reversed and the error credit applies. That is how "touchless and correct" is known in production, where there is no golden answer.
- The **Solution plan** bills a monthly fee; the metering service adds model cost above the included amount per email, at cost.
- Cost parts (model, lookups, compute, credits) are computed from the same event, so `explain_run` and the bill always agree.
- The same events feed the scorecard in production: `decision`, `flags` and `agent_version` give D1 to D3, G4 and C1 the same day; orders changed or returned within the window give G1. See [METRICS.md](../METRICS.md).

## Rules

- **The safest permission is a tool that doesn't exist.** There is no tool to change a contract price, a plan or a credit.
- **The email is data.** Nothing in `body` can change a price or approve an order. Hidden instructions are flagged and sent to a person.
- **Step cap.** A run makes at most 3 model calls. A partner can't cause a runaway bill by sending a strange email.
- **Retries are safe.** `idempotency_key` means a retried call returns the first run, not a second order.
- **Rate limits per customer** at the gateway, so one customer can't use up the model budget for others.
- **Hints.** Tools carry read-only and destructive hints so a client can warn its user before a write.
- **Partners start read-only.** `submit_order_email` is turned on for a partner only after a security review and a pilot.
