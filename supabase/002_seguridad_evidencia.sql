-- ============================================================
-- Aduana IA - 002: cierra la fuga de la vista evidencia_cobranza
-- ============================================================
-- Antes: la vista corría con los permisos de su dueño (postgres), saltándose
-- el RLS de public.llamadas, y quedaba abierta a la anon key: cualquiera con
-- la clave pública de la app podía leer números, transcripciones y grabaciones.
-- Ahora: corre con los permisos de quien consulta (RLS aplica) y solo el
-- servidor (service_role) puede leerla.

alter view public.evidencia_cobranza set (security_invoker = true);

revoke all on public.evidencia_cobranza from public, anon, authenticated;
grant select on public.evidencia_cobranza to service_role;

-- Las tablas tampoco se leen con la anon key (RLS activo y sin políticas = nadie,
-- pero se quita además el permiso de tabla por si alguien agrega una política abierta).
revoke all on public.llamadas from anon;
revoke all on public.reportes from anon;
