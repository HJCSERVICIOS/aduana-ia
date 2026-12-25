-- ============================================================
-- Secretaria VIP - 008: sesiones de la app, datos cifrados, borrar cuenta y borrado automático
-- ============================================================
-- Va después de 003_secretaria.sql. Se puede correr más de una vez.
-- Los datos delicados llegan YA cifrados del servidor (secretaria/cifrado.py): la base nunca ve la clave.

-- ---------- datos cifrados ----------
-- Lo cifrado ocupa más: el tope de 500 letras del recado lo pone el servidor.
alter table public.secretaria_recados drop constraint if exists secretaria_recados_texto_check;
alter table public.secretaria_recados add constraint secretaria_recados_texto_check check (length(texto) <= 6000);
-- El DNI va cifrado; para saber si ya se registró se compara su huella.
alter table public.secretaria_clientes add column if not exists dni_huella text not null default '';
create unique index if not exists secretaria_clientes_dni_huella
  on public.secretaria_clientes (dni_huella) where dni_huella <> '';
-- Sube al pedir «cerrar sesiones»: el enlace anterior del calendario deja de servir.
alter table public.secretaria_clientes add column if not exists calendario_version int not null default 0;

-- ---------- sesiones de la app ----------
-- Solo la huella (sha256) de cada llave: con la base robada no se puede entrar a ninguna cuenta.
create table if not exists public.secretaria_sesiones (
  huella      text primary key check (length(huella) = 64),
  cliente_id  text not null references public.secretaria_clientes(cliente_id) on delete cascade,
  celular     text not null default '',
  equipo      text not null default '',
  creada      timestamptz not null default now(),
  vence       timestamptz not null
);
create index if not exists secretaria_sesiones_cliente on public.secretaria_sesiones (cliente_id);

-- ---------- borrar la cuenta ----------
-- De quien se fue solo queda la huella del DNI (para que no repita la prueba gratis) y sus pagos sin nombre.
create table if not exists public.secretaria_bajas (
  id          text primary key,
  dni_huella  text not null default '',
  creado      timestamptz not null default now()
);
create index if not exists secretaria_bajas_dni on public.secretaria_bajas (dni_huella) where dni_huella <> '';

-- Los pagos son contabilidad: no se borran con la cuenta, se les quita el cliente.
alter table public.secretaria_pagos drop constraint if exists secretaria_pagos_cliente_id_fkey;

create or replace function public.secretaria_borrar_cliente(p_cliente text)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare
  v_baja  text := 'baja-' || replace(gen_random_uuid()::text, '-', '');
  v_movil text;
  v_dni   text;
begin
  select movil, dni_huella into v_movil, v_dni
    from public.secretaria_clientes where cliente_id = p_cliente for update;
  if not found then
    return false;
  end if;
  insert into public.secretaria_bajas (id, dni_huella) values (v_baja, coalesce(v_dni, ''));
  update public.secretaria_pagos set cliente_id = v_baja where cliente_id = p_cliente;
  update public.secretaria_comisiones set cliente_id = v_baja, negocio = '' where cliente_id = p_cliente;
  if coalesce(v_movil, '') <> '' then
    delete from public.secretaria_yapeos where origen = 'captura' and celular = v_movil;
  end if;
  update public.secretaria_clientes set referido_por = '' where referido_por = p_cliente;
  -- Recados, citas, tareas, llamadas, minutos, cobros y sesiones se van en cascada.
  delete from public.secretaria_clientes where cliente_id = p_cliente;
  return true;
end $$;

-- ---------- borrado automático (una vez al día, secretaria/retencion.py) ----------
create or replace function public.secretaria_limpiar(p_recados int, p_historia int, p_yapes int)
returns void language sql security invoker set search_path = '' as $$
  delete from public.secretaria_recados
   where entregado < now() - make_interval(days => p_recados)
      or vence     < now() - make_interval(days => p_recados);
  delete from public.secretaria_llamadas where hora < now() - make_interval(days => p_historia);
  delete from public.secretaria_citas    where fin  < now() - make_interval(days => p_historia);
  delete from public.secretaria_tareas   where hecha and fecha < current_date - p_historia;
  delete from public.secretaria_yapeos   where usado and fecha < now() - make_interval(days => p_yapes);
  delete from public.secretaria_sesiones where vence < now();
$$;

-- ---------- permisos: solo el servidor ----------
alter table public.secretaria_sesiones enable row level security;
alter table public.secretaria_bajas    enable row level security;
revoke all on public.secretaria_sesiones, public.secretaria_bajas from public, anon, authenticated;
grant select, insert, update, delete on public.secretaria_sesiones, public.secretaria_bajas to service_role;
revoke execute on function public.secretaria_borrar_cliente(text) from public, anon, authenticated;
revoke execute on function public.secretaria_limpiar(int, int, int) from public, anon, authenticated;
grant execute on function public.secretaria_borrar_cliente(text) to service_role;
grant execute on function public.secretaria_limpiar(int, int, int) to service_role;

-- Funciones de 003 sin ruta de búsqueda fija (aviso «function_search_path_mutable» de Supabase).
alter function public.secretaria_sumar_segundos(text, text, int) set search_path = public, pg_temp;
alter function public.secretaria_sumar_recarga(text, text, int) set search_path = public, pg_temp;
