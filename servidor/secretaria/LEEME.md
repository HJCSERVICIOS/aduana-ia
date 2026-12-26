# Secretaria VIP — esqueleto

Secretaria virtual con IA para abogados, médicos, contadores y empresarios.
Contesta, agenda citas, toma mensajes, pasa llamadas urgentes y **da recados por
contacto** ("cuando llame la señora Carmen, dile que su sentencia sale el martes").

Es otra marca, pero vive en el mismo repo y el mismo servidor que Aduana IA:
usa la misma central (Asterisk), el mismo portero de 0–6 s, el mismo motor de voz
(pipecat + Gemini), Supabase y n8n/WhatsApp.

## Cómo entra una llamada

```
Llaman al profesional → no contesta / ocupado → desvío al número de la central
 └─ Asterisk: "¿aló?" grabado + portero 0-6 s (sin IA, costo 0)
     ├─ robot / marcador → se cuelga (NO gasta minutos del plan)
     ├─ lista blanca (pase directo) → pasa al celular
     ├─ spam conocido → troleo si también tiene Aduana; si no, se cuelga
     └─ persona real → servidor: ¿este número es de un cliente con Secretaria?
          ├─ sí y le quedan minutos → extensión "secretaria" (IA)
          │     · "Buenos días, ... ¿su nombre, por favor?" → "¿y su apellido?"
          │     · recado para ese nombre y apellido → lo entrega (llame del número que llame)
          │     · "El doctor no puede atender, ¿en qué le puedo atender?"
          │     · dudas → responde con la ficha (horario, dirección, precios)
          │     · cita → horas libres → reserva
          │     · urgente → pasa al celular del profesional
          │     · si no → toma mensaje
          ├─ sí pero sin minutos → buzón grabado (sin IA)
          └─ no → recepción normal de Aduana
     Al colgar: resumen por WhatsApp (n8n) y se descuentan los minutos.
```

## El jefe da órdenes por voz

El profesional le habla a su secretaria como a una persona, de dos formas:

1. **Llama a la central desde su celular** (un botón o contacto "Mi secretaria"). La central reconoce
   su número, la secretaria le pide su clave de jefe (el número se puede falsificar) y entra en
   **modo jefe**.
2. **Nota de voz por WhatsApp** (el botón del micrófono). n8n la manda a `POST /secretaria/nota-voz`
   y Gemini la convierte en órdenes. Un texto libre por WhatsApp funciona igual.

Una frase puede traer varias órdenes. "Si me llama la señora Carmen Suárez, dile que la sentencia está
para el jueves; yo la llamo el viernes" = **recado** para Carmen + **recordatorio** para el jefe el viernes.

| Orden | Ejemplo |
|---|---|
| recado | "Si me llama Ernesto García, que pase el jueves por los resultados de sus análisis" |
| llamar (recordatorio) | "Yo la llamo el viernes" → ese día, a las 7:30, le llega en su agenda |
| cita | "Agéndame a Juan Pérez mañana a las 4" |
| pase_directo | "Cuando me llamen mis hijos Ernesto, María, Juan o mi esposa Luisa, pásamelos directo" |
| quitar_pase_directo / contacto / aviso | "Ya no pases a Juan", "el número de Ernesto es...", "hoy estoy en audiencia" |

**Pase directo:** si la persona llama desde su número conocido, el portero la manda al celular sin
IA y sin gastar minutos, y llega un WhatsApp "te paso a Luisa (esposa)". Si llama de otro número y dice
su nombre, la secretaria le pasa la llamada (queda anotado en el resumen).

**Agenda y resumen por WhatsApp:** a las 7:30, citas y llamadas que debe hacer hoy; a las 20:00, quién
llamó, a qué hora, qué pasó, robots colgados, lo de mañana y los recados sin entregar. `hecho Carmen`
marca un pendiente como hecho.

**Transparencia de minutos (Héctor 15-dic):** cada llamada del resumen muestra lo que descontó
("[1 min 35 s]" o "[sin costo]"), y al final va la cuenta: minutos de hoy, del mes, lo que queda y
cuántas llamadas no costaron nada (robots, pase directo, buzón, menos de 15 s). `minutos` por
WhatsApp da la misma cuenta en cualquier momento.

## Pendientes con hora y recordatorios (Héctor 15-dic, 7:47)

"Llamar a la señora Carmen Suárez a las 3" → WhatsApp a las 2:50 ("📞 Doctor, recuerde llamar a la
señora Carmen Suárez a las 3 de la tarde"). "Almuerzo con Ernesto García en Vivaldi de Miraflores a la 1"
→ aviso a las 12 (una hora antes, por el tráfico). Otras cosas: 30 min antes. A las **9:00** llega la
agenda del día en orden de hora. Pasada la hora, el pendiente sale solo de la cola.

Cada recordatorio y la agenda de la mañana **descuentan 10 s** del plan y salen en el resumen
("3 recordatorio(s) por WhatsApp (30 s)"). El resumen de la noche también descuenta: todo se cobra.

## Minutos que se acaban: recarga o subir de plan

Al 80 % y al llegar a cero la secretaria manda: cuánto queda, **en qué se usaron** este mes (llamadas
atendidas, llamadas del jefe, recordatorios) y dos salidas: `recargar 30` (S/34,90) o `recargar 60`
(S/68,90), o `subir plan` (ej. de S/59,90 a S/75,90: 12 min más por S/16, "más minutos por menos
dinero"). Precios de recarga PROVISIONALES.

Planes (Héctor 15-dic, 8:24): sin plan básico. Se entra con una PRUEBA gratis de 15 min por 7 días;
luego VIP S/59,90 = 45 min, S/75,90 = 57, S/99,90 = 75 e ilimitado S/400 al mes con uso justo de
750 min (Héctor 8:31; al llegar, un asesor revisa el caso). Vencida la prueba, las llamadas van al buzón. El pago confirma la recarga con `POST /secretaria/recargas`.
Sin minutos, las llamadas van al buzón: no se pierde ninguna.

## Configurar la secretaria por voz (Héctor 15-dic, 7:51)

El cliente escribe `configurar` por WhatsApp (o toca "Configura tu secretaria" en la app) y llama a su
secretaria desde su celular. Ella le pregunta su profesión, nombre y cómo quiere que lo nombre
(doctor/doctora, señor/señora/señorita o solo su nombre), le lee el saludo para que lo apruebe y le
ofrece cada habilidad una por una ("¿La activo?"): recados, citas, pasar llamadas urgentes, aviso al
instante con voz, recordatorios, agenda de las 9, resumen de la noche. Las emergencias no se apagan.
Al final le manda por WhatsApp cómo quedó. Esa llamada es lo único que **no se cobra** (puede durar hasta 10 min). La
primera llamada del jefe siempre entra en este modo. Ver `configuracion.py`.

Desde la PC: los mismos comandos funcionan en WhatsApp Web o WhatsApp de escritorio.

## Comisiones de vendedores (Héctor 15-dic, 8:24)

Cada vendedor tiene un código (`POST /secretaria/vendedores`). El doctor lo pone al registrarse.
Cuando la pasarela confirma un pago, n8n llama a `POST /secretaria/pagos` (cliente, plan, monto con IGV):
se activa el plan y se calculan las comisiones. **S/40 por venta** (primer mes + activación asistida de S/50) y **S/5 por cada
renovación** pagada (Héctor 25-dic; reemplaza el bono de S/10 y el 5 %). Las recargas no pagan comisión. El vendedor ve su
cuenta en `GET /secretaria/vendedores/{codigo}/cuenta`: doctores, planes y montos, nunca llamadas ni
recados. Ver `comisiones.py`.

Se paga el **15 y el 30** (en febrero, el último día) y solo por los clientes que ese día siguen suscritos: las ventas que
ya pasaron el día 8 y las renovaciones con 15 días. La del que canceló queda retenida y se paga si vuelve.
Ver `GET /secretaria/vendedores/{codigo}/por-pagar` y, tras yapearle, `POST .../liquidar`.

## Cobro por Yape (Héctor 15-dic, 8:31–8:38)

Sin códigos para el doctor (la gente los olvida). 3 días antes de vencer y el día que vence, con la
agenda, le llega a su celular la imagen del Yape de la empresa con su monto; por detrás se guarda un
**cobro** con código interno, su celular y el monto. El doctor yapea y manda la **captura** por WhatsApp
desde su mismo celular (`POST /secretaria/yape/captura?celular=...`, Gemini la lee). A la empresa le
llega el **aviso de Yape** (`POST /secretaria/yape/aviso`), igual que en Dark Kitchen: el celular de cobro
tiene la app "Notification Forwarder" apuntando a esa ruta (clave en `x-api-key`, `Bearer` o `?k=`; campos
`title`/`text`/`package`/`timestamp_ms`; el mismo aviso reenviado dos veces se cuenta una). Se ignoran
"te pide", "yapeaste a", promos y sorteos. Se guarda el monto, el nombre y el código de seguridad de 3
dígitos; si la captura también lo trae, ese código es lo que manda en el cruce. El bot cruza celular + monto + aviso (y el
nombre si no hay cobro pendiente): si calza, activa el mes o la recarga, le escribe al doctor "pago
recibido" y a su vendedora ("Señorita María del Pilar, su doctor Juan Guevara ha cancelado S/75,90...").
Lo que no calza queda en `secretaria_yape_por_revisar` para una persona. `POST /secretaria/pagos`
sigue para confirmar a mano. Una sola prueba gratis por doctor (nombre + DNI). La imagen que recibe cada doctor
se arma en el momento (`tarjeta_yape.py`, `GET /secretaria/cobro/{cliente}/tarjeta.png`): su nombre,
"Tu Secretaria VIP requiere el pago de su sueldo", "Yapea al" + número, el QR de la empresa
(dibujado nítido desde `SECRETARIA_YAPE_QR_TEXTO`) y el monto de su plan. Al confirmarse el pago le llega
la tarjeta "¡Pago confirmado!" (`GET /secretaria/pago/{cliente}/confirmacion.png`: monto, hasta qué fecha
y cuántos minutos; en recargas "¡Recarga confirmada!"). Las dos tarjetas saludan con el trato y el nombre
que el cliente eligió al registrarse ("¡Hola, ingeniero Juan Guevara!", "¡Hola, arquitecta ...!", o solo
su nombre); nunca "doctor" a quien no lo es. PENDIENTE: el formato real
del aviso de Yape del flujo de las Dark Kitchen.

## Cómo empieza un cliente (Héctor 15-dic, 9:00): no se descarga nada

1. El vendedor lo da de alta desde SU WhatsApp: «alta Juan Guevara, ingeniero, 987654321, 41234567»
   (`POST /secretaria/vendedor/whatsapp`; se le reconoce por su celular; «mi cuenta» le da sus comisiones).
2. Al cliente le llega la bienvenida (`bienvenida.py`, `GET /secretaria/bienvenida/{id}.png`): la cara de
   su secretaria (`marca/avatar.png`), prueba gratis y 3 pasos: guardar el número, activar el desvío
   **004*NÚMERO# (cuando no contesta, está ocupado o sin señal; se quita con ##004#) y «configurar».
3. Se configura conversando (gratis). Luego da órdenes por WhatsApp o nota de voz; las frases de siempre
   se entienden sin IA (`ordenes_simples.py`), lo demás con Gemini.
4. Dos días antes de terminar la prueba y el día final: lista de planes; responde «plan 75» y le llega su
   tarjeta de Yape. Recargas y «subir plan» igual. Al vencer el mes: aviso el día siguiente (ya en buzón).
5. Los minutos van por período pagado (30 días), no por mes de calendario.
`marca/volante.html` es el volante vertical para que los vendedores lo muestren.

## Demo del vendedor, activación y desafiliarse (Héctor 25-dic)

Reemplaza la prueba gratis de 15 minutos: primero paga su mes, después prueba 7 días.

1. **`/vender`** es el aplicativo del vendedor, distinto del que instala el cliente. Se abre en su celular y se
   agrega a la pantalla de inicio. Entra con su código y su clave (`POST /secretaria/vendedores` la devuelve una sola
   vez; `POST /secretaria/vendedores/{codigo}/clave` da otra). No ve llamadas, recados ni códigos.
2. **Demo en vivo** (`demo_viva.py`): escribe el nombre y la profesión del cliente y la secretaria contesta con ese
   nombre en la pantalla, toma la cita y el WhatsApp aparece al instante. También se le puede escribir. Vive 20 minutos
   en memoria; no lee ni guarda datos de clientes.
   Tiene tres lados: «Le escriben» (un paciente pide cita y contesta con números), «La llaman» y «Le avisa» (el WhatsApp
   del cliente). El guion de 3 minutos está en la misma pantalla.
3. **Llamada de verdad**: con `SECRETARIA_NUMERO` y `SECRETARIA_RANURAS` puestos, la demo muestra dos QR. El cliente
   escribe «Hola» al WhatsApp (abre las 24 h gratis) y llama desde el celular que anotó el vendedor. `/portero` lo
   reconoce, contesta la secretaria real y sale el evento `secretaria_demo` (`celular`, `texto`), que n8n manda tal cual.
   Lo que él escribe entra por `/secretaria/nuevo/whatsapp`, como cualquier número que no es cliente. Tope: 3 llamadas.
4. **Paga** (QR de Yape, igual que siempre). Al confirmarse el pago sale `secretaria_codigo_activacion` al WhatsApp del
   cliente. No vence, sirve una vez, y pedir otro anula el anterior. Se guarda solo su huella.
5. **Activa** en la app («Tengo un código de activación») o mandando el código por WhatsApp. Ahí empiezan los 7 días de
   prueba y, después, sus 30 días. Los minutos del plan son uno solo para los 37 días.
6. **«Desafiliarme»** en la app o por WhatsApp. Dentro de los 7 días se apaga al instante y se le devuelve su mes, no
   la activación asistida; después no se le cobra más y atiende hasta el último día pagado. La devolución se da una sola vez por persona.
7. **Devolver** lo hace una persona: `GET /secretaria/devoluciones` dice a quién y cuánto; después de yapearle,
   `POST /secretaria/devoluciones/{cliente_id}/hecha?operacion=…`.
8. La comisión del vendedor se anota al activarse, se paga desde el día 8 y se anula si hay devolución. Si ese cliente
   vuelve y se queda, el vendedor sí la gana.
9. **Activación asistida** (`INSCRIPCION` en `modelos.py`, S/50): se suma al primer mes de cualquier plan en un solo Yape
   (S/129,90 con el de S/79,90), con vendedor o sin él. Se cobra una sola vez: no al renovar, ni al cambiar de plan, ni a
   quien vuelve. No se devuelve. La devolución entra en `secretaria_pagos` con monto negativo. SQL: `014`.

**Demo 1 y Demo 2** (`explicada.py`, se dibujan con `visor.html`): se cuentan solas, con la voz del celular, y las dos
se abren en `/vender`. La **Demo 1** es solo para el vendedor y pide su clave: qué decir, argumentos por profesión,
respuestas a las dudas, cierre y comisiones. La **Demo 2** se la muestra al cliente: la app y su WhatsApp funcionando en un
celular dibujado, con su nombre y profesión; al terminar, él la prueba en vivo (`demo_viva.py`). La misma Demo 2, con un
doctor de ejemplo, está en `/app/demo` sin clave: va en la bienvenida y en la app («Ver cómo funciona»). Los montos y los
días salen de las constantes con que se cobra.

**El paciente que escribe, con clientes reales** (`paciente_whatsapp.py`): el cliente manda «mi enlace de citas» y comparte
ese enlace. El mensaje ya trae su código, porque todos comparten un solo WhatsApp y hay que saber a qué doctor le
escriben. Usa su horario de citas; si no lo puso, pregunta la hora y se la consulta. Una hora antes sale un recordatorio
(`secretaria_aviso_whatsapp`, plantilla). Las conversaciones viven en memoria.

Antes de desplegar: correr `supabase/011_secretaria_activacion.sql`. Eventos nuevos para n8n:
`secretaria_codigo_activacion`, `secretaria_vendedor_pago`, `secretaria_desafiliado`, `secretaria_baja` (a la empresa),
`secretaria_vendedor_baja`, `secretaria_fin_servicio`, `secretaria_devolucion_hecha`, `secretaria_demo`.

## Simulador (todo el flujo sin línea, WhatsApp ni Yape reales)

`python -m secretaria.simulador` → http://127.0.0.1:8095/simulador (o `docker compose --profile simulador
up -d simulador`). Tres celulares en pantalla (cliente, vendedor, empresa), llamadas simuladas,
configuración por voz (en Chrome habla y escucha), Yape (aviso y captura a mano) y un reloj para adelantar
días. Todo en memoria; usa un QR que dice «SIMULADOR - NO PAGAR». Si se publica: `SIMULADOR_CLAVE` en el
.env pide clave.

**Llamada con voz** (panel 4): la secretaria contesta en voz alta y quien llama responde hablando,
turno por turno (nombre → apellido → recados → motivo → "¿algo más?"; "emergencia" avisa al instante sin pasar la llamada; desde el
celular del cliente es el jefe y da órdenes). El 🎙️ graba en el navegador y el servidor lo transcribe
con faster-whisper (`Dockerfile.simulador`, modelo `WHISPER_MODELO_SIMULADOR`, por defecto `small`, se
descarga la primera vez). Si el servidor no tiene oído, usa el dictado del navegador. Si algo falla, el
motivo sale en una franja abajo (permiso del micrófono, no le oí...).

## Archivos

| Archivo | Qué hace |
|---|---|
| `modelos.py` | Ficha del cliente, planes (minutos), recado, cita |
| `libreta.py` | Guarda fichas, recados, citas y minutos (memoria o Supabase) + regla de privacidad |
| `agenda.py` | Horas libres según horario y citas; reserva; "martes 15 a las 3:30 de la tarde" |
| `minutos.py` | Tope por plan, aviso al 80 %, llamadas < 15 s gratis |
| `ruteo.py` | **El cruce con Aduana**: ajusta la decisión del portero |
| `whatsapp.py` | Órdenes por WhatsApp sin IA: `recado Carmen 987654321: ...`, `aviso: ...`, `recados`, `minutos` |
| `ordenes.py` | Las órdenes del jefe (recado, recordatorio, cita, pase directo...) y cómo se cumplen |
| `voz.py` | Gemini escucha la nota de voz (o lee el texto libre) y devuelve las órdenes |
| `resumen.py` | Agenda de la mañana y resumen diario, y el reloj que los manda |
| `cobro.py` | Cobro mensual por Yape: imagen, monto, cobro interno, quién pagó |
| `tarjeta_yape.py` | Dibuja la tarjeta de Yape de cada doctor (nombre, QR, monto) |
| `yape.py` | Lee la captura (Gemini) y el aviso de Yape y los cruza solo |
| `pagos.py` | Aplica un pago: activa el mes o la recarga, comisiones y avisos |
| `comisiones.py` | Código de vendedor, bono S/10, residual 5 %, cuenta del vendedor |
| `configuracion.py` | Configurarla por voz: habilidades con sí/no, trato y saludo |
| `prompts.py` | Cómo habla la secretaria y sus reglas fijas |
| `llamada.py` | La llamada de voz (pipecat + Gemini Live) con sus herramientas |
| `api.py` | Rutas `/secretaria/*` (en la misma API de Aduana) |
| `fichas_ejemplo.json` | Un cliente de prueba |
| `bienvenida.py` | Bienvenida al registrarse y código de desvío |
| `vendedor_whatsapp.py` | Alta y cuenta del vendedor por WhatsApp |
| `ordenes_simples.py` | Órdenes de siempre entendidas sin IA |
| `simulador.py`, `simulador.html`, `config_simulada.py` | El simulador web |
| `marca/` | Avatar de la secretaria y volante |
| `../../supabase/003_secretaria.sql` | Tablas (solo el servidor las lee) |

## Cómo quiere que lo llamen

En el registro el cliente da su profesión (o ninguna), su nombre y cómo quiere que lo nombren:
señor, señora, señorita, su título (doctora, ingeniero...) o solo su nombre. El saludo sale solo:
"Buenos días, soy la asistente virtual de la señorita María Suárez". Lo cambia y lo escucha **desde
su celular**: por WhatsApp (`llámame señorita`, `llámame por mi nombre`, `mi nombre: ...`,
`mi profesión: ...`, `escuchar saludo` → nota de voz con el saludo) o diciéndoselo a su secretaria
cuando la llama.

## Perfiles por profesión

`profesiones.py` tiene un perfil por profesión (médico, psicólogo, odontólogo, abogado, contador,
ingeniero, arquitecto, empresario, otro). Cada uno define cómo se nombra al profesional
("la doctora", "el ingeniero"), los motivos típicos de llamada, qué datos extra pedir (al ingeniero
le importa la empresa y el repuesto) y qué es urgente en ese rubro. Son supuestos para empezar.

**Aviso al instante, con voz (modo_aviso="inmediato", aviso_voz=true):** para quien está en ruta o
fuera de Lima. Cada mensaje le llega apenas cuelga quien llamó: "Ingeniero, lo llamó Juan Pérez, de
la empresa Repuestos Andinos, a las 10:15. Me indica lo siguiente: ...". La voz la genera Piper en el
servidor (gratis); WhatsApp la entrega cuando vuelve la señal.

**Aviso para todos con hora de fin:** "estoy viajando a Chiclayo, aterrizo a las 9 de la noche".
La secretaria se lo dice a cada persona y toma su recado. A las 9 el aviso se apaga solo y llega
"Mientras tanto te llamaron 3 personas: ...".

## Emergencias

Siempre activas (no se apagan), con palabras generales ("emergencia", "accidente", "no respira") y un
paquete por rubro en `emergencia.py` (abogado: "detención", "comisaría", "embargo"; ingeniero o
arquitecto: "se cae el edificio", "derrumbe"; médico, psicólogo, contador, empresario...). Héctor
15-dic: la llamada **NUNCA se pasa** (los cobradores lo explotarían). Se avisa al instante por WhatsApp
(`secretaria_emergencia`) con quién llama, su número y qué dijo; el profesional decide si devuelve.
A quien llama se le recuerda 106 / 116 / 105 si es una emergencia real.

## «¿Qué le respondo?» y avisar de su parte

Si quien llamó dejó un mensaje con preguntas, la secretaria le escribe al jefe: "Doctor, lo llamó la
señora María del Carmen García a las 16:47: «…». ¿Qué le respondo cuando vuelva a llamar?"
(`secretaria_que_respondo`, 10 s; +40 s si va como plantilla). Lo que conteste (texto o voz) queda como
recado para esa persona y se le avisa AL TOQUE (Héctor 22:17), sin esperar a que vuelva a llamar:
`secretaria_aviso_whatsapp` = UN texto corto desde el WhatsApp de la empresa (plantilla de servicio,
40 s), sin audio, que termina con "comuníquese al teléfono o WhatsApp del doctor"; si responde, no se
le contesta por ahí (`no_responder`). Si es cita o reunión y no dijo dónde, antes pregunta "indíqueme la
dirección donde será la reunión" (en su consultorio u oficina usa la dirección de la ficha). Si dice
«llámala y dile que…» → `secretaria_devolver_llamada` (la central la llama de su parte; mostrar el
número del doctor sería suplantarlo; ~60 s estimados). Código: `respuestas.py`.

## Llamadas de coordinación y tarjeta de órdenes

WhatsApp cobra lo que mandamos fuera de las 24 h desde el último mensaje del cliente (plantilla ≈
S/0,10 = 40 s de sus minutos). Por eso, si no nos escribió, la central lo LLAMA a las 8, 9 y 10
(`SECRETARIA_HORAS_LLAMADA`, evento `secretaria_timbrazo` con `n` y `si_contesta`): 8 "comuníquese conmigo
por WhatsApp diciéndome «hola»…", 9 "necesito coordinar con usted sus actividades del día…", 10 "disculpe
que lo moleste…". Se detiene apenas escribe. Nunca notas de voz ni WhatsApp para pedir el «hola» (Héctor
22:24: sería iniciar nosotros la conversación). Ya con la ventana abierta va gratis su agenda, el pedido
"dígame su agenda de hoy" y la tarjeta "Darle órdenes a su secretaria" a las 9, 12, 3 y 6
(`SECRETARIA_HORAS_TARJETA`), salvo que haya dado órdenes en las últimas 3 h o dijo «no» ese día.
`POST /secretaria/ordenes-voz`: ella le lee lo que entendió (se cobra) y pregunta el apellido si falta
o si tiene varios contactos con ese nombre.

## Configuración que AFIRMA (Héctor 22:45)

Nunca "¿puedo…?": "Activo la función para mandarle cada mañana, a las 9, su agenda… ¿Está de acuerdo?".
Si dice que no a la agenda o al resumen, ofrece otra hora ("a las 6 de la tarde") o «ninguna». Funciones:
recados, agenda (sola o consultando), `enviar_mensajes` (por orden suya, a clientes/pacientes, gente de
trabajo, amistades y familia), `filtro` (cortar bots de cobranza y vendedores; apagado = también los
atiende la secretaria, `ruteo.py`), aviso inmediato, recordatorios, agenda de la mañana y resumen de la noche.
Llamadas personales (pichanga, cumpleaños…): "Ingeniero, lo llamó Juan Carlos por un asunto personal: «¿te
apuntas…?». ¿Qué le digo?" → «dile que sí» / «dile que no» / «que me llame» (se le avisa y su próxima
llamada pasa directo hasta mañana).

## Empresas, pagos, cumpleaños y calendario (Héctor 22:49–22:53)

- Los robots y llamadas grabadas los corta el portero de Aduana (`filtro`). Bancos, seguros y empresas con
  PERSONA no se cortan (`empresas`): motivo al resumen; si la misma empresa llama 3 veces en 30 días, "he
  recibido 3 llamadas de BBVA por sus tarjetas, ¿qué les digo?" → «córtales» o un texto (`respuestas_empresa`,
  va en el prompt). Código: `pagos_mes.py`, `respuestas.py`.
- Pagos de cada mes (`pagos`): en la configuración se pregunta uno por uno (teléfono, internet, luz, agua,
  alquiler, tarjeta, pensión de hijos, colegio) y "¿qué otros pagos…?"; se recuerdan UN DÍA ANTES en la
  agenda de la mañana. Sin fecha → "mañana le pido la fecha" (`pagos_sin_fecha`). Si una respuesta o un
  mensaje trae un pago con día ("pago el 14", "los 12 la pensión"), ofrece recordarlo el día anterior.
  Orden directa: «recuérdame el 11 de cada mes pagar…» (ese mismo día).
- Cumpleaños (`cumpleanos.py`): un día antes y el mismo día; los va pidiendo de a pocos (uno al día, en el
  «¿cómo vamos?») hasta tener 15. «el cumpleaños de mi mamá es el 3 de mayo».
- Calendario (`calendario.py`): `GET /secretaria/calendario/{id}.ics?k=…` (clave HMAC con API_TOKEN) con
  citas, compromisos, pagos (mensuales) y cumpleaños (anuales). Se agrega una vez en Google Calendar
  («Desde URL») o iPhone. WhatsApp «calendario» da el enlace. Falta `SECRETARIA_URL_PUBLICA` al encender.

## Agenda: sola o consultando (Héctor 22:20)

En la configuración la secretaria explica, y repite (redundante a propósito), que ella maneja su agenda
y necesita órdenes constantes, y pregunta si agenda sola o consulta (`Ficha.agendar`, por defecto
"consultar"). Consultando: separa la hora, le dice a quien llama "se la consulto y le aviso por
WhatsApp" y al jefe "llamó Greco Contratistas y pidió una reunión para el viernes 10… ¿Se la confirmo?"
(`secretaria_confirmar_cita`, botones ✅/❌). ✅ → pide la dirección si falta → WhatsApp a quien llamó.
❌ → se borra y pregunta "¿qué le digo?".

"Súper pendiente" (Héctor 22:26): SOLO con la ventana abierta, de 8 am a 8 pm, cada 1 h 30
(`SECRETARIA_SEGUIMIENTO_MIN`) le habla por NOTA DE VOZ (`respuestas.insistir`): primero lo pendiente
(cita por confirmar, «¿qué le respondo?»); si no hay nada, "Doctor, disculpe que lo interrumpa. ¿Cómo
vamos? ¿Tiene nuevas órdenes para mí?" (`secretaria_seguimiento`). No interrumpe si escribió o se le
habló hace menos de 1 h 30, ni si dijo «no» ese día. Con la ventana abierta reemplaza a la tarjeta de
órdenes. Descuento del «¿cómo vamos?»: `SECRETARIA_SEGUNDOS_SEGUIMIENTO` (10 s cada uno, decidido por Héctor).

## Recados por nombre y apellido

La secretaria siempre pide nombre y apellido antes de atender. Un recado para "Juan García"
se entrega a quien diga "Juan García", llame del número que llame. Todo (mensajes, citas,
resumen) sale a nombre propio; el número solo aparece si la persona no dijo su nombre.
Para un recado delicado, el profesional puede agregar una clave y la secretaria la pedirá.

## Encender (cuando Héctor dé el OK)

0. Primero los pasos de `docs/seguridad-secretaria.md`: sin esas claves no arranca.

1. `SECRETARIA_RANURAS=1` en el `.env` (0 = apagada).
2. Correr `supabase/003_secretaria.sql`, `supabase/007_secretaria_cierre.sql` y `supabase/008_secretaria_seguridad.sql` en el proyecto de Supabase de Secretaria VIP (o usar `fichas_ejemplo.json` sin Supabase).
3. Grabar `sonidos/buzon-secretaria` ("El profesional no puede atender; deje su mensaje después del tono").
4. Crear la carpeta `servidor/buzon` con permiso para el usuario de Asterisk.
5. En n8n: reenviar los textos del profesional a `POST /secretaria/whatsapp`, sus notas de voz a
   `POST /secretaria/nota-voz?cliente_id=...` (cuerpo = audio), y los eventos `secretaria_*`
   (resumen, resumen_diario, agenda, recordatorio, cita, urgente, directo, minutos, configurada,
   recarga_hecha, timbrazo, que_respondo, emergencia, transferencia, google_conectado, web_leida,
   web_actualizada) a su WhatsApp; una vez al mes `POST /secretaria/web/actualizar`; `secretaria_aviso_whatsapp` al
   número de quien llamó (plantilla de servicio) y `secretaria_devolver_llamada` / `secretaria_timbrazo` a
   la central (Asterisk originate, aún por programar). `secretaria_recarga_pedida` y `secretaria_cambio_plan_pedido` → enlace de pago.
6. `SECRETARIA_NUMERO` (al que llama para configurarla) y `SECRETARIA_APP_URL` (descarga de la app).

## Google Calendar, web del negocio y pasar llamadas en vivo (19-dic)

**Google Calendar** (`google_calendar.py`). El cliente escribe «conectar google» → le llega un enlace
(vale 24 h) → acepta 2 permisos chicos: poner citas en SUS calendarios y ver si una hora está ocupada
(no ve qué tiene anotado). Desde ahí la secretaria no ofrece horas ocupadas en Google y cada cita aparece
al instante («por confirmar» si la consulta; al confirmarla se quita, al rechazarla se borra). Si Google no
responde en 3 s, sigue con su agenda. «desconectar google» lo revoca. El token va cifrado (Fernet).
El calendario .ics de solo lectura sigue igual para pagos, cumpleaños y recordatorios.

**Aprender de la web** (`web_negocio.py`). «aprende de mi web www.minegocio.pe» → lee la portada y hasta 5
páginas del mismo sitio (servicios, precios, horario, contacto…), Gemini Flash-Lite lo resume y le pregunta
«¿Lo guardo?». Con su «sí» entra al prompt. «olvida mi web» lo borra. Una vez al mes n8n llama a
`POST /secretaria/web/actualizar`: si la web cambió, se actualiza y le avisa. Al dar de alta:
`POST /secretaria/web/leer {cliente_id, url}`. Protegido contra SSRF (solo IPs públicas, puertos 80/443).

**Pasar la llamada en vivo con aviso** (`transferencia.py`). La secretaria dice «le comunico», al jefe le
llega un WhatsApp con quién es y para qué, y Asterisk lo llama: al contestar oye «Hola, le habla su
secretaria. Tengo una llamada para usted… Marque 1 para hablar, o 2 y le tomo el mensaje». Con 1 se unen;
con 2, sin tecla, sin contestar o si salta su buzón de voz, quien llamó VUELVE con la secretaria, que toma el
mensaje sin volver a saludar. Por WhatsApp elige cuándo: «pásame las llamadas» (le consulta en vivo cuando
alguien pide hablar con él), «solo pásame a mi familia» (pase directo, lo de siempre) o «no me pases llamadas».
Las emergencias siguen sin pasarse: se avisan.

Para encenderlo: grabar `sonidos/transferencia-hola` («Hola, le habla su secretaria. Tengo una llamada para
usted»), `sonidos/transferencia-marque` («Marque 1 para hablar, o 2 y le tomo el mensaje») y
`sonidos/transferencia-ok` («Entendido, le tomo el mensaje»), mono 8 kHz. Crear `servidor/anuncios/`
(Asterisk la lee). Con Piper instalado en el contenedor, además oye el nombre y el motivo.

## Falta (siguientes PRs)

- Perfil de Google Maps como fuente al dar de alta (la web ya está).
- Endpoint «secretario» (voz de hombre) en pjsip.conf y en el dialplan: el servidor ya abre esa ranura.
- Transcribir los mensajes del buzón (reusar la post-llamada con faster-whisper).
- Botón "Hablar con mi secretaria" / "Configura tu secretaria" en la app y panel web para el profesional.
- Cobro de recargas y cambio de plan (enlace de pago).
- Un número propio por cliente VIP (opcional) si el desvío compartido no basta.

## Asistente mujer u hombre (Héctor 15-dic 23:41)

En la configuración, apenas confirma su nombre, se le pregunta: «¿prefiere que su asistente sea mujer u
hombre?». Cambia la voz (Gemini Live: `SECRETARIA_VOZ_GEMINI` / `SECRETARIA_VOZ_GEMINI_HOMBRE`, por defecto
Aoede / Charon; Piper: `SECRETARIA_VOZ_PIPER` / `SECRETARIA_VOZ_PIPER_HOMBRE`) y los textos («soy el asistente
virtual del…», «su secretario», «yo solo», «mis amigos secretarios virtuales»). Ficha.asistente = "f" | "m".
En llamadas reales la voz se fija al abrir la sesión de Gemini, así que hay ranuras aparte para la voz de
hombre: `SECRETARIO_RANURAS` (usuario SIP «secretario»); ruteo manda `secretario/<cliente>`. **Falta**: el
endpoint «secretario» en Asterisk (PR 6) al encender. El simulador usa una voz masculina del navegador si
la hay (Raúl, Pablo, Jorge…) o la misma voz más grave.

## Recomendaciones (Héctor 15-dic 23:37–23:45)

- «recomendar» por WhatsApp → dos mensajes: el aviso con la PROMESA («si me recomienda, mañana le envío su
  súper beso virtual»; a ella su súper rosa; con secretario, a él un súper abrazo) y, aparte, el mensaje para
  reenviar: texto neutro («mi asistente virtual») + imagen «Recomiéndame» (chico de dibujo con audífonos) +
  enlace corto `/secretaria/r/<código>`.
- El enlace corto es público: su vista previa en WhatsApp muestra la imagen (og:image) y lleva al WhatsApp de
  la empresa con el código; con `SECRETARIA_URL_DESCARGA` (Play Store, cuando exista la app) lleva a la
  descarga con `referrer=ref=<código>`.
- El amigo se registra solo (`/secretaria/nuevo/whatsapp`), sin vendedor. Al día siguiente, a la hora de la
  agenda, le llega a quien recomendó su beso o rosa, solo por texto (no se cobra). Nada de minutos de premio.
- Si la agenda del día tiene algo social (pichanga, cumpleaños, cena…), la agenda sugiere recomendarla.

## Guion de configuración final (Héctor 16-dic 03:58–04:09)

- Guion aprobado: `Guion de configuración de Secretaria VIP (corregido).docx` (carpeta del proyecto).
- `guion.py`: vocabulario por rubro (pacientes/clientes, citas/sesiones/reuniones), pregunta de profesión
  y de especialidad. `recordatorios.py`: 44 recordatorios por bloques (casa, familia, vehículo, negocio,
  salud, bancos), triaje (¿vehículo?, ¿hijos?, ¿independiente?), anuales con mes, «ahora» o «de a pocos»
  (un bloque cada mañana en la agenda; la respuesta por WhatsApp lo anota).
- Emergencias: solo detención, accidente, hospital, ambulancia, falla en obra → timbre + WhatsApp con
  número, nombre y emergencia; nunca se pasa la llamada (`emergencia.alertar`).
- Horario 8 AM–6 PM (`Ficha.horario_atencion`) y vacaciones (`Ficha.vacaciones_hasta`): fuera de horario la
  llamada va al buzón (`ruteo.mensaje_buzon`), que toma el recado y lo agenda; emergencias siguen.
  En el simulador, el campo «Hora de la llamada» elige a qué hora entra.
- `cambios.py`: «cambia la regla de los bancos», «borra el recordatorio del gimnasio», «estoy de vacaciones
  (hasta el 15 de enero)», «ya volví», «cambia mi horario de 9 a 7»; por WhatsApp o por voz.
- Gemini (llamada real): herramientas `elegir_asistente`, `configurar_funcion`, `elegir_trato` con
  especialidad y `anotar_pago` con mes.
- Pendiente en la central: el buzón de verdad debe transcribir el mensaje al colgar (faster-whisper) para
  detectar emergencias y anotar el recado; hoy eso solo está en el simulador.

## Leer fotos de recetas, facturas y citaciones (Héctor 19-dic-2026)

`documentos.py`. El jefe manda por WhatsApp la foto de una receta, una factura o recibo, o una citación, y
ella la anota. Viene **apagada**: se activa en la configuración («Activo la función para leer las fotos de sus
recetas, facturas y citaciones…, ¿está de acuerdo?»), escribiendo «activa leer fotos», o con «sí» cuando
manda una foto y ella se lo ofrece.

- n8n manda **toda** foto del jefe a `POST /secretaria/documento?celular=…` (cuerpo = imagen). Si es una
  captura de Yape sigue el camino de siempre (`/yape/captura` sigue existiendo).
- Ella contesta lo que leyó y «¿Está bien?». Con «sí» se guarda; cualquier otra cosa es una corrección
  («el monto es 150», «vence el 28», «es en Av. Arequipa 123», «todos los meses»). Si falta la dirección de
  una citación o la fecha de un pago, la pide.
  - Factura/recibo → recordatorio un día antes del vencimiento (y «todos los meses» → `pagos_mes`).
  - Citación → «ir» con día, hora y dirección (aviso una hora antes).
  - Receta → nota con los medicamentos y, si trae, el control. Sin consejos médicos.
  - Otra cosa → nota en la agenda de hoy.
- Descuenta 10 s por foto leída.
- Privacidad (Ley 29733, recetas = datos de salud): la foto solo vive en memoria y no se escribe en disco
  ni en los registros (solo «documento leído con X en N s → tipo»); lo que espera el «sí» vive en memoria
  24 h; en el `.ics` una receta sale como «💊 Medicamentos (detalle en su WhatsApp)». Usar la API de Gemini
  **de pago** (la gratuita puede usar los datos para entrenar).

Cómo se lee (`SECRETARIA_LECTOR_FOTOS`):
- `gemini` (por defecto): la foto va directo a Gemini Flash-Lite, igual que la captura de Yape.
- `paddle`: PaddleOCR (Apache 2.0, PP-OCRv5 mobile) saca el texto en el servidor y Gemini solo lo ordena.
  Instalar aparte: `pip install -r requirements-ocr.txt` (~1,3 GB). `SECRETARIA_OCR_HILOS=2`.

Medido el 19-dic con `python -m herramientas.medir_fotos` (15 fotos inventadas, limitado a 2 núcleos):
PaddleOCR tarda ~3 s por foto (1,5 s la primera carga), usa ~1,1 GB de RAM y leyó 45 de 45 datos clave,
incluso con fotos borrosas y chuecas. Ojo: la letra a mano de esas pruebas es de fuentes de computadora,
mucho más clara que la de un médico de verdad. Gemini falta medirlo con la clave real:
`GOOGLE_API_KEY=… taskset -c 0,1 python -m herramientas.medir_fotos --gemini` en la VPS.

## Documentos legales

- Textos en `herramientas/legal_secretaria/`; los datos de la empresa van en `datos.json`. Tras cambiar algo:
  `python3 -m herramientas.armar_legal_secretaria` (escribe `public/`). Si cambia el fondo, suba `version` ahí y
  `VERSION` en `legal.py`. `--abogado CARPETA` los saca los tres en PDF.
- Se ven en `/app/privacidad`, `/app/terminos` y `/app/contrato-encargo.pdf`. Con dominio propio: `SECRETARIA_LEGAL_URL`.
- Nadie se registra ni activa sin aceptar; queda en `aceptaciones` de su ficha (versión, fecha y por dónde).
- Antes de desplegar: `supabase/012_secretaria_legal.sql` y `SECRETARIA_URL_PUBLICA` puesta (sin ella los enlaces salen cortados).
