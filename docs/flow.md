# Call and scheduling flow

```mermaid
flowchart TD
    A[Check outbound permission] --> B[Calling agent records event]
    B -->|Free text| C[Detail agent: Qwen extraction]
    B -->|Keypad or call status| D[Decision agent]
    C -->|FAQ question| F[E5 retrieval and answer support check]
    C -->|Intent and visit details| D
    F --> D
    D -->|Missing information or full window| E[Ask a specific question]
    E -->|Next customer turn| B
    D -->|Unclear, urgent, opt-out or unknown price| H[Pause for human review]
    H -->|Retain or cancel| S[Booking transaction]
    D -->|Accepted booking change| S
    S --> L[Persist outcome and deliver audit]
    D -->|No answer| L
    L -->|After ten booked calls| W[Offer vacancies in waitlist order]
    W -->|Explicit acceptance| S
```

The state carries the visit and attempt IDs, current phase, original input, collected fields, retry counts, FAQ evidence, and decision reason. A thread spans multiple CLI turns. A distinct event ID identifies each incoming response. PostgreSQL checkpoints allow a human reviewer to resume the thread after a process restart.
