"use strict";
(window.MUESTRA ? window.MUESTRA("demo/datos") : fetch("demo/datos").then(r => { if (!r.ok) throw new Error(); return r.json(); }))
  .then(d => { precios(d); ponerVideos(d.videos); $("planes-demo").replaceChildren(...tarjetasDePlanes(d)); })
  .catch(() => { $("sin-precios").textContent = "No se pudieron cargar los precios. Revisa tu internet y vuelve a abrir la página."; });
