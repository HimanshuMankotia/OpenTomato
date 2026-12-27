CREATE TABLE kitchens (
    id uuid PRIMARY KEY REFERENCES actors,
    name text NOT NULL,
    city text NOT NULL,
    area text NOT NULL,
    photo smallint NOT NULL CHECK (photo BETWEEN 0 AND 15),
    menu jsonb NOT NULL,
    is_open boolean NOT NULL DEFAULT true,
    revision integer NOT NULL DEFAULT 1
);
CREATE INDEX orders_recent ON orders(created_at DESC, id DESC);
