CREATE EXTENSION IF NOT EXISTS cube;
CREATE EXTENSION IF NOT EXISTS earthdistance;

CREATE TABLE actors (
 id uuid PRIMARY KEY, fleet uuid NOT NULL, role text NOT NULL
    CHECK (role IN ('rider','customer','restaurant','admin')),
 lat float8, lng float8, capacity smallint CHECK(capacity BETWEEN 1 AND 10),
 CHECK ((role='rider') = (capacity IS NOT NULL))
);
CREATE INDEX actors_fleet ON actors(fleet,role);

CREATE TABLE slots (
 rider_id uuid REFERENCES actors, slot smallint NOT NULL, PRIMARY KEY(rider_id,slot)
);
CREATE TABLE locations (
 rider_id uuid PRIMARY KEY REFERENCES actors, lat float8 NOT NULL, lng float8 NOT NULL,
 seen timestamptz NOT NULL DEFAULT clock_timestamp(), captured timestamptz NOT NULL,
 speed float8, CHECK(lat BETWEEN -90 AND 90 AND lng BETWEEN -180 AND 180)
) WITH (fillfactor=80);
CREATE INDEX nearby ON locations USING gist(ll_to_earth(lat,lng));

CREATE TABLE orders (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), fleet uuid NOT NULL,
 customer_id uuid NOT NULL REFERENCES actors, restaurant_id uuid NOT NULL REFERENCES actors,
 rider_id uuid REFERENCES actors, idempotency_key text NOT NULL, fingerprint text NOT NULL,
 UNIQUE(customer_id,idempotency_key),
 total numeric(12,2) NOT NULL CHECK(total>0), items jsonb NOT NULL,
 pickup_lat float8 NOT NULL, pickup_lng float8 NOT NULL, lat float8 NOT NULL, lng float8 NOT NULL,
 status text NOT NULL DEFAULT 'PLACED' CHECK(status IN
    ('PLACED','ACCEPTED','READY','PICKED_UP','DELIVERED','CANCELLED')),
 paid boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 assigned_at timestamptz, prep_minutes integer NOT NULL,
 CHECK(status IN ('PLACED','CANCELLED') OR paid),
 CHECK(status NOT IN ('PICKED_UP','DELIVERED') OR rider_id IS NOT NULL)
);
CREATE INDEX order_customer ON orders(customer_id,created_at DESC);
CREATE INDEX order_restaurant ON orders(restaurant_id,created_at DESC);
CREATE INDEX order_rider ON orders(rider_id,created_at DESC);
CREATE INDEX ready_geo ON orders USING gist(ll_to_earth(pickup_lat,pickup_lng))
 WHERE status='READY' AND rider_id IS NULL;

CREATE TABLE offers (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), order_id uuid NOT NULL REFERENCES orders,
 rider_id uuid NOT NULL, slot smallint NOT NULL, FOREIGN KEY(rider_id,slot) REFERENCES slots,
 state text NOT NULL DEFAULT 'PENDING' CHECK(state IN ('PENDING','ACCEPTED','EXPIRED','CLOSED','REVOKED')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz NOT NULL DEFAULT clock_timestamp()+interval '30 seconds',
 distance_m integer NOT NULL, surge boolean NOT NULL, batch_with uuid REFERENCES orders
);
CREATE UNIQUE INDEX one_active_order ON offers(order_id) WHERE state IN ('PENDING','ACCEPTED');
CREATE UNIQUE INDEX one_active_slot ON offers(rider_id,slot) WHERE state IN ('PENDING','ACCEPTED');
CREATE INDEX attempts ON offers(order_id,rider_id,expires_at);
CREATE TABLE assignments (
 order_id uuid PRIMARY KEY REFERENCES orders, offer_id uuid UNIQUE NOT NULL REFERENCES offers,
 rider_id uuid NOT NULL REFERENCES actors, accepted_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE dispatch_jobs (
 order_id uuid PRIMARY KEY REFERENCES orders, fleet uuid NOT NULL,
 due timestamptz NOT NULL DEFAULT clock_timestamp(), misses int NOT NULL DEFAULT 0,
 waiting boolean NOT NULL DEFAULT false, surge boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX job_schedule ON dispatch_jobs(due,created_at);
CREATE INDEX waiting_jobs ON dispatch_jobs(fleet,created_at) WHERE waiting;
CREATE TABLE events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, order_id uuid REFERENCES orders,
 event text NOT NULL, at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX timeline ON events(order_id,id);

CREATE TABLE payments (
 id text PRIMARY KEY, order_id uuid NOT NULL REFERENCES orders, amount numeric(12,2) NOT NULL,
 outcome text NOT NULL, at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE UNIQUE INDEX one_success ON payments(order_id) WHERE outcome='SUCCEEDED';

CREATE TABLE rate_windows (
 bucket text PRIMARY KEY, start_at timestamptz NOT NULL, hits integer NOT NULL
);
