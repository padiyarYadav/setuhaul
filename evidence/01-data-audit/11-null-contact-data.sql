SELECT 'facility_contacts' t, contact_id id, contact_role, contact_name, email, phone, active_flag FROM facility_contacts WHERE email IS NULL OR email='' OR phone IS NULL OR phone='' OR contact_name LIKE '%Vacant%';
SELECT 'carriers', carrier_id, carrier_name, contact_email, contact_phone FROM carriers WHERE contact_email IS NULL OR contact_phone IS NULL;
SELECT 'drivers' t, driver_id, driver_name, phone, home_base_city FROM drivers WHERE phone IS NULL OR phone='' OR home_base_city IS NULL;
SELECT 'checkins nulls', COUNT(*) FROM facility_checkins WHERE queue_position IS NULL;
-- active contact in GGN for night shift
SELECT facility_id, contact_role, active_flag, contact_name, email IS NULL no_email FROM facility_contacts WHERE facility_id='FAC-GGN-01';
-- operational_messages recipients that are empty
SELECT operational_message_id, recipient_address, delivery_status FROM operational_messages WHERE recipient_address IS NULL OR recipient_address='' OR delivery_status='FAILED';
