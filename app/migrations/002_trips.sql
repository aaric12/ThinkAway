CREATE TABLE ta_trips (
    thread_id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES ta_users(id),
    status text NOT NULL CHECK(status IN ('starting','clarify','blocked','awaiting_approval','completed')),
    destination text,
    start_date date,
    end_date date,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ta_trips_owner ON ta_trips(user_id,created_at DESC);
