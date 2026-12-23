-- GPS repair probes are scoped to one fleet. The global due index still serves local workers.
SET LOCAL lock_timeout = '3s';
CREATE INDEX IF NOT EXISTS dispatch_fleet_due ON dispatch_jobs(fleet, due, created_at);
