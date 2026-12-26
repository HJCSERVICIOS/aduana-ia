"use strict";
// Lo que comparten la página del vendedor (/vendedor) y la del cliente (/demo): llamadas, «¿quién llama?» y precios.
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


// ---------- ¿quién llama? ----------
const QUIEN = [
  ["Mi mamá", "Suena", "Es uno de tus contactos: suena normal, como siempre."],
  ["La policía", "Suena", "Policía, bomberos, SAMU y las demás emergencias siempre suenan, aunque no los tengas guardados."],
  ["Un repartidor", "Aduana pregunta", "No está en tus contactos. No te suena: Aduana le pregunta quién es y qué quiere. Si es algo tuyo te pasa la llamada, y si hay duda toma el mensaje. Nunca lo trolea."],
  ["Un robot", "Aduana corta", "Nadie habla o contesta tarde, como las máquinas que marcan solas. Aduana cuelga y tú ni te enteras."],
  ["Un cobrador", "Los abuelitos", "Lo atienden los abuelitos o se le corta, según las troleadas de tu plan. Tu teléfono no suena."]];
if ($("quien-llama")) {
  const dice = el("p", { className: "que-pasa" }, "Toca a quien llama y mira qué pasa.");
  dice.setAttribute("aria-live", "polite");
  const caja = el("div", { className: "opciones" }, ...QUIEN.map(([nombre, que, detalle]) => {
    const b = el("button", { className: "segundo" }, nombre);
    b.setAttribute("aria-pressed", "false");
    b.onclick = () => {
      for (const x of caja.children) x.setAttribute("aria-pressed", x === b);
      dice.replaceChildren(el("b", {}, que), detalle);
    };
    return b;
  }));
  $("quien-llama").replaceChildren(caja, dice);
}

// Precios en los textos: <b data-s="basico"> (al mes), "hoy-basico" (primer pago), "asistida", "nuevo", "renovacion".
function precios({ planes, asistida, comision_nuevo, comision_renovacion }) {
  const v = { asistida, nuevo: comision_nuevo, diez: comision_nuevo * 10, renovacion: comision_renovacion, "renovacion-diez": comision_renovacion * 10 };
  for (const p of planes) { v[p.clave] = p.precio; v["hoy-" + p.clave] = p.precio + asistida; }
  for (const e of document.querySelectorAll("[data-s]")) if (v[e.dataset.s] !== undefined) e.textContent = soles(v[e.dataset.s]);
}
function tarjetasDePlanes({ planes, asistida }, boton) {
  return planes.map(p => el("article", { className: p.recomendado ? "plan si" : "plan" },
    el("h2", {}, p.nombre + (p.recomendado ? ", el recomendado" : "")),
    el("p", { className: "precio" }, soles(p.precio), el("small", {}, " al mes")),
    el("p", {}, `Hoy pagas ${soles(p.precio + asistida)} con la activación asistida.`),
    el("ul", {}, el("li", {}, "Bloqueo de llamadas molestas"), el("li", {}, `${p.troleadas} troleadas en vivo al mes`),
      p.audios ? el("li", {}, `${p.audios} audios de tus troleadas por WhatsApp`) : "",
      p.elige ? el("li", {}, "Tú eliges a quién trolear") : ""),
    boton ? boton(p) : ""));
}
