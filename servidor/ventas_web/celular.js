"use strict";
// El celular de ejemplo de la demo 2. Copia los textos de la app de verdad (Planes.resumen, Ajustes.registro y
// activity_main.xml): si cambian allá, cambiarlos aquí. No mostrar nada que la app todavía no haga.
const fechaCorta = dias => new Date(Date.now() + dias * 864e5).toLocaleDateString("es-PE", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: "America/Lima" });
const ADUANA = "014567890";
const vida = { quedan: 10, regalo: true, registro: [], bloqueados: ["900555066"], activo: true, sonaron: 0, entraron: 0 };
let turnoCelular = 0;

const CASOS = [
  { id: "mama", boton: "Mi mamá", hora: "09:10", numero: "987000111", nombre: "Mamá", va: "PASA",
    pasa: ["Suena normal", "Es uno de tus contactos. Aduana no se mete."] },
  { id: "robot", boton: "Un robot", hora: "10:25", numero: "900555022", va: "A_LA_ADUANA",
    charla: [["", "¿Aló?"], ["Quien llama", "(nadie habla)"]],
    pasa: ["Aduana cortó", "Era una máquina que marca sola. Tu celular ni sonó."] },
  { id: "repartidor", boton: "Un repartidor", hora: "12:40", numero: "900555080", va: "A_LA_ADUANA", transfiere: true,
    charla: [["", "¿Quién habla y qué necesita?"], ["Repartidor", "Traigo un paquete para usted, estoy en la puerta."], ["", "Un momento, le paso la llamada."]],
    pasa: ["Te la pasó", "No estaba en tus contactos. Aduana le preguntó, vio que era algo tuyo y te pasó la llamada."] },
  { id: "bloqueado", boton: "Uno que bloqueaste", hora: "15:05", numero: "900555066", va: "BLOQUEADA",
    pasa: ["Cortada", "Está en tus números bloqueados. No suena ni llega a la central."] },
  { id: "cobrador", boton: "Un cobrador", hora: "16:15", numero: "900555091", va: "A_LA_ADUANA", troleada: true,
    charla: [["Cobrador", "Buenas tardes, llamo por su deuda pendiente."], SALUDOS[0], ["Cobrador", "¡Señor, su deuda! ¿Cuándo va a pagar?"], LOCURAS[4],
      ["Cobrador", "¿Una paloma? ¡No me tome el pelo!"], CHISTES[3][0], CHISTES[3][1], ["Cobrador", "¡Olvídelo!"]],
    pasa: ["Los abuelitos lo atendieron", "Colgó solo y tu celular no sonó. Usaste una troleada."] },
  { id: "policia", boton: "La policía", hora: "18:30", numero: "105", nombre: "105", va: "PASA",
    pasa: ["Suena siempre", "Las emergencias pasan aunque no las tengas guardadas."] }];
const VA = { PASA: "✅ pasó", A_LA_ADUANA: "🛃 a la Aduana", BLOQUEADA: "⛔ bloqueada" };

function pantalla(clase, ...cosas) { $("celu-pantalla").className = clase; $("celu-pantalla").replaceChildren(...cosas); $("celu-pantalla").scrollTop = 0; }
function tranquilo(hora = "08:00", abajo = "Todo tranquilo") {
  pantalla("quieta", el("div", { className: "hora" }, hora), el("p", {}, abajo));
}
function suena(nombre, detalle, seguir) {
  vida.sonaron++;
  const listo = () => { navigator.vibrate?.(0); seguir(); };
  navigator.vibrate?.([300, 200, 300]);
  pantalla("sonando", el("p", {}, "Llamada entrante"), el("div", { className: "hora" }, nombre), el("p", {}, detalle),
    el("div", { className: "fila" }, el("button", { onclick: listo }, "Colgar"), el("button", { className: "contestar", onclick: listo }, "Contestar")));
}
function resumenDelPlan() {
  if (!vida.activo) return ["Te desafiliaste. Te vamos a devolver S/ 19,90."];
  return [`Básico · hasta el ${fechaCorta(37)}`, `Te quedan ${vida.quedan} de 10 troleadas este mes`,
    vida.regalo ? "Y hoy tienes 1 troleada gratis" : "Tu troleada gratis de hoy ya se usó", `Prueba con devolución hasta el ${fechaCorta(7)}`];
}
function abrirApp() {
  pararCelular();
  const numero = el("input", { inputMode: "numeric", maxLength: 12, placeholder: "Ej. 900555022", autocomplete: "off" });
  numero.setAttribute("aria-label", "Número para bloquear");
  const lineas = l => l.map(t => el("p", {}, t));
  pantalla("app", el("h2", {}, "Aduana IA"), el("p", { className: "nota" }, "Tus llamadas pasan por aduana. Los molestosos, por el pirata."),
    el("h3", {}, "Mi plan"), ...lineas(resumenDelPlan()),
    vida.activo ? el("button", { className: "segundo", onclick: salir }, "Desafiliarme") : el("button", { className: "segundo", onclick: () => { vida.activo = true; abrirApp(); } }, "Volver al ejemplo"),
    el("h3", {}, "1. Activar el filtro"), ...lineas(["✅ Filtro de llamadas activo", "✅ Acceso a contactos", vida.activo ? "✅ Número de la Aduana" : "⚠️ Número de la Aduana"]),
    el("h3", {}, "Números bloqueados"), el("p", {}, vida.bloqueados.join(", ")),
    el("form", { onsubmit: e => {
      e.preventDefault();
      const n = numero.value.replace(/\D/g, "");
      if (n.length >= 6 && !vida.bloqueados.includes(n)) vida.bloqueados.push(n);
      abrirApp();
    } }, numero, el("button", { className: "segundo" }, "Bloquear")),
    el("h3", {}, "Últimas llamadas filtradas"), ...lineas(vida.registro.length ? vida.registro : ["Todavía no hay llamadas filtradas."]));
  contar("La app por dentro", "Baja con el dedo: ves tu plan, tus bloqueados y qué hizo Aduana con cada llamada.");
}
function salir() {
  pantalla("app", el("h2", {}, "¿Desafiliarte de Aduana?"),
    el("p", {}, `Estás en tus 7 días de prueba (hasta el ${fechaCorta(7)}). Aduana se apaga ahora y te devolvemos el mes que pagaste. La activación asistida no se devuelve.`),
    el("button", { onclick: abrirApp }, "Me quedo"), el("button", { className: "segundo", onclick: () => { vida.activo = false; abrirApp(); } }, "Desafiliarme"));
}
function contar(titulo, texto) { $("pasa").replaceChildren(el("b", {}, titulo), texto); }

/** Detiene lo que esté pasando en el celular de ejemplo. */
function pararCelular() {
  turnoCelular++;
  tranquilo();
}
const anotar = (c, numero, va) => vida.registro.unshift(`${new Date().toLocaleDateString("es-PE", { day: "2-digit", month: "2-digit", timeZone: "America/Lima" })} ${c.hora}  ${numero}  ${VA[va]}`);

async function llega(c, solo) {
  colgar();
  pausarVideos();
  const yo = solo ?? ++turnoCelular, sigo = () => yo === turnoCelular;
  vida.activo = true;
  const bloqueada = vida.bloqueados.includes(c.numero), va = bloqueada ? "BLOQUEADA" : c.va;
  vida.entraron++;
  tranquilo(c.hora, "Entra una llamada…");
  contar("Entra una llamada", c.nombre ? `Es ${c.nombre}.` : `Es el ${c.numero}. No está en tus contactos.`);
  await pausa(1100);
  if (!sigo()) return;
  anotar(c, c.numero, va);
  const contesta = (nombre, detalle) => new Promise(ya => {
    suena(nombre, detalle, ya);
    if (solo) setTimeout(ya, 2600);          // en «un día completo» nadie tiene que tocar nada
  });
  if (va === "PASA") {
    contar(...c.pasa);
    await contesta(c.nombre, c.numero);
  } else if (va === "BLOQUEADA") {
    tranquilo(c.hora, "Tu celular no sonó");
    contar("Cortada", "Está en tus números bloqueados. No suena ni llega a la central.");
  } else {
    const hilo = el("div", { className: "hilo" });
    tranquilo(c.hora, "Tu celular no suena");
    $("celu-pantalla").append(el("div", { className: "central" }, el("b", {}, "Mientras tanto, en la central de Aduana"), hilo));
    contar("Aduana contestó por ti", "Tú no escuchas esto. Aquí lo ves para que sepas qué pasa.");
    for (const linea of c.charla) {
      const grabado = linea.length === 3, [quien, texto] = grabado ? [NOMBRES[linea[1]], linea[2]] : [linea[0] || "Aduana", linea[1]];
      hilo.append(el("p", { className: grabado || !linea[0] ? "abuelo" : "" }, el("b", {}, quien), texto));
      while (hilo.children.length > 3) hilo.firstChild.remove();
      if (grabado) await new Promise(ya => {
        audio.src = AUDIO + linea[0] + ".mp3"; audio.onended = audio.onerror = ya; audio.play().catch(() => setTimeout(ya, 2500));
        const mira = setInterval(() => { if (!sigo()) { clearInterval(mira); audio.pause(); ya(); } else if (audio.ended) clearInterval(mira); }, 200);
      }); else await pausa(1700);
      if (!sigo()) return;
    }
    if (c.troleada) vida.regalo ? vida.regalo = false : vida.quedan = Math.max(0, vida.quedan - 1);
    if (c.transfiere) {
      anotar(c, ADUANA, "PASA");
      contar(...c.pasa);
      await contesta("Aduana IA", "Te pasa la llamada");
    } else contar(...c.pasa);
  }
  if (!sigo()) return;
  tranquilo(c.hora, va === "PASA" || c.transfiere ? "Llamada terminada" : "Tu celular no sonó");
}

$("celu").append(el("div", { id: "celu-pantalla" }), el("div", { className: "fila" },
  el("button", { className: "segundo", onclick: () => { pararCelular(); audio.pause(); tranquilo(); } }, "Inicio"),
  el("button", { onclick: () => { colgar(); abrirApp(); } }, "Abrir Aduana IA")));
$("que-llame").append(...CASOS.map(c => el("button", { className: "segundo", onclick: () => {
  $("celu").scrollIntoView({ block: "center", behavior: "smooth" });
  llega(c);
} }, c.boton)));
$("b-dia").onclick = async () => {
  colgar();
  pausarVideos();
  const yo = ++turnoCelular;
  Object.assign(vida, { registro: [], sonaron: 0, entraron: 0, quedan: 10, regalo: true, activo: true });
  $("celu").scrollIntoView({ block: "center", behavior: "smooth" });
  for (const c of CASOS) {
    await llega(c, yo);
    if (yo !== turnoCelular) return;
    await pausa(1800);
    if (yo !== turnoCelular) return;
  }
  const { entraron, sonaron } = vida;
  abrirApp();
  contar("Así fue tu día", `Entraron ${entraron} llamadas y tu celular sonó ${sonaron} veces, solo por lo que te importaba.`);
};
tranquilo();
contar("Toca «Ver un día completo»", "O elige abajo quién te llama.");
