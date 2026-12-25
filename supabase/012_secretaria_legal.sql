-- ============================================================
-- Secretaria VIP - 012: aceptación de los Términos, la Política de Privacidad y el Contrato de Encargo
-- ============================================================
-- Correr ANTES de desplegar esta versión: el servidor guarda la ficha completa y, sin esta columna,
-- Supabase rechaza el guardado. Se puede correr más de una vez. La tabla ya está cerrada (003 y 007).

alter table public.secretaria_clientes
  add column if not exists aceptaciones jsonb not null default '[]'::jsonb;  -- [{"version","fecha","medio"}]
