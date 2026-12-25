-- ============================================================
-- Aduana IA - 005: aceptación de responsabilidad para bromas a contactos
-- ============================================================
-- Una fila por aceptación. No se borran: al quitar la broma se llena "retirado",
-- así queda la prueba de qué aceptó el suscriptor, cuándo y con qué texto.

create table if not exists public.bromas_contactos (
  id          bigint generated always as identity primary key,
  aceptado    timestamptz not null default now(),
  retirado    timestamptz,
  usuario_id  text not null,
  numero      text not null,
  version     text not null,   -- versión del texto aceptado
  texto       text not null    -- texto exacto que aceptó
);
create index if not exists bromas_contactos_vigentes
  on public.bromas_contactos (usuario_id, numero) where retirado is null;

-- Solo el servidor (service key) lee y escribe. Sin políticas públicas.
alter table public.bromas_contactos enable row level security;
revoke all on public.bromas_contactos from anon, authenticated;
