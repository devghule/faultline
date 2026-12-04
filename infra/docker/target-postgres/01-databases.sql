-- One database per service (ADR 0006). Runs once, on first start of an empty volume.
CREATE DATABASE inventory;
CREATE DATABASE payments;
CREATE DATABASE orders;
