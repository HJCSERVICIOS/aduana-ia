-- ============================================================
-- Secretaria VIP - 014: inscripción única de S/50 y comisión fija del vendedor
-- (servidor/secretaria/cobro.py, comisiones.py y activacion.py)
-- ============================================================
-- Va después de 011. Correr ANTES de desplegar esta versión: sin estas columnas Supabase rechaza el
-- guardado de la ficha y de los pagos. Se puede correr más de una vez. Las tablas siguen cerradas a
-- anon y authenticated (003_secretaria.sql).
--
-- Venta: el primer Yape trae mes + inscripción → S/40 al vendedor (tipo 'bono') desde el día 8.
-- Renovación: S/5 (tipo 'residual') por cada mes que el cliente vuelve a pagar, a los 15 días.

alter table public.secretaria_clientes
  add column if not exists inscripcion text not null default '';            -- ISO: cuándo la pagó; '' = la debe (no se devuelve ni se cobra dos veces)

alter table public.secretaria_pagos
  add column if not exists inscripcion numeric(10,2) not null default 0;    -- qué parte de «monto» es inscripción

-- Una devolución entra como un pago negativo (plan 'devolucion'): sum(monto) es lo que quedó en caja.
comment on column public.secretaria_pagos.monto is 'Con IGV, por Yape. Negativo = devolución al cliente';
comment on column public.secretaria_comisiones.pagar_desde is 'bono: día 8 (ya no hay devolución); residual: 15 días después del pago';
