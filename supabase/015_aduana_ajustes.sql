-- ============================================================
-- Aduana IA - 015: personaje, listas y palabras de CADA cliente
-- ============================================================
-- Solo el servidor (service key) lee y escribe: RLS activo y sin políticas.

create table if not exists public.aduana_ajustes (
  usuario_id  text primary key,
  ajustes     jsonb not null default '{}'::jsonb   -- lo que el cliente cambió en su app (app/clientes.py)
);

alter table public.aduana_ajustes enable row level security;
revoke all on public.aduana_ajustes from public, anon, authenticated;
grant select, insert, update, delete on public.aduana_ajustes to service_role;
