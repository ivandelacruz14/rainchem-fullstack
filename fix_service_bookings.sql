-- Manual fix (optional). Run in Aiven's query console if you do not want to wait for the redeploy.
-- Makes the leftover contact_name column optional so bookings can be saved. No data is deleted.
ALTER TABLE service_bookings MODIFY contact_name VARCHAR(150) NULL;
-- Check for other leftover required columns:
-- SHOW COLUMNS FROM service_bookings;
