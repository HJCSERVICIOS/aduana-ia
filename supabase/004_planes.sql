-- ============================================================
-- Aduana IA - 004: plan de cada cliente, troleadas usadas y pagos
-- ============================================================
-- Solo el servidor (service key) lee y escribe: RLS activo y sin políticas.

create table if not exists public.aduana_suscripciones (
  usuario_id        text primary key,
  plan              text check (plan in ('prueba', 'basico', 'plus', 'full')),
  vence             timestamptz,
  pendiente         text check (pendiente in ('basico', 'plus', 'full')),  -- elegido, falta el pago
  prueba_usada      boolean not null default false,
  reglas_version    text,          -- texto que aceptó antes de elegir
  reglas_aceptadas  timestamptz
);

-- periodo: '2026-12' en los planes pagados, 'prueba' en la prueba gratis
create table if not exists public.aduana_troleadas (
  usuario_id  text not null,
  periodo     text not null,
  usadas      int  not null default 0,
  primary key (usuario_id, periodo)
);

-- Una operación de pago enciende un solo plan de un solo cliente
create table if not exists public.aduana_pagos (
  operacion   text primary key,
  creado      timestamptz not null default now(),
  usuario_id  text not null,
  plan        text not null,
  vence       timestamptz not null
);

alter table public.aduana_suscripciones enable row level security;
alter table public.aduana_troleadas     enable row level security;
alter table public.aduana_pagos         enable row level security;
revoke all on public.aduana_suscripciones, public.aduana_troleadas, public.aduana_pagos from anon, authenticated;

-- Suma de a uno sin perder cuentas si dos llamadas terminan a la vez
create or replace function public.sumar_troleada(p_usuario text, p_periodo text)
returns void language sql security definer set search_path = public as $$
  insert into aduana_troleadas (usuario_id, periodo, usadas) values (p_usuario, p_periodo, 1)
  on conflict (usuario_id, periodo) do update set usadas = aduana_troleadas.usadas + 1;
$$;
revoke all on function public.sumar_troleada(text, text) from public, anon, authenticated;
grant execute on function public.sumar_troleada(text, text) to service_role;
