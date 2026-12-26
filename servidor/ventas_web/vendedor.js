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
  clearInterval(vigilar);
  for (const v of ["entrar", "aprende", "demo", "planes", "vender", "ventas"]) $("v-" + v).hidden = v !== cual;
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
    el("p", { className: "nota" }, `Ganas ${soles(mio.comision_nuevo)} por cada cliente nuevo que pasa sus 7 días de prueba y ${soles(mio.comision_renovacion)} cada vez que renueva.`));
  const elegido = $("plan").value;
  $("plan").replaceChildren(...mio.planes.map(p => el("option", { value: p.clave }, `${p.nombre} · ${soles(p.precio)} al mes`)));
  $("plan").value = elegido || (mio.planes.find(p => p.recomendado) || mio.planes[0]).clave;
  $("p-asistida").textContent = `El primer pago es tu mes más ${soles(mio.asistida)} de activación asistida, una sola vez: te instalamos la app, la activamos contigo y la dejamos funcionando.`;
  precios(mio);
  sumar();
  $("planes").replaceChildren(...tarjetasDePlanes(mio, p => el("button", { "data-ir": "vender", "data-plan": p.clave }, `Quiero ${p.nombre}`)));
  $("ventas").replaceChildren(...(mio.ventas.length ? mio.ventas.map(tarjeta) : [el("p", {}, "Todavía no tienes ventas. Muestra la demo y registra la primera.")]));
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
function comision(v) {
  if (!v.comision_estado) return "";
  const cuando = v.comision_estado === "pagada" ? "ya pagada" : v.comision_estado === "ganada" ? "ganada, por cobrar"
    : v.comision_desde ? `la ganas el ${dia(v.comision_desde)} si no se desafilia` : "la ganas cuando active y pase sus 7 días";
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
  ver("aprende");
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
  ["¿Quién ve el código de activación?", ["El cliente, en su WhatsApp", "Tú, en «Mis ventas»", "Los dos"], 0,
    "Es personal. Que lo escriba el cliente en su app."]];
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

if (sesion) refrescar().then(() => ver("aprende")).catch(() => ver("entrar")); else ver("entrar");
