"use strict";
// Demo 2, la que ve el cliente. Es la misma en el celular del vendedor (/vendedor) y en la página pública (/demo).
document.getElementById("demo").innerHTML = `
    <div id="elegir">
      <section class="pared">
        <h1>Así queda tu celular con Aduana</h1>
        <p>Es un celular de ejemplo con la app ya instalada. Haz que te llamen y mira qué pasa.</p>
        <button id="b-dia">Ver un día completo</button>
        <div class="celu" id="celu"></div>
        <div class="que-pasa" id="pasa" aria-live="polite"></div>
        <h3>Que te llame…</h3>
        <div class="opciones" id="que-llame"></div>
        <p class="nota">Simulación: los números, los nombres y las conversaciones son de ejemplo.</p>
        <div class="video" data-video="2" data-titulo="Míralo en video (4 minutos)"></div>
      </section>
      <img src="vendedor/abuelitos.jpg" alt="Don Teófilo al teléfono, junto a Doña Vieja, en el sillón de su sala" width="720" height="400">
      <section class="pared">
        <h2>Escucha a los abuelitos</h2>
        <p>Así atienden Don Teófilo y Doña Vieja a quien te molesta. Toca una llamada.</p>
        <div class="llamadas" id="llamadas"></div>
        <p class="nota">Llamadas de ejemplo, actuadas. En las de verdad, antes se avisa que la llamada se graba.</p>
      </section>
      <section class="oscuro">
        <h2>Ahora llama tú</h2>
        <p>Haz de cobrador o de vendedor y háblales a los abuelitos: ellos esperan su turno y te contestan.</p>
        <button id="b-tu">Llamar a los abuelitos</button>
        <p class="nota">Usa el micrófono solo para saber cuándo hablas. No se graba ni se envía nada.</p>
      </section>
      <section class="pared" id="como">
        <h2>Por qué te conviene</h2>
        <dl>
          <div><dt>Trabajas sin interrupciones</dt><dd>Si atiendes un negocio, ya no dejas a tu cliente esperando por contestar una venta.</dd></div>
          <div><dt>Lo importante sí llega</dt><dd>Tus contactos y las emergencias suenan siempre. Si te llama un cliente nuevo, Aduana le pregunta qué necesita y te lo pasa.</dd></div>
          <div><dt>Ya no discutes con nadie</dt><dd>Al que insiste lo atienden los abuelitos. El tiempo lo pierde quien llama a molestar.</dd></div>
          <div><dt>Trabaja sola</dt><dd>No tienes que abrir la app ni bloquear número por número.</dd></div>
          <div><dt>Cuida a los mayores</dt><dd>En el celular de tus papás, el desconocido que quiere estafarlos habla primero con Aduana.</dd></div>
          <div><dt>Te vas cuando quieras</dt><dd>Hay un botón para desafiliarte, sin llamar a nadie.</dd></div>
        </dl>
      </section>
      <section>
        <h2>Cómo empiezas</h2>
        <ol class="pasos">
          <li>Eliges tu plan y pagas por Yape.</li>
          <li>Te llega un código por WhatsApp. Es personal: no se lo dictes a nadie.</li>
          <li>Tu vendedor te instala la app, la activa contigo y la dejan probada.</li>
          <li>La pruebas 7 días. Si no te gusta, te desafilias y te devolvemos tu mes; la activación asistida no se devuelve.</li>
        </ol>
      </section>
      <section class="pared">
        <h2>Cuánto cuesta</h2>
        <p>Tu primer pago es tu mes más <b data-s="asistida"></b> de activación asistida, una sola vez: tu vendedor te instala la app y la deja funcionando contigo.</p>
        <p class="regalo">De regalo, una troleada gratis cada día durante tus 7 días de prueba, además de las de tu plan.</p>
        <p class="error" id="sin-precios" role="alert"></p>
        <div id="planes-demo" style="display:grid;gap:14px"></div>
        <p class="nota">Precios al mes, con IGV. Por ahora, solo para Android.</p>
      </section>
      <section>
        <h2>Lo que más preguntan</h2>
        <dl>
          <div><dt>¿Me voy a perder algo importante?</dt><dd>Tus contactos y las emergencias siempre suenan. A un desconocido Aduana le pregunta qué quiere y, ante la duda, toma el mensaje.</dd></div>
          <div><dt>¿Se graban las llamadas?</dt><dd>Sí, las que atiende la central. Antes se le avisa a quien llama. Lee la <a href="/privacidad">Política de Privacidad</a>.</dd></div>
          <div><dt>¿Me quita las deudas?</dt><dd>No. Tus deudas siguen igual; solo dejas de contestar esas llamadas.</dd></div>
        </dl>
        <p id="cierre-cliente">¿Te gustó? Pídele a tu vendedor que te la active. Antes de pagar, lee los <a href="/terminos">Términos y Condiciones</a>.</p>
      </section>
    </div>
    <section id="en-llamada" class="pared" hidden>
      <div class="telefono">
        <header><b id="quien"></b><time id="reloj">0:00</time></header>
        <img src="vendedor/abuelitos.jpg" alt="" width="720" height="400">
        <div class="charla" id="charla" aria-live="polite"></div>
        <div class="barra"><i id="avance"></i></div>
        <footer>
          <div class="cuentas">
            <div><strong id="perdio">0:00</strong><span>perdió quien llama</span></div>
            <div><strong>0:00</strong><span>perdiste tú</span></div>
          </div>
          <div id="turno" hidden>
            <p id="turno-texto"></p>
            <div class="nivel" id="nivel"><i></i></div>
          </div>
          <button id="b-ya" hidden>Ya terminé de hablar</button>
          <div class="fila"><button id="b-pausa" class="segundo">Pausar</button><button id="b-colgar">Colgar</button></div>
        </footer>
      </div>
    </section>
`;
