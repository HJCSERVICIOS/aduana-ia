-- ============================================================
-- Secretaria VIP - 003: fichas de clientes, recados, citas y minutos
-- ============================================================
-- Solo el servidor (service_role) lee y escribe. RLS activo y sin políticas:
-- la anon key de la app NO ve nada (recados de abogados y médicos = datos sensibles).

create table if not exists public.secretaria_clientes (
  cliente_id        text primary key,           -- mismo id de usuario que Aduana
  negocio           text not null,
  profesional       text not null,                        -- como lo nombra: "la señorita María Suárez"
  nombre            text default '',
  tratamiento       text default '',                      -- señor|señora|señorita|título|nombre
  saludo            text default '',
  rubro             text default 'otro',                  -- profesión (secretaria/profesiones.py)
  profesion         text default '',                      -- como la dijo el cliente (enfermera, nutricionista...)
  ultimo_mensaje    text default '',                      -- última vez que escribió (ventana de 24 h de WhatsApp)
  timbrazo          text default '',                      -- día del timbrazo de la mañana
  ordenes_no        text default '',                      -- día en que dijo «no» a «¿necesita dar órdenes?»
  genero            text not null default 'm' check (genero in ('m','f')),
  modo_aviso        text not null default 'resumen' check (modo_aviso in ('resumen','inmediato')),
  aviso_voz         boolean not null default false,
  movil             text default '',
  plan              text not null default 'prueba',
  prueba_desde      text default '',                       -- alta de la prueba gratis (7 días, 15 min)
  productos         text[] not null default array['secretaria'],
  horario           jsonb not null default '{}'::jsonb,
  minutos_por_cita  int not null default 30,
  direccion         text default '',
  datos_utiles      text default '',
  preguntas         jsonb not null default '[]'::jsonb,
  web               text default '',
  transferir        text not null default 'urgentes' check (transferir in ('nadie','contactos','urgentes')),
  aviso_del_dia     text default '',
  aviso_desde       text default '',
  aviso_hasta       text default '',
  pase_directo      jsonb not null default '[]'::jsonb,   -- [{"nombre":"Luisa (esposa)","numero":"9..."}]
  por_responder     jsonb not null default '[]'::jsonb,   -- preguntas de quien llamó que esperan la respuesta del jefe
  agendar           text not null default 'consultar' check (agendar in ('sola','consultar')),
  por_confirmar     jsonb not null default '[]'::jsonb,   -- citas/reuniones que esperan el OK del jefe
  ultimo_insistir   text default '',                      -- última vez que le preguntó por sus pendientes
  pagos_mes         jsonb not null default '[]'::jsonb,   -- [{"dia":11,"texto":"pagar la pensión de sus hijos"}]
  respuestas_empresa jsonb not null default '{}'::jsonb,  -- {"BBVA":"córtales"} o lo que se les dice
  ofrecer_pago      jsonb not null default '{}'::jsonb,   -- recordatorio mensual ofrecido, esperando su «sí»
  pagos_sin_fecha   jsonb not null default '[]'::jsonb,   -- pagos que aceptó pero no recordaba la fecha
  cumpleanos        jsonb not null default '[]'::jsonb,   -- [{"nombre":"su mamá","dia":3,"mes":5}]
  pidio_cumple      text default '',
  referido_por      text default '',                      -- cliente_id de quien lo recomendó (sin vendedor)
  regalo_pendiente  jsonb not null default '{}'::jsonb,   -- beso/rosa virtual por recomendar (se manda al día siguiente)
  asistente         text not null default 'f' check (asistente in ('f','m')),  -- su asistente: mujer u hombre
  especialidad      text default '',
  recados_whatsapp  boolean not null default false,
  robots            text not null default 'colgar' check (robots in ('colgar','buzon')),
  aviso_minutos     jsonb not null default '{}'::jsonb,
  perfil            jsonb not null default '{}'::jsonb,   -- triaje: vehiculo, hijos, independiente
  modo_recordatorios text default '',
  bloques_pendientes jsonb not null default '[]'::jsonb,
  bloque_preguntado jsonb not null default '{}'::jsonb,
  recordatorios_no_aplica jsonb not null default '[]'::jsonb,
  horario_atencion text not null default '08:00-18:00',   -- fuera de horario o de vacaciones → buzón
  vacaciones_hasta text not null default '',               -- '' | 'si' | AAAA-MM-DD
  cambio_pendiente text not null default '',
  contactos         jsonb not null default '{}'::jsonb,   -- {"Carmen Suárez":"9..."}
  clave_jefe        text default '',
  habilidades       jsonb not null default '{}'::jsonb,  -- {"citas": false}: lo que el cliente apagó por voz
  configurada       boolean not null default false,       -- false = la próxima llamada del jefe es para configurar
  hora_agenda       text not null default '09:00',
  hora_resumen      text not null default '20:00',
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
  segundos    int not null default 0,          -- usados (llamadas + recordatorios)
  extra       int not null default 0,          -- recargas compradas este mes
  primary key (cliente_id, mes)
);

-- Lo que el PROFESIONAL debe hacer ("llamar a Carmen Suárez el viernes").
create table if not exists public.secretaria_tareas (
  id          bigint generated always as identity primary key,
  cliente_id  text not null references public.secretaria_clientes(cliente_id) on delete cascade,
  texto       text not null,
  fecha       date not null,
  contacto    text default '',
  numero      text default '',
  hecha       boolean not null default false,  -- hecha o vencida (pasada la hora sale de la cola)
  hora        text default '',                 -- '15:00'; vacío = en algún momento del día
  tipo        text not null default 'llamar' check (tipo in ('llamar', 'ir', 'hacer')),
  lugar       text default '',
  avisado     boolean not null default false,  -- ya se mandó el recordatorio
  creado      timestamptz not null default now()
);
create index if not exists secretaria_tareas_pend on public.secretaria_tareas (cliente_id, fecha) where not hecha;

-- Registro para el resumen diario (quién llamó, a qué hora, qué pasó).
create table if not exists public.secretaria_llamadas (
  id          bigint generated always as identity primary key,
  cliente_id  text not null references public.secretaria_clientes(cliente_id) on delete cascade,
  hora        timestamptz not null default now(),
  numero      text default '',
  accion      text not null,
  nombre      text default '',
  detalle     text default '',
  urgente     boolean not null default false,
  segundos    int not null default 0          -- descontados del plan (0 = sin costo)
);
create index if not exists secretaria_llamadas_dia on public.secretaria_llamadas (cliente_id, hora);

-- Suma segundos de forma atómica (dos llamadas a la vez no se pisan).
create or replace function public.secretaria_sumar_segundos(p_cliente text, p_mes text, p_segundos int)
returns int language sql security invoker as $$
  insert into public.secretaria_uso (cliente_id, mes, segundos)
  values (p_cliente, p_mes, greatest(p_segundos, 0))
  on conflict (cliente_id, mes) do update set segundos = secretaria_uso.segundos + excluded.segundos
  returning segundos;
$$;

-- Vendedores (visitadores médicos, etc.) y sus comisiones (servidor/secretaria/comisiones.py).
create table if not exists public.secretaria_vendedores (
  codigo      text primary key,              -- lo que el doctor escribe al registrarse
  nombre      text not null,
  celular     text default '',
  activo      boolean not null default true,
  creado      timestamptz not null default now()
);
alter table public.secretaria_clientes add column if not exists
  vendedor text references public.secretaria_vendedores(codigo);
alter table public.secretaria_clientes add column if not exists dni text default '';
alter table public.secretaria_clientes add column if not exists pagado_hasta text default '';  -- AAAA-MM-DD
alter table public.secretaria_clientes add column if not exists ultimo_cobro text default '';
alter table public.secretaria_clientes add column if not exists ultimo_pago jsonb not null default '{}'::jsonb;
-- Nombre de su secretaria («Laura»): la app la despierta con «Secretaria Laura» (19-dic)
alter table public.secretaria_clientes add column if not exists nombre_asistente text default '';
-- Aprender de la web del negocio (web_negocio.py) y Google Calendar (google_calendar.py), 19-dic.
-- google_token va CIFRADO por el servidor (Fernet, SECRETARIA_CLAVE_GOOGLE); la tabla ya está cerrada a anon.
alter table public.secretaria_clientes add column if not exists aprendido_web jsonb not null default '{}'::jsonb;
alter table public.secretaria_clientes add column if not exists web_pendiente jsonb not null default '{}'::jsonb;
alter table public.secretaria_clientes add column if not exists google_token text default '';
alter table public.secretaria_clientes add column if not exists google_calendario text default 'primary';
alter table public.secretaria_clientes add column if not exists google_desde text default '';
-- Una sola prueba gratis por doctor (nombre + DNI).
create unique index if not exists secretaria_clientes_dni on public.secretaria_clientes (dni) where dni <> '';

create table if not exists public.secretaria_pagos (
  id          bigint generated always as identity primary key,
  cliente_id  text not null references public.secretaria_clientes(cliente_id) on delete cascade,
  plan        text not null,
  monto       numeric(10,2) not null,        -- con IGV, pagado por Yape
  fecha       timestamptz not null default now(),
  operacion   text unique                    -- n.º de operación de Yape: el mismo pago no entra dos veces
);

create table if not exists public.secretaria_comisiones (
  id          bigint generated always as identity primary key,
  codigo      text not null references public.secretaria_vendedores(codigo),
  cliente_id  text not null,
  tipo        text not null check (tipo in ('bono', 'residual')),
  monto       numeric(10,2) not null,
  fecha       timestamptz not null default now(),
  plan        text default '',
  pago_neto   numeric(10,2) default 0,
  negocio     text default '',
  pagar_desde date not null,                 -- bono: +7 días; residual: +15 días después del pago
  pagada      boolean not null default false  -- ya se le pagó al vendedor
);
create index if not exists secretaria_comisiones_vend on public.secretaria_comisiones (codigo, fecha);

alter table public.secretaria_vendedores add column if not exists trato text default '';

-- Cobro por Yape: lo pedido a cada doctor (código interno + monto) y los Yapeos vistos
-- (captura del doctor y aviso que le llega a la empresa). servidor/secretaria/cobro.py y yape.py.
create table if not exists public.secretaria_cobros (
  id          text primary key,
  cliente_id  text not null references public.secretaria_clientes(cliente_id) on delete cascade,
  celular     text default '',
  monto       numeric(10,2) not null,
  plan        text not null,
  creado      timestamptz not null default now(),
  pagado      boolean not null default false
);
create table if not exists public.secretaria_yapeos (
  id          text primary key,
  origen      text not null check (origen in ('aviso', 'captura')),
  monto       numeric(10,2) not null,
  nombre      text default '',
  celular     text default '',
  operacion   text default '',
  codigo      text default '',   -- código de seguridad de 3 dígitos de Yape
  fecha       timestamptz,
  usado       boolean not null default false
);
alter table public.secretaria_cobros enable row level security;
alter table public.secretaria_yapeos enable row level security;
revoke all on public.secretaria_cobros, public.secretaria_yapeos from public, anon, authenticated;

alter table public.secretaria_vendedores enable row level security;
alter table public.secretaria_pagos      enable row level security;
alter table public.secretaria_comisiones enable row level security;
revoke all on public.secretaria_vendedores, public.secretaria_pagos, public.secretaria_comisiones
  from public, anon, authenticated;

-- Suma una recarga pagada al mes actual.
create or replace function public.secretaria_sumar_recarga(p_cliente text, p_mes text, p_segundos int)
returns int language sql security invoker as $$
  insert into public.secretaria_uso (cliente_id, mes, extra)
  values (p_cliente, p_mes, greatest(p_segundos, 0))
  on conflict (cliente_id, mes) do update set extra = secretaria_uso.extra + excluded.extra
  returning extra;
$$;

alter table public.secretaria_clientes enable row level security;
alter table public.secretaria_recados  enable row level security;
alter table public.secretaria_citas    enable row level security;
alter table public.secretaria_uso      enable row level security;
alter table public.secretaria_tareas   enable row level security;
alter table public.secretaria_llamadas enable row level security;

revoke all on public.secretaria_clientes, public.secretaria_recados,
              public.secretaria_citas, public.secretaria_uso,
              public.secretaria_tareas, public.secretaria_llamadas from public, anon, authenticated;
revoke execute on function public.secretaria_sumar_segundos(text, text, int) from public, anon, authenticated;
grant execute on function public.secretaria_sumar_segundos(text, text, int) to service_role;
revoke execute on function public.secretaria_sumar_recarga(text, text, int) from public, anon, authenticated;
grant execute on function public.secretaria_sumar_recarga(text, text, int) to service_role;
