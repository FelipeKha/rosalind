-- One PostgreSQL database per mail profile. The databases are owned by the
-- role that Stalwart connects as, so Stalwart can create its own tables.
CREATE DATABASE stalwart_alice;
CREATE DATABASE stalwart_bob;
