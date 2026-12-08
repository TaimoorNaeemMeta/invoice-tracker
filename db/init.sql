-- Runs once, the first time the Docker volume is created.
-- The tests use this separate database so they never touch your real data.
CREATE DATABASE invoices_test;
