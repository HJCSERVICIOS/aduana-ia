-- ============================================================
-- Secretaria VIP - 003: fichas de clientes, recados, citas y minutos
-- ============================================================
-- Solo el servidor (service_role) lee y escribe. RLS activo y sin políticas:
-- la anon key de la app NO ve nada (recados de abogados y médicos = datos sensibles).

create table if not exists public.secretaria_clientes (
  cliente_id        text primary key,           -- mismo id de usuario que Aduana
  negocio           text not null,
  profesional       text not null,
  rubro             text default '',
  movil             text default '',
  plan              text not null default 'vip_49',
  productos         text[] not null default array['secretaria'],
  horario           jsonb not null default '{}'::jsonb,
  minutos_por_cita  int not null default 30,
  direccion         text default '',
  datos_utiles      text default '',
  preguntas         jsonb not null default '[]'::jsonb,
  web               text default '',
  transferir        text not null default 'urgentes' check (transferir in ('nadie','contactos','urgentes')),
  aviso_del_dia     text default '',
  creado            timestamptz not null default now()
);

create table if not exists public.secretaria_recados (
  id           text primary key,
  cliente_id   text not null references public.secretaria_clientes(cliente_id) on delete cascade,
  para_nombre  text not null,
  para_numero  text default '',
  clave        text default '',
  texto        text not null check (length(texto) <= 500),
  vence        timestamptz,
  entregado    timestamptz,
  creado       timestamptz not null default now()
);
create index if not exists secretaria_recados_pend on public.secretaria_recados (cliente_id) where entregado is null;

create table if not exists public.secretaria_citas (
  id          bigint generated always as identity primary key,
  cliente_id  text not null references public.secretaria_clientes(cliente_id) on delete cascade,
  inicio      timestamptz not null,
  fin         timestamptz not null,
  nombre      text not null,
  telefono    text default '',
  motivo      text default '',
  creado      timestamptz not null default now()
);
create index if not exists secretaria_citas_rango on public.secretaria_citas (cliente_id, inicio);

create table if not exists public.secretaria_uso (
  cliente_id  text not null references public.secretaria_clientes(cliente_id) on delete cascade,
  mes         text not null,                  -- '2026-12'
  segundos    int not null default 0,
  primary key (cliente_id, mes)
);

-- Suma segundos de forma atómica (dos llamadas a la vez no se pisan).
create or replace function public.secretaria_sumar_segundos(p_cliente text, p_mes text, p_segundos int)
returns int language sql security invoker as $$
  insert into public.secretaria_uso (cliente_id, mes, segundos)
  values (p_cliente, p_mes, greatest(p_segundos, 0))
  on conflict (cliente_id, mes) do update set segundos = secretaria_uso.segundos + excluded.segundos
  returning segundos;
$$;

alter table public.secretaria_clientes enable row level security;
alter table public.secretaria_recados  enable row level security;
alter table public.secretaria_citas    enable row level security;
alter table public.secretaria_uso      enable row level security;

revoke all on public.secretaria_clientes, public.secretaria_recados,
              public.secretaria_citas, public.secretaria_uso from public, anon, authenticated;
revoke execute on function public.secretaria_sumar_segundos(text, text, int) from public, anon, authenticated;
grant execute on function public.secretaria_sumar_segundos(text, text, int) to service_role;
