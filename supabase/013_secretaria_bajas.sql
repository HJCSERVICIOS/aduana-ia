-- ============================================================
-- Secretaria VIP - 013: borrar la cuenta sin perder la devolución, y borrado a los 30 días sin servicio
-- ============================================================
-- Va después de 008, 011 y 014 (usa la inscripción). Correr ANTES de desplegar esta versión. Se puede correr más de una vez.

alter table public.secretaria_clientes
  -- Faltaba desde el PR 14: sin esta columna la base rechaza guardar CUALQUIER ficha.
  add column if not exists avance_config      jsonb not null default '[]'::jsonb,
  add column if not exists sin_servicio_desde text not null default '',   -- AAAA-MM-DD: desde cuándo no atiende
  add column if not exists borrado_avisado    text not null default '';   -- AAAA-MM-DD: cuándo se le avisó

-- Si se le debe dinero, su celular queda aquí SOLO hasta que se le yapea.
alter table public.secretaria_bajas
  add column if not exists devolucion numeric(10,2) not null default 0,
  add column if not exists celular    text not null default '',
  add column if not exists devuelto   timestamptz,
  add column if not exists operacion  text not null default '',
  -- Por si vuelve: no paga otra inscripción, no tiene otros 7 días y su vendedor cobra la venta que aún no ganó.
  add column if not exists inscripcion text not null default '',
  add column if not exists activada    text not null default '',
  add column if not exists venta       numeric(10,2) not null default 0;

create or replace function public.secretaria_borrar_cliente(p_cliente text)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare
  v_baja  text := 'baja-' || replace(gen_random_uuid()::text, '-', '');
  v_movil text;
  v_dni   text;
  v_des   jsonb;
  v_insc  text;
  v_act   text;
  v_debe  numeric(10,2) := 0;
begin
  select movil, dni_huella, desafiliacion, inscripcion, activada into v_movil, v_dni, v_des, v_insc, v_act
    from public.secretaria_clientes where cliente_id = p_cliente for update;
  if not found then
    return false;
  end if;
  if coalesce(v_des->>'devuelto', '') = '' then
    v_debe := coalesce((v_des->>'devolucion')::numeric, 0);
  end if;
  insert into public.secretaria_bajas (id, dni_huella, devolucion, celular, inscripcion, activada, venta)
    values (v_baja, coalesce(v_dni, ''), v_debe, case when v_debe > 0 then coalesce(v_movil, '') else '' end,
            coalesce(v_insc, ''), coalesce(v_act, ''), coalesce((v_des->>'venta')::numeric, 0));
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
revoke execute on function public.secretaria_borrar_cliente(text) from public, anon, authenticated;
grant execute on function public.secretaria_borrar_cliente(text) to service_role;
