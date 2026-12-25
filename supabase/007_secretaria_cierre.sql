-- ============================================================
-- Secretaria VIP - 007: cierre de permisos de TODA la base
-- ============================================================
-- Se corre en el proyecto de Supabase de Secretaria VIP (cada negocio tiene el suyo).
-- La clave pública (anon) y los usuarios con sesión (authenticated) no pueden leer, escribir ni
-- ejecutar nada; solo el servidor (service_role). Vale también para lo que se cree después.

alter default privileges in schema public revoke all on tables    from public, anon, authenticated;
alter default privileges in schema public revoke all on sequences from public, anon, authenticated;
alter default privileges in schema public revoke all on functions from public, anon, authenticated;
-- El permiso de ejecutar que Postgres da a todos por defecto solo se quita sin "in schema".
alter default privileges revoke execute on functions from public;

alter default privileges in schema public grant all     on tables    to service_role;
alter default privileges in schema public grant all     on sequences to service_role;
alter default privileges in schema public grant execute on functions to service_role;

revoke all on all tables    in schema public from public, anon, authenticated;
revoke all on all sequences in schema public from public, anon, authenticated;
revoke all on all functions in schema public from public, anon, authenticated;

grant usage on schema public to service_role;
grant all     on all tables    in schema public to service_role;
grant all     on all sequences in schema public to service_role;
grant execute on all functions in schema public to service_role;

-- Rutas de búsqueda fijas: nadie puede colar una tabla con el mismo nombre desde otro esquema.
alter function public.secretaria_sumar_segundos(text, text, int) set search_path = public, pg_temp;
alter function public.secretaria_sumar_recarga(text, text, int)  set search_path = public, pg_temp;

-- Si alguna tabla quedó sin RLS o con permisos públicos, la migración falla y no se aplica nada.
do $$
declare
  malas text;
begin
  select string_agg(c.relname, ', ') into malas
  from pg_class c
  where c.relnamespace = 'public'::regnamespace
    and ((c.relkind in ('r', 'p') and not c.relrowsecurity)
      or (c.relkind in ('r', 'p', 'v', 'm')
          and (has_table_privilege('anon', c.oid, 'select, insert, update, delete')
            or has_table_privilege('authenticated', c.oid, 'select, insert, update, delete'))));
  if malas is not null then
    raise exception 'Tablas sin proteger: %', malas;
  end if;
end $$;
