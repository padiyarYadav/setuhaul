-- (a) dock status for D3/D5 and the events
SELECT dock_id, dock_code, dock_type, dock_status FROM docks WHERE dock_code IN ('D3','D5') AND facility_id='FAC-JAI-01';
SELECT * FROM dock_status_events;
-- (b) slots 030-033 (D3) and 066-070 (D5)
SELECT slot_id, dock_id, slot_start_ts, slot_end_ts, slot_status, block_reason FROM appointment_slots WHERE slot_id IN ('SLOT-JAI-030','SLOT-JAI-031','SLOT-JAI-032','SLOT-JAI-033','SLOT-JAI-066','SLOT-JAI-067','SLOT-JAI-068','SLOT-JAI-069','SLOT-JAI-070') ORDER BY slot_id;
-- (c) drivers with 2+ active shipments, with vehicle and facility
SELECT s.driver_id, s.shipment_id, s.vehicle_id, s.destination_facility_id, s.current_status FROM shipments s WHERE s.current_status NOT IN ('CANCELLED','DELIVERED','COMPLETED') AND s.driver_id IN (SELECT driver_id FROM shipments WHERE current_status NOT IN ('CANCELLED','DELIVERED','COMPLETED') GROUP BY driver_id HAVING count(*)>1) ORDER BY s.driver_id, s.shipment_id;
-- (d) indexes on shipments (driver/vehicle uniqueness)
SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='shipments';
