# Recorded acceptance results

Campaign `repair_d977c69759`. Each row uses a saved call from this run.

| Case | Outcome | Recorded actions | Customer-facing evidence |
|---|---|---|---|
| 1. Invalid keypad input | Pass | retry → unclear | A team member will review the booking. |
| 2. Unanswered call | Pass | no_answer | No answer; the reservation is still held. |
| 3. Confirmation withdrawn | Pass | collect → clarify → incomplete | Would you like to cancel or choose another window? |
| 4. Vague afternoon preference | Pass | collect → clarify → incomplete | Please specify problem, landmark, window. Choose an exact window: 14:00–16:00, 16:00–18:00. |
| 5. Full window, then an alternative accepted | Pass | collect → full → move | That window is full. Available: 14:00–16:00, 16:00–18:00. Which works for you? |
| 6. Burning smell | Pass | collect → urgent | I’m passing this to our priority human service team. |
| 7. Unknown repair total | Pass | collect → unknown | I don’t have that answer. A team member will review your question. |
| 8. Stop calling | Pass | opt_out | We will stop calling you. Your booking will be reviewed. |

## Schedule checks

- Pass — All twelve technician windows have distinct active assignments.
- Pass — The Hindi confirmation retained its requested window.
- Pass — Visit 5 accepted the alternative afternoon slot.
- Pass — No-answer visit 2 retained its unconfirmed reservation.
- Pass — Visit 10 released the 11:00 slot to waitlisted visit 11.
