-- (a) required_dock_type / refrigeration / weight vs dock of the current active appointment
SELECT ap.appointment_id, ap.shipment_id, ap.appointment_status, sh.required_dock_type, sh.temperature_control_required tc, sh.load_weight_kg,
 d.dock_id, d.dock_type, d.supports_refrigerated, d.max_vehicle_weight_kg,
 CASE WHEN sh.required_dock_type NOT IN ('ANY',d.dock_type) THEN 'TYPE ' ELSE '' END ||
 CASE WHEN sh.temperature_control_required=1 AND d.supports_refrigerated=0 THEN 'REEFER ' ELSE '' END ||
 CASE WHEN sh.load_weight_kg>d.max_vehicle_weight_kg THEN 'WEIGHT ' ELSE '' END ||
 CASE WHEN sh.load_weight_kg>25000 AND d.dock_type<>'HEAVY' THEN 'RULE004' ELSE '' END AS violation
FROM appointments ap JOIN shipments sh USING(shipment_id) JOIN appointment_slots s USING(slot_id) JOIN docks d USING(dock_id)
WHERE ap.is_current=1 AND ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') AND violation<>'';
-- (b) actual dock used at check-in vs requirement
SELECT c.checkin_id, c.shipment_id, c.actual_dock_id, d.dock_type, sh.required_dock_type, sh.load_weight_kg, d.max_vehicle_weight_kg
FROM facility_checkins c JOIN shipments sh USING(shipment_id) JOIN docks d ON d.dock_id=c.actual_dock_id
WHERE sh.required_dock_type NOT IN ('ANY',d.dock_type) OR sh.load_weight_kg>d.max_vehicle_weight_kg;
-- (c) required_dock_type implicit info: temperature_control=1 but required_dock_type<>REEFER, weight>25000 but type<>HEAVY
SELECT shipment_id, required_dock_type, temperature_control_required, load_weight_kg FROM shipments
WHERE (temperature_control_required=1 AND required_dock_type<>'REEFER') OR (load_weight_kg>25000 AND required_dock_type<>'HEAVY');
