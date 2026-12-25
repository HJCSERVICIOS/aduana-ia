-- ============================================================
-- Aduana IA - 011: vendedores, ventas, cuentas de clientes y avisos de Yape
-- ============================================================
-- Solo el servidor (service key) lee y escribe: RLS activo y sin políticas.
-- Claves, códigos y tokens van siempre como huella, nunca en claro.

create table if not exists public.aduana_vendedores (
  codigo   text primary key,
  nombre   text not null,
  celular  text not null default '',
  clave    text not null,                 -- sal$huella (scrypt)
  activo   boolean not null default true
);

create table if not exists public.aduana_ventas (
  id                    text primary key,
  vendedor              text not null references public.aduana_vendedores (codigo),
  nombre                text not null,
  celular               text not null,
  plan                  text not null check (plan in ('basico', 'plus', 'full')),
  monto                 double precision not null check (monto > 0),
  estado                text not null check (estado in
                          ('por_pagar', 'pagada', 'activa', 'devolucion', 'devuelta', 'anulada')),
  creada                timestamptz not null,
  acepta_version        text not null,    -- versión de los términos que aceptó el cliente
  operacion             text unique,      -- un pago sirve para una sola venta
  pagada_en             timestamptz,
  activada_en           timestamptz,
  cerrada_en            timestamptz,
  codigo_yape           text not null default '',
  intentos_yape         int  not null default 0,
  devolucion_operacion  text
);
create index if not exists aduana_ventas_celular  on public.aduana_ventas (celular);
create index if not exists aduana_ventas_vendedor on public.aduana_ventas (vendedor);

create table if not exists public.aduana_cuentas (
  celular         text primary key,
  usuario_id      text not null unique,
  venta           text not null,
  codigo_huella   text not null default '',
  token_huella    text not null default '',
  garantia_hasta  timestamptz,
  garantia_usada  boolean not null default false,   -- los 7 días se dan una sola vez por persona
  renueva         boolean not null default true
);
create index if not exists aduana_cuentas_token on public.aduana_cuentas (token_huella);

create table if not exists public.aduana_yapes (
  id      text primary key,               -- el mismo aviso reenviado da el mismo id
  monto   double precision not null,
  codigo  text not null default '',
  nombre  text not null default '',
  fecha   timestamptz not null,
  usado   boolean not null default false
);

alter table public.aduana_vendedores enable row level security;
alter table public.aduana_ventas     enable row level security;
alter table public.aduana_cuentas    enable row level security;
alter table public.aduana_yapes      enable row level security;
revoke all on public.aduana_vendedores, public.aduana_ventas, public.aduana_cuentas, public.aduana_yapes
  from anon, authenticated;
