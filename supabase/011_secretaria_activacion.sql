-- ============================================================
-- Secretaria VIP - 011: código de activación, 7 días de prueba con devolución, desafiliarse
-- y clave del vendedor (servidor/secretaria/activacion.py y vendedor_app.py)
-- ============================================================
-- Correr ANTES de desplegar esta versión: el servidor guarda la ficha completa y, sin estas
-- columnas, Supabase rechaza el guardado. Se puede correr más de una vez.
-- Las dos tablas ya están cerradas a anon y authenticated (003_secretaria.sql).

alter table public.secretaria_clientes
  add column if not exists por_activar     jsonb not null default '{}'::jsonb,  -- pagó y falta activar (huella del código)
  add column if not exists activada        text  not null default '',           -- ISO: cuándo escribió su código
  add column if not exists garantia_hasta  text  not null default '',           -- ISO: fin de los 7 días con devolución
  add column if not exists garantia_monto  numeric(10,2) not null default 0,    -- lo que se le devolvería
  add column if not exists primer_periodo  text  not null default '',           -- inicio del tramo 7 + 30 días
  add column if not exists desafiliacion   jsonb not null default '{}'::jsonb;  -- fecha, motivo y devolución

alter table public.secretaria_vendedores
  add column if not exists clave_huella text not null default '';               -- scrypt; la clave no se guarda
