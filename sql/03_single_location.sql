-- Deja una sola ubicación física: Laboratorio de Manufactura PCB, Edificio C (location_id = 1).
-- Ejecútalo una vez en pgAdmin si tu base se cargó con las 3 ubicaciones originales.
-- Es seguro repetirlo: si ya se aplicó, no cambia nada.

BEGIN;

-- 1) Todos los equipos pasan al Laboratorio de Manufactura PCB (Edificio C).
UPDATE catalog_items SET location_id = 1 WHERE location_id <> 1;

-- 2) Se borran las demás ubicaciones (ya no tienen equipos).
DELETE FROM physical_locations WHERE location_id <> 1;

-- 3) El anaquel ya no se usa: la columna se conserva porque el esquema la exige (NOT NULL),
--    pero la API ya no la muestra.
UPDATE physical_locations
SET building = 'Edificio C', lab = 'Laboratorio de Manufactura PCB', shelf_cabinet = 'General'
WHERE location_id = 1;

COMMIT;
