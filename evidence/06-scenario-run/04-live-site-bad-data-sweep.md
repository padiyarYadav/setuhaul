# Bad-data sweep on the live site (before and after)

Live site, demo clock 10:24 (4 Aug 2026 snapshot). Warehouse and ops screens, taken in this order. The query-level proof of the three data problems is in `docs/problem-definition-and-audit.md`; the scripted before and after is in `evidence/edge-cases/01-edge-cases-before-after.md`.

**1. Before the sweep:** the warehouse queue has three requests waiting: SHP1013 (already lapsed), SHP1014 and SHP1017 (SHP1017 is an unrelated pending request made for the demo).

![Warehouse queue before the sweep](../screenshots/01-warehouse-queue-before-sweep.jpg)

**2. The sweep:** Ops clicks "Run bad-data sweep"; the screen reports 3 actions done.

![Bad-data sweep done: 3 actions](../screenshots/04-bad-data-sweep-done.jpg)

**3. After the sweep:** SHP1013 and SHP1014 are gone from the queue (released and rejected). A system proposal for SHP1005 on Dock D2, 11:00 to 12:00 is waiting for the warehouse; the confirmed booking is untouched until the warehouse approves.

![Warehouse queue after the sweep](../screenshots/05-warehouse-queue-after-sweep.jpg)
