-- ============================================================
-- Aduana IA - esquema en Supabase
-- Ejecutar en: Supabase > SQL Editor
-- ============================================================

-- Registro de cada llamada (también una fila "entrante" al llegar, para medir velocidad)
create table if not exists public.llamadas (
  id                  bigint generated always as identity primary key,
  creado              timestamptz not null default now(),
  usuario_id          text not null,
  numero              text not null,
  categoria           text,
  puntaje             int,
  accion              text not null,          -- entrante | transferida | sala_espera | buzon | escudo | pirata | broma | colgar | sin_evaluar
  motivos             text[],
  nombre_declarado    text,
  empresa             text,
  motivo_declarado    text,
  silencio_inicial_ms int,
  duracion_s          numeric,
  colgo_rapido        boolean default false,
  infraccion_horario  boolean default false,  -- evidencia art. 62 Código del Consumidor
  transcripcion       text,
  grabacion           text,
  mensaje             text
);
create index if not exists llamadas_numero_creado on public.llamadas (numero, creado desc);
create index if not exists llamadas_usuario_creado on public.llamadas (usuario_id, creado desc);

-- Reportes de spam de los usuarios (botón ❌ en WhatsApp o en la app)
create table if not exists public.reportes (
  id          bigint generated always as identity primary key,
  creado      timestamptz not null default now(),
  usuario_id  text not null,
  numero      text not null,
  tipo        text not null default 'spam',   -- spam | cobranza | estafa | no_spam
  unique (usuario_id, numero, tipo)
);
create index if not exists reportes_numero on public.reportes (numero);

-- Solo el servidor (service key) lee y escribe. Sin políticas públicas.
alter table public.llamadas enable row level security;
alter table public.reportes enable row level security;

-- Reputación de un número para el motor de puntaje
create or replace function public.reputacion_numero(p_numero text, p_usuario text)
returns table (
  reportes_spam int,
  usuarios_distintos_ultima_hora int,
  vecinos_spam int,
  llamadas_hoy_al_usuario int,
  visto_antes boolean
)
language sql stable security definer set search_path = public as $$
  with
  rep as (
    -- reportes de usuarios + llamadas que terminaron en troleo/escudo/corte o colgaron rápido
    select (select count(distinct usuario_id) from reportes r where r.numero = p_numero and r.tipo <> 'no_spam')
         + (select count(*) from llamadas l where l.numero = p_numero
              and (l.accion in ('pirata','escudo','colgar') or l.colgo_rapido)) as n
  ),
  spam_numeros as (
    select distinct numero from reportes where tipo <> 'no_spam'
    union
    select distinct numero from llamadas where accion in ('pirata','escudo','colgar') or colgo_rapido
  )
  select
    (select n from rep)::int,
    (select count(distinct usuario_id) from llamadas
      where numero = p_numero and creado > now() - interval '1 hour')::int,
    (select count(*) from spam_numeros s
      where s.numero <> p_numero and length(p_numero) >= 7
        and left(s.numero, length(p_numero) - 2) = left(p_numero, length(p_numero) - 2))::int,
    (select count(*) from llamadas
      where numero = p_numero and usuario_id = p_usuario and accion = 'entrante'
        and creado > date_trunc('day', now() at time zone 'America/Lima') at time zone 'America/Lima')::int,
    exists (select 1 from llamadas where numero = p_numero and accion <> 'entrante');
$$;

revoke all on function public.reputacion_numero(text, text) from public, anon, authenticated;

-- Vista para el reclamo ante INDECOPI: llamadas de cobranza en horario prohibido
create or replace view public.evidencia_cobranza
with (security_invoker = true) as
select usuario_id, numero, empresa, nombre_declarado, creado at time zone 'America/Lima' as fecha_hora_lima,
       duracion_s, motivo_declarado, grabacion, transcripcion
from public.llamadas
where categoria = 'cobranza' and infraccion_horario
order by creado desc;
revoke all on public.evidencia_cobranza from public, anon, authenticated;
grant select on public.evidencia_cobranza to service_role;

-- Bucket privado para las grabaciones
insert into storage.buckets (id, name, public)
values ('grabaciones', 'grabaciones', false)
on conflict (id) do nothing;
