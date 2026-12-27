# Connecting an existing booking platform

The platform owns appointment inventory. In the simulator, a PostgreSQL transaction implements the same reservation operation that the production adapter would request over HTTPS.

```mermaid
flowchart LR
    P[Booking platform] -->|visit.created or visit.changed| I[Webhook inbox]
    I --> G[Repair call graph]
    G -->|Create outbound call| T[Telephony provider]
    T -->|Digit, speech transcript or call status| I
    G -->|Read windows and commit reservation| P
    G -->|Unresolved case| H[Operator queue]
    H -->|Decision and reviewer identity| G
    G --> D[(PostgreSQL and audit outbox)]
    D --> M[(MongoDB call_runs)]
```

| Contract | Request and result |
|---|---|
| Platform → inbox | `POST /webhooks/bookings` carries event ID, visit ID, revision and event type. Validate provider authentication, deduplicate the event, persist it, then acknowledge. Ignore older booking revisions. |
| Telephony → inbox | `POST /webhooks/calls` maps provider call ID and event ID to a call attempt. Separate unanswered calls, answered calls with no input, keypad digits and speech transcripts. Check suppression before starting each outbound attempt. |
| Agent → platform | `GET /visits/{id}` and `GET /availability?date=…` read the current reservation and windows. `POST /reservation-changes` carries operation, expected revision, target slot and idempotency key. The platform updates both slots atomically. |
| Reviewer → graph | `POST /handoffs/{id}/resolve` takes an authorized operator’s decision and resumes the stored graph thread. Keep priority and the original customer statement visible. |

**Data ownership.** PostgreSQL holds customers, technicians, visits, slots, active and historical reservations, waitlist positions, call responses, review tasks, checkpoints and an audit outbox. MongoDB groups transcripts, extractions, evidence and decision history by attempt. Join the two using the attempt ID.

**Failure handling.** A conflict triggers a fresh availability read and a new offer. After a timeout on a booking write, look up the idempotency key before announcing success or retrying. Model failure creates a review task and retains the reservation. A MongoDB outage leaves the committed audit payload in the outbox for replay. A pending review pauses only its own thread.

The endpoints and provider adapter above are integration contracts. The submitted application uses a CLI event source and local databases.
