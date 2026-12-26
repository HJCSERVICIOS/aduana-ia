-- ============================================================
-- Aduana IA - 016: activación asistida (S/ 20 con el primer mes) , troleada gratis por día y comisión del vendedor
-- ============================================================
-- Va después de 011_aduana_ventas. Correr ANTES de desplegar esta versión. Se puede correr más de una vez.

alter table public.aduana_ventas
  add column if not exists asistida double precision not null default 0;   -- qué parte de «monto» no se devuelve

alter table public.aduana_cuentas
  add column if not exists asistida boolean not null default false;        -- ya la pagó: no se cobra dos veces

-- Hasta cuándo tiene una troleada gratis al día. Cada una se anota en aduana_troleadas con periodo 'regalo-AAAA-MM-DD'.
alter table public.aduana_suscripciones
  add column if not exists regalo_hasta timestamptz;

-- Lo que gana el vendedor por cada pago: S/ 15 si es cliente nuevo, S/ 1 si renueva.
alter table public.aduana_ventas
  add column if not exists comision        double precision not null default 0,
  add column if not exists comision_de     text not null default '',     -- quién la gana: el que trajo al cliente
  add column if not exists comision_desde  timestamptz,                  -- cuando ese pago ya no se puede devolver
  add column if not exists comision_pago   text not null default '';     -- operación con la que se le pagó
create index if not exists aduana_ventas_comision on public.aduana_ventas (comision_de);
