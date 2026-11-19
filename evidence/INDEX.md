# Evidence index

Status: written / screenshot done / on slide.

| Area | # | Case | Status | Files |
|---|---|---|---|---|
| 01-data-audit | 01 | Overlapping slots on one dock (clean, 0 rows) | written | 01-overlapping-slots.* |
| 01-data-audit | 02 | Bookings on a down dock (APT1005/DEVT001, DEVT003) | written | 02-booking-on-blocked-or-down-dock.* |
| 01-data-audit | 03 | Dock type and weight (dock type clean, 2 weight rows) | written | 03-dock-type-mismatch.* |
| 01-data-audit | 04 | ETA after slot end (APT1006, APT1015A) | written | 04-eta-after-slot-end.* |
| 01-data-audit | 05 | Driver with two active shipments (DRV004) | written | 05-driver-two-active-shipments.* |
| 01-data-audit | 06 | Duplicate chat and exceptions (dedupe_key) | written | 06-duplicate-chat-and-exceptions.* |
| 01-data-audit | 07 | ETA provenance vs chat | written | 07-stale-eta-vs-chat.* |
| 01-data-audit | 08 | Pending confirmations with no expiry | written | 08-pending-confirmation-no-expiry.* |
| 01-data-audit | 09 | NO_SHOW/CANCELLED still current (clean, 0 rows) | written | 09-terminal-rows-still-current.* |
| 01-data-audit | 10 | RULE005 21:00 boundary | written | 10-slots-outside-hours-rule005.* |
| 01-data-audit | 11 | Missing contact, failed email (CON005, OM004) | written | 11-null-contact-data.* |
| 01-data-audit | 12 | Dock overrun and gate-to-dock (APT1002/APT1004) | written | 12-dock-overrun-and-gate-to-dock.* |
| 01-data-audit | 13 | Supporting queries (dock status, blocked slots, driver/vehicle/facility, indexes) | written | 13-supporting-claims.* |
| 02-integrity | 01 | 10 drivers race one slot; same race with protections removed double-books 15/15 | written | 01-mutation-check.md/.txt, 02-integrity-and-capacity-tests.txt |

Narrative and severity ranking: `audit/findings.md`. Screenshots pending: see the end of that file.
