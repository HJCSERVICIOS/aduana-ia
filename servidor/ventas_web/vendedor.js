"use strict";
const ESTADOS = { por_pagar: "Por pagar", pagada: "Falta activar", activa: "Activa", devolucion: "Por devolver",
  devuelta: "Devuelta", anulada: "Anulada" };

// ---------- utilidades ----------
let sesion = "";
try { sesion = sessionStorage.getItem("aduana-sesion") || ""; } catch { /* sin memoria: pedirá la clave otra vez */ }
function guardarSesion(s) {
  sesion = s;
  try { sessionStorage.setItem("aduana-sesion", s); } catch { /* igual sirve mientras no cierre la página */ }
}

async function central(ruta, cuerpo) {
  let r, datos;
  try {
    r = await fetch(ruta, { method: cuerpo ? "POST" : "GET", body: cuerpo ? JSON.stringify(cuerpo) : undefined,
      headers: { "Content-Type": "application/json", "X-Sesion": sesion } });
    datos = await r.json();
  } catch { throw new Error("No hay conexión con la central. Revisa tu internet."); }
  if (!r.ok) {
    if (r.status === 401 && sesion) { guardarSesion(""); ver("entrar"); }
    throw new Error(typeof datos.detail === "string" ? datos.detail : "Revisa los datos e inténtalo otra vez.");
  }
  return datos;
}
const pedir = window.MUESTRA || central;   // la muestra sin servidor trae sus propias respuestas

function alEnviar(form, hacer) {
  form.addEventListener("submit", async ev => {
    ev.preventDefault();
    const boton = form.querySelector("button"), error = form.querySelector(".error");
    boton.disabled = true; error.textContent = "";
    try { await hacer(); } catch (e) { error.textContent = e.message; }
    boton.disabled = false;
  });
}

// ---------- pantallas ----------
let mio = { planes: [], ventas: [], yape: {}, app: "", asistida: 0 };
let vigilar = 0;
function ver(cual) {
  colgar();
  pararCelular();
  pausarVideos();
  clearInterval(vigilar);
  for (const v of ["entrar", "demo1", "demo2", "planes", "vender", "ventas"]) $("v-" + v).hidden = v !== cual;
  $("menu").hidden = cual === "entrar";
  for (const b of $("menu").children) b.dataset.ir === cual ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current");
  if (cual === "vender") { $("registrar").hidden = false; $("pagar").hidden = true; }
  if (cual === "ventas") refrescar().catch(() => { });
  scrollTo(0, 0);
}
document.addEventListener("click", e => {
  const b = e.target.closest("[data-ir]");
  if (!b) return;
  if (b.dataset.plan) { $("plan").value = b.dataset.plan; sumar(); }
  ver(b.dataset.ir);
});

async function refrescar() {
  mio = await pedir("ventas/mias");
  $("soy").textContent = `${mio.nombre} · código ${mio.codigo}`;
  const c = mio.comisiones;
  $("gano").replaceChildren(el("h2", {}, `Aduana te debe ${soles(c.ganada)}`),
    el("p", {}, `En espera: ${soles(c.espera)}. Ya cobraste: ${soles(c.pagada)}.`),
    el("p", { className: "nota" }, `Ganas ${soles(mio.comision_nuevo)} por cada cliente nuevo que pasa sus 7 días de prueba y ${soles(mio.comision_renovacion)} cada vez que renueva. Se paga el 15 y el 30 de cada mes, si el cliente no canceló.`));
  const elegido = $("plan").value;
  $("plan").replaceChildren(...mio.planes.map(p => el("option", { value: p.clave }, `${p.nombre} · ${soles(p.precio)} al mes`)));
  $("plan").value = elegido || (mio.planes.find(p => p.recomendado) || mio.planes[0]).clave;
  $("p-asistida").textContent = `El primer pago es tu mes más ${soles(mio.asistida)} de activación asistida, una sola vez: te instalamos la app, la activamos contigo y la dejamos funcionando.`;
  pintarPaso();
  precios(mio);
  ponerVideos(mio.videos);
  $("planes-demo").replaceChildren(...tarjetasDePlanes(mio, p => el("button", { "data-ir": "vender", "data-plan": p.clave }, `Quiero ${p.nombre}`)));
  sumar();
  $("planes").replaceChildren(...tarjetasDePlanes(mio, p => el("button", { "data-ir": "vender", "data-plan": p.clave }, `Quiero ${p.nombre}`)));
  $("ventas").replaceChildren(...(mio.ventas.length ? mio.ventas.map(tarjeta) : [el("p", {}, "Todavía no tienes ventas. Muestra la Demo 2 y registra la primera.")]));
}

function sumar() {
  const p = mio.planes.find(x => x.clave === $("plan").value);
  if (p) $("hoy").textContent = `Hoy paga ${soles(p.precio + mio.asistida)}: ${soles(p.precio)} de su primer mes y ${soles(mio.asistida)} de activación asistida. Si se desafilia en los 7 días de prueba, se le devuelve el mes; la activación asistida no. Quien ya la pagó antes solo paga su mes.`;
}
$("plan").onchange = sumar;

function detalle(v) {
  if (v.estado === "por_pagar") return "Aún no se confirma el pago.";
  if (v.estado === "pagada") return "Ya pagó. Le falta activar la app con el código de su WhatsApp.";
  if (v.estado === "devolucion") return `Aduana le va a devolver ${soles(v.devolver)} de su mes.`;
  if (v.estado === "devuelta") return "Ya se le devolvió su mes.";
  if (v.estado !== "activa" || !v.vence) return "";
  const prueba = v.garantia_hasta && new Date(v.garantia_hasta) > new Date();
  return (prueba ? `En prueba hasta el ${dia(v.garantia_hasta)}. ` : "") + `Pagado hasta el ${dia(v.vence)}` + (v.renueva ? "." : ", y no va a renovar.");
}
/** Aduana paga el 15 y el 30 de cada mes (en febrero, el último día): la primera de esas fechas desde `desde`. */
function diaDePago(desde) {
  const [a, m, d] = new Date(Math.max(new Date(desde || 0), Date.now())).toLocaleDateString("en-CA", { timeZone: "America/Lima" }).split("-").map(Number);
  const ultimo = Math.min(30, new Date(Date.UTC(a, m, 0)).getUTCDate());
  const [mes, pago] = d <= 15 ? [m, 15] : d <= ultimo ? [m, ultimo] : [m + 1, 15];
  return dia(new Date(Date.UTC(a, mes - 1, pago, 12)).toISOString());
}
function comision(v) {
  if (!v.comision_estado) return "";
  const cuando = v.comision_estado === "pagada" ? "ya pagada" : v.comision_estado === "ganada" ? `ganada, la cobras el ${diaDePago(v.comision_desde)}`
    : v.comision_desde ? `la ganas el ${dia(v.comision_desde)} y la cobras el ${diaDePago(v.comision_desde)}, si no se desafilia` : "la ganas cuando active y pase sus 7 días";
  return el("p", {}, `Tu comisión: ${soles(v.comision)}, ${cuando}.`);
}
function tarjeta(v) {
  const error = el("p", { className: "error" });
  return el("article", { className: "venta" },
    el("header", {}, el("h3", {}, v.nombre), el("span", { className: "estado " + v.estado }, ESTADOS[v.estado])),
    el("p", {}, `${v.celular} · ${(mio.planes.find(p => p.clave === v.plan) || {}).nombre} · ${soles(v.monto)}`),
    el("p", { className: "nota" }, detalle(v)), comision(v), error,
    v.estado === "por_pagar" ? el("div", { className: "fila" },
      el("button", { className: "segundo", onclick: async () => {
        try { await pedir(`ventas/${v.id}/cancelar`, {}); await refrescar(); } catch (e) { error.textContent = e.message; } } }, "Cancelar"),
      el("button", { onclick: () => { ver("vender"); cobrar(v); } }, "Cobrar")) : "");
}

// ---------- vender ----------
alEnviar($("f-entrar"), async () => {
  const r = await pedir("ventas/entrar", { codigo: $("codigo").value, clave: $("clave").value });
  guardarSesion(r.sesion);
  $("clave").value = "";
  await refrescar();
  ver("demo1");
});
$("b-salir").onclick = () => { guardarSesion(""); ver("entrar"); };

alEnviar($("f-venta"), async () => {
  const { id } = await pedir("ventas", { nombre: $("nombre").value, celular: $("celular").value, plan: $("plan").value, acepta: $("acepta").checked });
  $("f-venta").reset(); sumar();
  await refrescar();
  cobrar(mio.ventas.find(v => v.id === id));
});

function cobrar(v) {
  $("registrar").hidden = true;
  const caja = $("pagar");
  caja.hidden = false;
  clearInterval(vigilar);
  if (v.estado !== "por_pagar") return listo(v);
  const codigo = el("input", { id: "yape3", inputMode: "numeric", maxLength: 3, autocomplete: "off", required: true });
  const form = el("form", {}, el("label", {}, "Código de seguridad que le salió en Yape (3 números)", codigo),
    el("p", { className: "error", role: "alert" }), el("button", {}, "Ya pagó"));
  const espera = el("p", { className: "nota" });
  caja.replaceChildren(el("h1", {}, `${v.nombre} paga`), el("p", { className: "monto" }, soles(v.monto)),
    v.asistida ? el("p", {}, `${soles(v.monto - v.asistida)} de su primer mes y ${soles(v.asistida)} de activación asistida, que se paga una sola vez y no se devuelve.`) : "",
    mio.yape.numero ? el("p", {}, "Por Yape al ", el("b", {}, mio.yape.numero), mio.yape.titular ? `, a nombre de ${mio.yape.titular}` : "", ".")
      : el("p", { className: "error" }, "Falta configurar el Yape de Aduana. No cobres todavía."),
    form, espera, el("p", { className: "nota" }, "El código de activación sale recién cuando el pago llega a la cuenta de Aduana."));
  alEnviar(form, async () => {
    const r = await pedir(`ventas/${v.id}/yape`, { codigo: codigo.value });
    if (r.estado !== "por_pagar") return listo({ ...v, estado: r.estado });
    espera.textContent = "Todavía no vemos el pago en la cuenta. Esta pantalla avisa sola cuando llegue.";
    clearInterval(vigilar);
    vigilar = setInterval(async () => {
      try {
        await refrescar();
        const ahora = mio.ventas.find(x => x.id === v.id);
        if (ahora && ahora.estado !== "por_pagar") listo(ahora);
      } catch { /* se vuelve a intentar en 8 segundos */ }
    }, 8000);
  });
}
function listo(v) {
  clearInterval(vigilar);
  if (v.estado === "activa") {
    $("pagar").replaceChildren(el("h1", {}, "Pago recibido"), el("p", {}, `${v.nombre} ya tenía la app activa: su plan suma 30 días más.`),
      el("button", { "data-ir": "ventas" }, "Ver mis ventas"));
    return;
  }
  $("pagar").replaceChildren(el("h1", {}, "Pago recibido"),
    el("p", {}, `Su código de activación va al WhatsApp ${v.celular}. Ahora toca la activación asistida, hazla con el cliente:`),
    el("ol", { className: "pasos" }, el("li", {}, "Instala la app Aduana IA en su celular."),
      el("li", {}, "Toca «Activar con mi código» y escribe su celular y el código."),
      el("li", {}, "Activa el filtro y el desvío, que la app deja listos."),
      el("li", {}, "Desde ese momento corren sus 7 días de prueba, con una troleada gratis por día.")),
    mio.app ? el("a", { className: "boton", href: mio.app, target: "_blank", rel: "noopener" }, "Enlace para instalar la app") : "",
    el("button", { className: "segundo", "data-ir": "ventas" }, "Ver mis ventas"));
}

// ---------- aprende: cada tema es un <details> con id, y se recuerda en este teléfono cuáles ya vio ----------
function temas(caja, llave) {
  const todas = [...caja.querySelectorAll("details")];
  let vistas = [];
  try { vistas = JSON.parse(localStorage.getItem(llave)) || []; } catch { /* sin memoria: empieza de cero */ }
  const cuenta = el("p", { className: "nota" });
  cuenta.setAttribute("aria-live", "polite");
  caja.prepend(cuenta);
  const pintar = () => {
    for (const d of todas) d.classList.toggle("vista", vistas.includes(d.id));
    const n = todas.filter(d => vistas.includes(d.id)).length;
    cuenta.textContent = n === todas.length ? "Terminaste todos los temas." : `Llevas ${n} de ${todas.length} temas.`;
  };
  todas.forEach((d, i) => {
    const sigue = todas[i + 1];
    d.append(el("button", { className: "segundo", onclick: () => {
      if (!vistas.includes(d.id)) vistas.push(d.id);
      try { localStorage.setItem(llave, JSON.stringify(vistas)); } catch { /* igual sigue */ }
      d.open = false;
      if (sigue) { sigue.open = true; sigue.scrollIntoView({ block: "start" }); }
      pintar();
    } }, sigue ? "Entendido, siguiente" : "Entendido"));
  });
  pintar();
}

temas($("temas"), "aduana-temas-vendedor");
const PREGUNTAS = [
  ["Tu cliente te dice: «¿Y si me llama mi hijo de un número nuevo?»", ["Le va a contestar un abuelito", "Aduana le pregunta quién es; si es algo tuyo, te lo pasa", "Se corta y ya"], 1,
    "A un desconocido Aduana le pregunta primero. Ante la duda toma el mensaje, nunca lo trolea."],
  ["Paga el Básico hoy. ¿Qué paga?", ["Solo el mes", "Nada, los primeros 7 días son gratis", "Su mes más la activación asistida"], 2,
    "El primer pago junta las dos cosas. Desde el segundo mes paga solo su plan."],
  ["Se desafilia al quinto día. ¿Qué se le devuelve?", ["Todo", "Su mes, pero no la activación asistida", "Nada"], 1,
    "Díselo antes de que pague, no después. Así no hay reclamos."],
  ["¿Cuándo ganas tu comisión por un cliente nuevo?", ["Apenas paga", "Cuando pasan 7 días desde que activó y no se desafilió", "A fin de mes"], 1,
    "Por eso te conviene que quede bien activado antes de irte."],
  ["¿Qué días te paga Aduana?", ["Cada lunes", "El 15 y el 30 de cada mes", "El mismo día de la venta"], 1,
    "Cobras por los clientes que pagaron y no han cancelado su suscripción."],
  ["¿Quién ve el código de activación?", ["El cliente, en su WhatsApp", "Tú, en «Mis ventas»", "Los dos"], 0,
    "Es personal. Que lo escriba el cliente en su app."]];
// ---------- demo 1: el guion ----------
// di = lo que se dice tal cual; haz = lo que hace el vendedor; si = qué contestar según lo que diga el cliente.
const GUION = [
  { titulo: "Prepárate", haz: "Antes de acercarte: volumen alto, internet prendido y la Demo 2 abierta una vez para que cargue. Piensa a quién le vas a hablar: un negocio, un vecino, un familiar." },
  { titulo: "Abre la conversación", di: ["Buenas, soy del equipo de Aduana IA. Le robo tres minutos: ¿a usted también lo llaman para cobrarle o venderle cosas?"],
    haz: "Sonríe y espera su respuesta. Casi todos tienen una historia: déjalo contarla.",
    si: [["No tengo tiempo", "Justo por eso. Le muestro una sola llamada, dura un minuto y medio, y me dice si le sirve."],
      ["A mí casi no me llaman", "Qué bueno. ¿Y a sus papás o a su esposa? A los mayores los llaman mucho, y a veces para estafarlos."]] },
  { titulo: "Pregunta y escucha", di: ["¿Cuántas le entran en un día?", "¿Qué estaba haciendo la última vez que lo interrumpieron?", "¿Qué ha hecho para que dejen de llamar?"],
    haz: "Haz una pregunta a la vez. Acuérdate de su respuesta: la vas a usar al cerrar. Todavía no hables del precio." },
  { titulo: "Que vea cuánto pierde", di: ["Si son cinco llamadas al día y cada una le quita dos minutos, son cinco horas al mes contestando a gente que no quiere escuchar."],
    haz: "Usa el número que él te dijo, no el del ejemplo.",
    si: [["Yo los bloqueo", "Bloquea uno y mañana lo llaman de otro número. Aduana atiende también al número nuevo."],
      ["Simplemente no contesto", "¿Y si era un repartidor o un cliente? Aduana pregunta por usted y le pasa lo que sí es suyo."]] },
  { titulo: "Hazlo reír", di: ["Escuche quién le va a contestar al próximo cobrador."],
    haz: "En la Demo 2, busca «Escucha a los abuelitos» y ponle al Sr. Ramírez. No hables encima. Después dale el celular en «Ahora llama tú» para que él haga de cobrador.", ir: "demo2", boton: "Abrir la Demo 2" },
  { titulo: "Muéstrale su celular", di: ["Así va a quedar su celular. Mire: llama su mamá y suena. Llama el cobrador y no se entera."],
    haz: "En la Demo 2, arriba, toca «Ver un día completo». Luego deja que él elija quién lo llama y que abra la app.", ir: "demo2", boton: "Abrir la Demo 2" },
  { titulo: "Dale su argumento", haz: "Usa solo el que le toca a él.",
    si: [["Tiene un negocio", "Cuando está atendiendo, cada llamada de venta le hace esperar a un cliente que sí paga. Aduana contesta esas. Si llama un cliente nuevo, le pregunta qué necesita y se lo pasa."],
      ["Tiene préstamos o tarjetas", "La deuda sigue siendo suya, eso no cambia. Pero no tiene por qué contestar diez veces al día. Usted llama a su banco cuando usted quiera."],
      ["Es para sus papás", "El que quiere estafarlos va a hablar primero con Aduana, no con su mamá. Y a usted le suena siempre, porque está en sus contactos."],
      ["Trabaja concentrado", "En reunión o manejando, su celular solo suena por su gente y por emergencias."]] },
  { titulo: "Di el precio completo", di: ["Cuesta {basico} al mes, menos de un sol al día.", "Hoy paga {hoy}: su primer mes más {asistida} de activación asistida, una sola vez. Yo se la instalo y la dejo funcionando ahora.",
      "La prueba 7 días y cada día le regalamos una troleada, aparte de las de su plan. Si no le gusta, le devolvemos su mes; la activación asistida no se devuelve."],
    haz: "Dilo todo junto y sin pedir disculpas. Lo que no se devuelve se dice antes de cobrar.",
    si: [["Está caro", "¿Cuánto vale una hora de su trabajo? Me dijo que lo llaman todos los días. Esto cuesta menos de un sol al día."],
      ["¿Por qué me cobran la activación?", "Porque me quedo con usted hasta que funcione: instalo la app, activo el desvío con su operador y la probamos juntos."]] },
  { titulo: "Responde sus dudas", haz: "Contesta corto y vuelve a preguntar: «¿Qué más lo haría dudar?».",
    si: [["¿Y si me pierdo algo importante?", "Sus contactos y las emergencias suenan siempre. Al que no conoce, Aduana le pregunta, y ante la duda toma el mensaje."],
      ["¿Es legal? ¿Graban?", "A quien llama se le avisa que la llamada se graba. Está en los términos, que va a leer antes de pagar."],
      ["¿Funciona en iPhone?", "Todavía no, por ahora es solo para Android."],
      ["Lo voy a pensar", "Claro. ¿Qué parte quiere pensar, el precio o si le va a funcionar? Tiene 7 días para comprobarlo en su propio celular."],
      ["Tengo que consultarlo", "Perfecto, le envío la demo a su WhatsApp para que la vean juntos. ¿A qué hora paso mañana?"]] },
  { titulo: "Cierra", di: ["Me dijo que lo interrumpen cuando está ocupado. ¿Se la activo ahora y mañana ya no los escucha?"],
    haz: "Haz la pregunta y quédate callado hasta que conteste. Si pregunta cómo se paga o cuánto demora, ya decidió: pasa a registrar.", ir: "vender", boton: "Registrar al cliente" },
  { titulo: "Déjalo funcionando", di: ["Llámese desde otro teléfono. ¿Ve? No sonó.", "¿Qué dos amigos suyos también se quejan de esas llamadas?"],
    haz: "Actívala con él y pruébala antes de irte. Un cliente que la ve funcionar no se desafilia, y así ganas tu comisión." }];
let paso = 0;
function pintarPaso() {
  const g = GUION[paso], b = mio.planes[0];
  const conPrecio = t => b ? t.replace("{basico}", soles(b.precio)).replace("{hoy}", soles(b.precio + mio.asistida)).replace("{asistida}", soles(mio.asistida)) : t;
  const mover = n => () => { paso += n; pintarPaso(); $("guion").scrollIntoView({ block: "start" }); };
  const avance = el("i", {}); avance.style.width = 100 * (paso + 1) / GUION.length + "%";
  $("guion").replaceChildren(el("article", { className: "venta paso" },
    el("p", { className: "nota" }, `Paso ${paso + 1} de ${GUION.length}`), el("div", { className: "barra" }, avance), el("h2", {}, g.titulo),
    ...(g.di ? [el("h3", {}, "Di esto"), ...g.di.map(t => el("p", { className: "di" }, `«${conPrecio(t)}»`))] : []),
    el("h3", {}, g.di ? "Haz esto" : "Qué hacer"), el("p", {}, g.haz),
    ...(g.si ? [el("h3", {}, g.titulo === "Dale su argumento" ? "Según quién sea" : "Si te dice"), ...g.si.map(([dice, responde]) =>
      el("details", {}, el("summary", {}, dice), el("p", { className: "di" }, `«${responde}»`)))] : []),
    g.ir ? el("button", { "data-ir": g.ir }, g.boton) : "",
    el("div", { className: "fila" }, paso ? el("button", { className: "segundo", onclick: mover(-1) }, "Atrás") : "",
      paso < GUION.length - 1 ? el("button", { className: g.ir ? "segundo" : "", onclick: mover(1) }, "Siguiente") : el("button", { className: "segundo", onclick: mover(-paso) }, "Empezar de nuevo"))));
}
$("cierre-cliente").replaceChildren(el("button", { "data-ir": "vender" }, "Quiero activarla"));
$("examen").replaceChildren(...PREGUNTAS.map(([pregunta, opciones, buena, porque]) => {
  const dice = el("p", {});
  dice.setAttribute("aria-live", "polite");
  const caja = el("div", { className: "opciones una" }, ...opciones.map((o, i) => el("button", { className: "segundo", onclick: e => {
    for (const x of caja.children) x.classList.remove("bien", "mal");
    e.currentTarget.classList.add(i === buena ? "bien" : "mal");
    dice.replaceChildren(el("b", {}, i === buena ? "Correcto. " : "No es esa. "), i === buena ? porque : "Prueba otra vez.");
  } }, o)));
  return el("article", { className: "venta" }, el("h3", {}, pregunta), caja, dice);
}));
$("b-enlace").onclick = async () => {
  const enlace = new URL("demo", location.href).href;
  try { await navigator.clipboard.writeText(enlace); $("enlace").textContent = "Enlace copiado. Pégalo en su WhatsApp."; }
  catch { $("enlace").textContent = enlace; }
};

if (sesion) refrescar().then(() => ver("demo1")).catch(() => ver("entrar")); else ver("entrar");
