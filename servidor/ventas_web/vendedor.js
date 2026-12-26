"use strict";
const $ = id => document.getElementById(id);
const AUDIO = "vendedor/audio/";

// Subtítulos: segundo en que empieza, quién habla ("" = quien llama, T = Teófilo, V = Vieja) y qué dice.
const LLAMADAS = [
  { archivo: "llamada-cobrador", nombre: "Sr. Ramírez", motivo: "Cobranza de un préstamo", textos: [
    [8.3, "", "Buenas tardes, le hablo por encargo de la financiera. ¿Me comunico con la señora?"],
    [15, "V", "¿Aló? ¿Quién habla? Mi audífono se quedó sin batería."],
    [18.7, "", "Señora, la llamo por la deuda de su préstamo."],
    [22.6, "", "Ya tiene 90 días de atraso. Pero la deudora tiene 28 años y usted parece de 90."],
    [29.3, "V", "¿Deuda? Hijito, yo solo le debo a Diosito, y Él no me llama."],
    [35.1, "", "¡Señora, esto es serio! Si no paga, su caso pasará a cobranza judicial."],
    [40.4, "T", "Proceda, proceda. Aquí la Vieja ya procedió con el lonche."],
    [44.8, "", "Y ese abuelo que habla, seguro es el papá de la deudora. ¡Deme una fecha de pago!"],
    [50.6, "T", "¿Me puede llamar ayer? Hoy estoy ocupado viendo mi novela."],
    [54.9, "", "¡No me cambie de tema, abuelo! ¡A mí no me venga con chistes! ¡La deuda!"],
    [60.1, "T", "¿Sabe qué le dijo el lápiz al borrador?"],
    [62.4, "", "¡Y no me importa!"],
    [64.1, "T", "Todo lo que yo hago, tú lo deshaces."],
    [66.9, "", "¡Esto es el colmo! ¡Ya tiene 90 días de atraso! ¡Noventa!"],
    [72.3, "V", "¿Sabe por qué el gallo canta con los ojos cerrados?"],
    [75.4, "", "¡No sé y no me importa!"],
    [77.7, "V", "Porque se sabe la canción de memoria."],
    [80.4, "", "¡Señora, no me tome el pelo! ¡Si no paga hoy, su caso pasa a cobranza judicial!"],
    [86.6, "V", "¿Sabe cuál es el colmo de un reloj?"],
    [89, "", "¡Ni idea!"],
    [90.3, "V", "Que nadie le dé la hora."],
    [91.6, "", "¡Viejos locos!"]] },
  { archivo: "llamada-planes", nombre: "Karen", motivo: "Venta de internet", textos: [
    [8.3, "", "Buenos días, le saluda Karen, por encargo de la empresa de telefonía. ¿Me comunico con el señor?"],
    [14.4, "T", "¿Aló? ¿Aló? Hable fuerte, que no le escucho."],
    [18.6, "", "Señor, estamos en campaña: le ofrecemos internet con el doble de velocidad al mismo precio que paga hoy."],
    [26, "T", "¿Doble velocidad? Señorita, yo camino con bastón, ¿para qué quiero ir más rápido?"],
    [31.8, "", "No, señor, la velocidad es del internet de su casa."],
    [35.5, "V", "¡Viejo, dice que la casa se va a ir más rápido! ¿A dónde se va?"],
    [40, "", "Señora, la casa no se mueve. Es el internet: sus videos y sus novelas ya no se van a congelar."],
    [46.4, "T", "Ah, ya. Entonces mándemelo por paloma, que el cartero ya no viene."],
    [51, "", "Mire, la instalación es gratis y el técnico puede ir mañana mismo."],
    [55.4, "T", "El sillón se fue a dar una vuelta con la paloma y todavía no regresa. Y tiene mi bastón."],
    [61.8, "", "¿Y eso qué tiene que ver con la campaña de internet? Si se cambia hoy, la instalación es gratis."],
    [68.9, "V", "¿Sabe qué le dijo la luna al sol?"],
    [71.4, "", "¡No me importa!"],
    [73, "V", "Tan grande y no te dejan salir de noche."],
    [76.6, "", "Qué gracioso, pero le hablo en serio."],
    [79.6, "V", "¿Sabe por qué los pájaros vuelan al sur?"],
    [82.5, "", "No sé, y no quiero saberlo."],
    [85, "V", "Porque caminando es muy lejos."],
    [87.5, "", "Bueno, abuelos, los vuelvo a llamar mañana con la promoción. ¡Que tengan buen día!"]] },
  { archivo: "llamada-seguros", nombre: "Milagros", motivo: "Venta de seguros", textos: [
    [8.3, "", "Buenas tardes, le saluda Milagros, por encargo de la compañía de seguros. ¿Me comunico con la señora?"],
    [16, "V", "¿Aló? ¿Con quién deseaba hablar?"],
    [18, "", "Señora, la llamo para ofrecerle un seguro de vida familiar, con cobertura total y sin examen médico."],
    [24.9, "V", "¿Cubre la salud de mi loro? Porque es el que más habla en esta casa y sufre de la garganta."],
    [31.4, "", "Señora, el seguro es solo para personas, pero cubre a toda la familia."],
    [35.9, "T", "Entonces no nos sirve. Aquí el loro es el jefe."],
    [39.6, "", "Señor, cuesta menos que un menú al día."],
    [42.1, "V", "Dice el loro que no estamos interesados."],
    [45.4, "", "Escuche mi promoción, por favor: si se afilia hoy, queda protegida desde mañana."],
    [50.8, "T", "Hable despacito, que mis lentes no oyen bien y mis ojos no respiran tan rápido."],
    [56.2, "", "¿Cómo dice? Es un seguro sin examen médico, así de fácil."],
    [60.9, "V", "¿Sabe qué le dijo una pared a otra pared?"],
    [63.9, "", "¿Qué le dijo?"],
    [65.2, "V", "Nos vemos en la esquina."],
    [66.7, "", "Ay, no le entiendo. ¿Le parece si lo afiliamos hoy y queda protegido desde mañana?"],
    [73.2, "T", "¿Sabe por qué el tomate no toma café?"],
    [76.2, "", "Mmm… no sé, ni idea. ¿Por qué?"],
    [79.2, "T", "Porque toma-te."],
    [80.7, "V", "¿Sabe cuál es el colmo de un bombero?"],
    [83.2, "", "¿Cuál?"],
    [84.2, "V", "Que su esposa le eche leña al fuego."],
    [86.7, "", "Bueno, le dejo mi número. Cuídense mucho."]] },
];

// «Ahora llama tú»: los audios de los abuelitos, sueltos.
const SALUDOS = [
  ["p01", "T", "¿Aló?… ¿aló?… ¿ALÓ? Hable fuerte, que no le escucho."],
  ["p02", "V", "¿Aló? ¿Quién habla? Uy, mi audífono se quedó sin batería… ¡No oigo bien!"],
  ["p05", "T", "Aló, ¿Jorgito? ¿Eres tú, Jorgito?"]];
const LOCURAS = [
  ["f03", "T", "¡Por fin llama! Diosito me dijo que hoy me regalaban un avión supersónico. ¿Es usted?"],
  ["f10", "V", "¿Cuánto cuesta en papas? Plata no hay, pero papas tengo bastantes."],
  ["f20", "V", "Tengo que consultarle a mi gallina, ella maneja la plata de la casa."],
  ["f25", "T", "¿Me puede llamar ayer? Hoy estoy ocupado."],
  ["f27", "T", "Ya pagué, le mandé la plata con una paloma, debe estar llegando."],
  ["f34", "V", "¿Su oficina queda antes o después del arcoíris?"]];
const CHISTES = [
  [["j05a", "V", "¿Sabe qué le dijo el cero al ocho?"], ["j05b", "V", "¡Qué bonito cinturón!"]],
  [["j31a", "V", "¿Sabe qué le dijo la luna al sol?"], ["j31b", "V", "Tan grande y no te dejan salir de noche."]],
  [["j34a", "T", "¿Sabe qué le dijo la cuchara a la gelatina?"], ["j34b", "T", "¿Por qué tiemblas, cobarde?"]],
  [["j36a", "T", "¿Sabe cuál es el colmo de un cobrador?"], ["j36b", "T", "Que le deban hasta el saludo."]]];
const RISA = ["risa-final", "D", "¡Jajajá! ¡Jejejé!"];
const QUE_DECIR = ["Di: «Buenas tardes, le llamo del banco por una tarjeta de crédito».", "Insiste con tu oferta.",
  "Contéstale.", "Pídele una fecha de pago.", "Contéstale.", "Reclámale."];
const SILENCIO_MS = 1500, ESPERA_MS = 7000, TURNO_MAX_MS = 15000;   // el máximo es para tiendas con mucho ruido

const NOMBRES = { T: "Don Teófilo", V: "Doña Vieja", D: "Los dos" };
const ESTADOS = { por_pagar: "Por pagar", pagada: "Falta activar", activa: "Activa", devolucion: "Por devolver",
  devuelta: "Devuelta", anulada: "Anulada" };

// ---------- utilidades ----------
function el(tipo, datos = {}, ...hijos) {
  const e = document.createElement(tipo);
  for (const [k, v] of Object.entries(datos)) k in e ? e[k] = v : e.setAttribute(k, v);
  e.append(...hijos.filter(h => h !== null && h !== undefined && h !== ""));
  return e;
}
const reloj = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const soles = n => "S/ " + Number(n).toFixed(2).replace(".", ",");
const dia = iso => iso ? new Date(iso).toLocaleDateString("es-PE", { day: "numeric", month: "long", timeZone: "America/Lima" }) : "";
const azar = lista => [...lista].map(x => [Math.random(), x]).sort((a, b) => a[0] - b[0]).map(x => x[1]);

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
  for (const v of ["entrar", "demo", "planes", "vender", "ventas"]) $("v-" + v).hidden = v !== cual;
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
  const basico = mio.planes[0], cuesta = soles(mio.asistida);
  $("p-asistida").textContent = `El primer pago es tu mes más ${cuesta} de activación asistida, una sola vez: te instalamos la app, la activamos contigo y la dejamos funcionando.`;
  $("g-cierre").textContent = `«Cuesta ${soles(basico.precio)} al mes. Hoy paga ${soles(basico.precio + mio.asistida)}: su primer mes más ${cuesta} de activación asistida, una sola vez. La prueba 7 días y cada día le regalamos una troleada, aparte de las de su plan. Si no le gusta, le devolvemos los ${soles(basico.precio)} de su mes; la activación asistida no se devuelve. ¿Se la activo ahora?»`;
  sumar();
  $("planes").replaceChildren(...mio.planes.map(p => el("article", { className: p.recomendado ? "plan si" : "plan" },
    el("h2", {}, p.nombre + (p.recomendado ? ", el recomendado" : "")),
    el("p", { className: "precio" }, soles(p.precio), el("small", {}, " al mes")),
    el("p", {}, `Hoy pagas ${soles(p.precio + mio.asistida)} con la activación asistida.`),
    el("ul", {}, el("li", {}, "Bloqueo de llamadas molestas"), el("li", {}, `${p.troleadas} troleadas en vivo al mes`),
      p.audios ? el("li", {}, `${p.audios} audios de tus troleadas por WhatsApp`) : "",
      p.elige ? el("li", {}, "Tú eliges a quién trolear") : ""),
    el("button", { "data-ir": "vender", "data-plan": p.clave }, `Quiero ${p.nombre}`))));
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
  ver("demo");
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

// ---------- demo ----------
const audio = new Audio();
let turnoActual = 0;          // cambia al colgar: lo que siga corriendo de la llamada anterior se detiene
let microfono = null, contexto = null, medidor = null, nivelAhora = 0;

$("llamadas").replaceChildren(...LLAMADAS.map(l => {
  const b = el("button", { onclick: () => escuchar(l) }, el("span", {}, l.nombre, el("small", {}, l.motivo)));
  b.insertAdjacentHTML("beforeend", '<svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="20" fill="#c81f2f"/><path d="M15 11v18l15-9z" fill="#fff"/></svg>');
  return b;
}));

function decir(quien, texto, otro = "Tú") {
  $("charla").append(el("p", { className: quien ? "abuelo" : "" }, el("b", {}, NOMBRES[quien] || otro), texto));
  while ($("charla").children.length > 5) $("charla").firstChild.remove();
}
function descolgar(titulo) {
  $("elegir").hidden = true; $("en-llamada").hidden = false;
  $("quien").textContent = titulo;
  $("charla").replaceChildren();
  $("avance").style.width = "0";
  $("reloj").textContent = $("perdio").textContent = "0:00";
  $("turno").hidden = $("b-ya").hidden = true;
  $("b-pausa").textContent = "Pausar";
  scrollTo(0, 0);
  return ++turnoActual;
}
function colgar() {
  turnoActual++;
  audio.pause();
  audio.ontimeupdate = audio.onended = audio.onerror = null;
  if (microfono) microfono.getTracks().forEach(t => t.stop());
  if (contexto) contexto.close();
  clearInterval(medidor);
  microfono = contexto = null; nivelAhora = 0;
  $("elegir").hidden = false; $("en-llamada").hidden = true;
}
$("b-colgar").onclick = colgar;
$("b-pausa").onclick = () => {
  if (audio.paused) audio.play(); else audio.pause();
  $("b-pausa").textContent = audio.paused ? "Seguir" : "Pausar";
};
function terminar(texto) {
  $("turno").hidden = false; $("nivel").hidden = true; $("turno-texto").textContent = texto;
  $("b-pausa").hidden = true; $("b-colgar").textContent = "Volver a la demo";
}
function botones(pausa) { $("b-pausa").hidden = !pausa; $("b-colgar").textContent = "Colgar"; $("nivel").hidden = false; }

function escuchar(l) {
  descolgar(l.nombre); botones(true);
  let sigue = 0;
  audio.src = AUDIO + l.archivo + ".mp3";
  audio.ontimeupdate = () => {
    const t = audio.currentTime;
    while (sigue < l.textos.length && t >= l.textos[sigue][0]) decir(l.textos[sigue][1], l.textos[sigue++][2], l.nombre);
    $("reloj").textContent = $("perdio").textContent = reloj(t);
    if (audio.duration) $("avance").style.width = 100 * t / audio.duration + "%";
  };
  audio.onended = () => { audio.ontimeupdate = null; terminar(`${l.nombre} perdió ${reloj(audio.duration)} y tu teléfono ni sonó.`); };
  audio.onerror = () => terminar("No se pudo cargar el audio. Revisa tu internet.");
  audio.play().catch(() => { $("b-pausa").textContent = "Seguir"; });
}

// El cliente habla y los abuelitos responden cuando se calla (o cuando toca el botón, si no hay micrófono).
async function abrirMicrofono(mio_) {
  try {
    const m = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    if (mio_ !== turnoActual) { m.getTracks().forEach(t => t.stop()); return false; }
    microfono = m;
    contexto = new AudioContext();
    await contexto.resume();
    const oido = contexto.createAnalyser(), muestras = new Float32Array(oido.fftSize);
    contexto.createMediaStreamSource(m).connect(oido);
    medidor = setInterval(() => {
      oido.getFloatTimeDomainData(muestras);
      nivelAhora = Math.sqrt(muestras.reduce((s, x) => s + x * x, 0) / muestras.length);
      $("nivel").firstElementChild.style.width = Math.min(100, nivelAhora * 600) + "%";
    }, 60);
    return true;
  } catch { return false; }
}
const pausa = ms => new Promise(r => setTimeout(r, ms));
function sonar([archivo, quien, texto]) {
  decir(quien, texto);
  return new Promise((bien, mal) => {
    audio.src = AUDIO + archivo + ".mp3";
    audio.onended = bien;
    audio.onerror = () => mal(new Error("audio"));
    audio.play().catch(mal);
  });
}
async function esperarTurno(mio_, conMicrofono, pista) {
  $("turno").hidden = false; $("nivel").hidden = !conMicrofono;
  $("turno-texto").textContent = "Te toca. " + pista;
  $("b-ya").hidden = false;
  let listo_ = false, hablo = false, ruido = 1, ultima = 0;
  $("b-ya").onclick = () => { listo_ = true; };
  const inicio = performance.now();
  while (!listo_ && mio_ === turnoActual) {
    await pausa(60);
    if (!conMicrofono) continue;
    const t = performance.now();
    ruido = Math.min(ruido * 1.01, Math.max(nivelAhora, 0.002));      // ruido de fondo del lugar
    if (nivelAhora > Math.max(0.015, ruido * 3)) { hablo = true; ultima = t; }
    if (t - inicio > TURNO_MAX_MS || (hablo ? t - ultima > SILENCIO_MS : t - inicio > ESPERA_MS)) break;
  }
  $("b-ya").hidden = $("turno").hidden = true;
}
$("b-tu").onclick = async () => {
  const yo = descolgar("Tú llamas a los abuelitos"); botones(false);
  const [l1, l2] = azar(LOCURAS), [c1, c2] = azar(CHISTES);
  const guion = [azar(SALUDOS)[0], l1, c1[0], c1[1], l2, c2[0], c2[1]];
  const conMicrofono = await abrirMicrofono(yo);
  if (yo !== turnoActual) return;
  const inicio = performance.now();
  const cuenta = setInterval(() => {
    if (yo !== turnoActual) return clearInterval(cuenta);
    $("reloj").textContent = $("perdio").textContent = reloj((performance.now() - inicio) / 1000);
  }, 250);
  try {
    for (let i = 0; i < guion.length; i++) {
      await sonar(guion[i]);
      if (yo !== turnoActual) return;
      $("avance").style.width = 100 * (i + 1) / (guion.length + 1) + "%";
      await esperarTurno(yo, conMicrofono, QUE_DECIR[i] || "Contéstale.");
      if (yo !== turnoActual) return;
    }
    await sonar(RISA);
    if (yo !== turnoActual) return;
    $("avance").style.width = "100%";
    terminar("Y ahí cuelgan. Imagina a un cobrador que cree que son personas de verdad.");
  } catch {
    if (yo === turnoActual) terminar("No se pudo cargar el audio. Revisa tu internet.");
  } finally { clearInterval(cuenta); }
};

if (sesion) refrescar().then(() => ver("demo")).catch(() => ver("entrar")); else ver("entrar");
