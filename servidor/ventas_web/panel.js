"use strict";
// La clave vive solo en esta pestaña: al cerrarla hay que escribirla otra vez.
const $ = id => document.getElementById(id);
let llave = "";
const ESTADOS = { por_pagar: "Por pagar", pagada: "Falta activar", activa: "Activa", devolucion: "Por devolver", devuelta: "Devuelta", anulada: "Anulada" };
const PRIMERO = ["devolucion", "por_pagar", "pagada", "activa", "devuelta", "anulada"];
const soles = n => "S/ " + Number(n).toFixed(2).replace(".", ",");
const dia = iso => iso ? new Date(iso).toLocaleDateString("es-PE", { day: "numeric", month: "short", timeZone: "America/Lima" }) : "";

function el(tipo, datos = {}, ...hijos) {
  const e = document.createElement(tipo);
  for (const [k, v] of Object.entries(datos)) k in e ? e[k] = v : e.setAttribute(k, v);
  e.append(...hijos.filter(h => h !== null && h !== undefined && h !== ""));
  return e;
}
async function pedir(ruta, cuerpo) {
  const r = await fetch(ruta, { method: cuerpo ? "POST" : "GET", body: cuerpo ? JSON.stringify(cuerpo) : undefined,
    headers: { "Content-Type": "application/json", "X-Token-Planes": llave } });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `La central respondió ${r.status}.`);
  return d;
}
async function hacer(ruta, cuerpo) {
  $("error").textContent = "";
  try {
    const r = await pedir(ruta, cuerpo);
    $("codigo").hidden = !r.codigo || !ruta.startsWith("ventas/") || ruta.endsWith("vendedores");
    $("codigo").replaceChildren(el("p", {}, "Código de activación. También va al WhatsApp del cliente:"), el("p", { className: "codigo" }, r.codigo || ""));
    await pintar();
  } catch (e) { $("error").textContent = e.message; }
  scrollTo(0, 0);
}
const pide = (texto, boton, enviar) => {
  const campo = el("input", { autocomplete: "off", required: true, minLength: 6 });
  return el("form", { onsubmit: e => { e.preventDefault(); enviar(campo.value); } }, el("label", {}, texto, campo), el("button", {}, boton));
};
function venta(v) {
  const fechas = [["Registrada", v.creada], ["pagada", v.pagada_en], ["activada", v.activada_en], ["prueba hasta", v.garantia_hasta],
    ["vence", v.vence], ["cerrada", v.cerrada_en]].filter(x => x[1]).map(x => `${x[0]} ${dia(x[1])}`).join(", ");
  return el("article", { className: "venta" },
    el("header", {}, el("h3", {}, v.nombre), el("span", { className: "estado " + v.estado }, ESTADOS[v.estado])),
    el("p", {}, `${v.celular} · ${v.plan} · ${soles(v.monto)}${v.asistida ? ` (incluye ${soles(v.asistida)} de activación asistida)` : ""} · vendió ${v.vendedor}`),
    el("p", { className: "nota" }, fechas + (v.operacion ? `. Operación ${v.operacion}` : "") + (v.codigo_yape ? `. Código Yape ${v.codigo_yape}` : "") + (v.renueva === false ? ". No renueva" : "")),
    v.estado === "por_pagar" ? pide(`N.º de operación del Yape de ${soles(v.monto)}`, "Confirmar pago y crear código", x => hacer(`ventas/${v.id}/pago`, { operacion: x, monto: v.monto })) : "",
    v.estado === "devolucion" ? pide("N.º de operación de tu devolución", `Ya le devolví ${soles(v.devolver)}`, x => hacer(`ventas/${v.id}/devuelta`, { operacion: x })) : "",
    v.actual && ["pagada", "activa"].includes(v.estado) ? el("button", { className: "segundo", onclick: () => hacer(`ventas/${v.id}/codigo`, {}) }, "Dar un código nuevo") : "",
    v.estado === "pagada" ? el("button", { className: "segundo", onclick: () => hacer(`ventas/${v.id}/anular`, {}) }, `Anular y devolver ${soles(v.devolver)}`) : "");
}
async function pintar() {
  const d = await pedir("ventas/panel");
  const deben = d.ventas.filter(v => v.estado === "devolucion");
  const cuenta = e => d.ventas.filter(v => v.estado === e).length;
  $("resumen").textContent = `${cuenta("activa")} activas, ${cuenta("por_pagar")} por pagar, ${cuenta("pagada")} por activar. ` +
    (deben.length ? `Debes devolver ${soles(deben.reduce((s, v) => s + v.devolver, 0))} a ${deben.length}.` : "No debes devoluciones.");
  $("ventas").replaceChildren(...(d.ventas.length ? [...d.ventas].sort((a, b) => PRIMERO.indexOf(a.estado) - PRIMERO.indexOf(b.estado)).map(venta) : [el("p", {}, "Todavía no hay ventas.")]));
  $("vendedores").replaceChildren(...d.vendedores.map(v => el("article", { className: "venta" },
    el("header", {}, el("h3", {}, v.nombre), el("span", { className: "estado" }, v.activo ? "Activo" : "Apagado")), el("p", {}, `${v.codigo} · ${v.celular || "sin celular"}`),
    el("p", {}, `Le debes ${soles(v.comisiones.ganada)} de comisión. En espera ${soles(v.comisiones.espera)}, pagado ${soles(v.comisiones.pagada)}. Se paga el 15 y el 30.`),
    v.comisiones.ganada ? pide("N.º de operación del pago al vendedor", `Ya le pagué ${soles(v.comisiones.ganada)}`, x => hacer(`ventas/vendedores/${v.codigo}/comision`, { operacion: x, monto: v.comisiones.ganada })) : "",
    el("button", { className: "segundo", onclick: () => hacer("ventas/vendedores", { codigo: v.codigo, nombre: v.nombre, celular: v.celular, activo: !v.activo }) }, v.activo ? "Apagar su acceso" : "Volver a encender"))));
}
$("f-puerta").onsubmit = async e => {
  e.preventDefault();
  llave = $("llave").value;
  try { await pintar(); $("puerta").hidden = true; $("dentro").hidden = false; }
  catch (x) { $("f-puerta").querySelector(".error").textContent = x.message; }
};
$("f-vendedor").onsubmit = async e => {
  e.preventDefault();
  const error = $("f-vendedor").querySelector(".error");
  error.textContent = "";
  try {
    await pedir("ventas/vendedores", { codigo: $("v-codigo").value, nombre: $("v-nombre").value, celular: $("v-celular").value, clave: $("v-clave").value });
    $("f-vendedor").reset(); await pintar();
  } catch (x) { error.textContent = x.message; }
};
