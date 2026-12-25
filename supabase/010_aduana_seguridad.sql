-- ============================================================
-- Aduana IA - 010: que nadie tenga un plan sin pagarlo
-- ============================================================
-- Requiere la 004. Activar y anular ocurren en UNA transacción: el mismo pago mandado varias
-- veces a la vez enciende un solo plan, y un pago devuelto apaga el plan que encendió.
-- Solo el servidor (service_role) puede llamar estas funciones.

alter table public.aduana_pagos add column if not exists monto   numeric(10, 2);
alter table public.aduana_pagos add column if not exists anulado timestamptz;
-- Pago que encendió el plan vigente
alter table public.aduana_suscripciones add column if not exists operacion text;

-- Devuelve: 'activado' | 'repetido' | 'ajeno' | 'anulado'
create or replace function public.activar_plan_aduana(
  p_operacion text, p_usuario text, p_plan text, p_vence timestamptz, p_monto numeric)
returns text language plpgsql security definer set search_path = public as $$
declare
  previo aduana_pagos%rowtype;
begin
  insert into aduana_pagos (operacion, usuario_id, plan, vence, monto)
  values (p_operacion, p_usuario, p_plan, p_vence, p_monto)
  on conflict (operacion) do nothing;
  if not found then
    select * into previo from aduana_pagos where operacion = p_operacion;
    if previo.usuario_id <> p_usuario then return 'ajeno'; end if;
    if previo.anulado is not null then return 'anulado'; end if;
    return 'repetido';
  end if;
  insert into aduana_suscripciones (usuario_id, plan, vence, pendiente, prueba_usada, operacion)
  values (p_usuario, p_plan, p_vence, null, true, p_operacion)
  on conflict (usuario_id) do update
    set plan = excluded.plan, vence = excluded.vence, pendiente = null,
        prueba_usada = true, operacion = excluded.operacion;
  return 'activado';
end;
$$;

-- Devolución o contracargo. Si ese pago sostenía el plan vigente, el cliente vuelve a su último
-- pago bueno que siga vigente; si no tiene otro, el plan se apaga. Devuelve el cliente (null = no existe).
create or replace function public.anular_pago_aduana(p_operacion text)
returns text language plpgsql security definer set search_path = public as $$
declare
  cliente text;
  otro aduana_pagos%rowtype;
begin
  update aduana_pagos set anulado = coalesce(anulado, now())
    where operacion = p_operacion returning usuario_id into cliente;
  if cliente is null then return null; end if;
  perform 1 from aduana_suscripciones
    where usuario_id = cliente and operacion = p_operacion for update;
  if not found then return cliente; end if;
  select * into otro from aduana_pagos
    where usuario_id = cliente and anulado is null and vence > now()
    order by creado desc limit 1;
  if found then
    update aduana_suscripciones set plan = otro.plan, vence = otro.vence, operacion = otro.operacion
      where usuario_id = cliente;
  else
    update aduana_suscripciones set vence = now(), operacion = null where usuario_id = cliente;
  end if;
  return cliente;
end;
$$;

revoke all on function public.activar_plan_aduana(text, text, text, timestamptz, numeric) from public, anon, authenticated;
revoke all on function public.anular_pago_aduana(text) from public, anon, authenticated;
grant execute on function public.activar_plan_aduana(text, text, text, timestamptz, numeric) to service_role;
grant execute on function public.anular_pago_aduana(text) to service_role;
