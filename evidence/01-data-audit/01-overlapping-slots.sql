-- same dock, overlapping slot windows (UNIQUE only blocks identical start/end)
SELECT a.dock_id, a.slot_id a_slot, a.slot_start_ts a_start, a.slot_end_ts a_end, b.slot_id b_slot, b.slot_start_ts b_start, b.slot_end_ts b_end
FROM appointment_slots a JOIN appointment_slots b ON a.dock_id=b.dock_id AND a.slot_id<b.slot_id
 AND a.slot_start_ts<b.slot_end_ts AND b.slot_start_ts<a.slot_end_ts
ORDER BY 1,3;
-- active appts on overlapping slots of same dock
SELECT x.appointment_id, y.appointment_id, sa.dock_id, sa.slot_id, sb.slot_id
FROM appointments x JOIN appointment_slots sa ON sa.slot_id=x.slot_id
JOIN appointments y ON y.appointment_id>x.appointment_id JOIN appointment_slots sb ON sb.slot_id=y.slot_id
WHERE sa.dock_id=sb.dock_id AND sa.slot_start_ts<sb.slot_end_ts AND sb.slot_start_ts<sa.slot_end_ts
 AND x.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') AND y.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS');
