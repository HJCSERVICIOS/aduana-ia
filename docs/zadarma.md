# Números Zadarma: compra, conexión y pruebas en celulares reales

Dos números fijos de Lima en Zadarma (Héctor, 25-dic-2026): **uno para Aduana IA y otro para
Secretaria VIP**. Los dos entran por la misma troncal SIP a la central, y la central sabe a cuál
llamaron (cabecera `CALLED_DID` de Zadarma, o el número de la extensión si no viene).
Si llaman al de Secretaria, Aduana nunca contesta: no suenan los abuelitos, y lo que la central manda
al celular del cliente sale con el número de Secretaria.

Precio revisado el 25-dic-2026: US$5 al mes por número (precio normal US$7,50), sin costo de
instalación, entrantes gratis, 2 líneas a la vez por número. Llamar a un celular de Perú cuesta
US$0,016–0,02 por minuto.

## 1. Antes de pagar (desde ya)

1. Crear la cuenta en zadarma.com con el correo de la empresa. Es gratis.
2. Subir los papeles en la sección de documentos de la cuenta: ficha RUC (la dirección de Surco
   cuenta como Lima), DNI por ambos lados y un recibo de luz o agua de Lima de menos de 6 meses.
   Zadarma permite subirlos antes de pedir el número (su API también arma el grupo de documentos
   primero y pide el número después). Revisarlos les toma de unos minutos a un día hábil.
3. Si en algún paso pide pagar, se detiene ahí y se sigue el 1 de enero.

Supuesto sin confirmar: que Zadarma acepte RUC 10 (persona natural con negocio). Dice "solo
clientes empresa".

## 2. El 1 de enero (pago)

1. Recargar unos US$30 con tarjeta o PayPal: US$10 de los dos números y el resto para las
   llamadas que la central pasa al celular.
2. Números → Perú → Lima: pedir **dos** números. El número lo asigna Zadarma, no se elige.
3. En cada número, «Configurar» → que entre al **mismo número SIP** de la cuenta (no a la PBX de
   Zadarma).
4. En la configuración del número SIP, revisar el CallerID de salida: hace falta que deje pasar el
   número que pone la central (Aduana o Secretaria). Si Zadarma pisa todo con uno solo, se avisa
   en la prueba A4/S4.

## 3. Conexión con la central (lo hace Claude en la VPS)

En `servidor/.env` de la VPS (las claves van directo ahí, nunca por chat):

```
TRONCAL_HOST=sip.zadarma.com
TRONCAL_USUARIO=<número SIP de Zadarma>
TRONCAL_CLAVE=<clave SIP de Zadarma>
NUMERO_ADUANA=01xxxxxxx        # el primero
SECRETARIA_NUMERO=01yyyyyyy    # el segundo
SECRETARIA_DEMO_CLIENTE=       # opcional: ficha para quien llama sin ser cliente
```

Luego `python3 herramientas/armar_asterisk.py` y reiniciar Asterisk. Revisar en la consola
(`pjsip show registrations`) que diga **Registered**.

Cortafuegos (ufw y el de Hostinger): UDP 5060 y RTP 10000–10200 solo desde las IP de Zadarma
(las que se vean en `pjsip show contacts` y en el log de la primera llamada). Al terminar, quitar
`CLAVE_PRUEBA` y las reglas temporales abiertas para Linphone.

**Líneas a la vez:** el número trae 2 y son para todos los clientes. Una llamada que la central pasa al
celular puede ocupar otra. Antes de sumar muchos clientes hay que contratar más líneas y subir `MAX_CALLS`.

## 4. Pruebas en celulares reales

Hacen falta el celular de Héctor y otro celular cualquiera para llamar.
En cada prueba, mirar en el log de Asterisk `Llamaron a ... negocio ...` y `Diversion=...`.

### Aduana IA (número 1)

| # | Qué se hace | Qué debe pasar |
|---|---|---|
| A1 | En el celular de Héctor: `**67*01xxxxxxx#`, `**61*01xxxxxxx#`, `**62*01xxxxxxx#` | El operador confirma el desvío condicional |
| A2 | Llamar desde el otro celular y rechazar la llamada | Contesta la central: aviso de grabación y «¿aló?» |
| A3 | Misma llamada, mirar el log | **Clave:** si llega `Diversion` o `History-Info` con el celular de Héctor, sirve el número compartido. Si no, sigue el Plan B (la app avisa). Con un solo cliente la llamada entra igual (`suscriptor unico`), así que hay que mirar el log, no solo que funcione |
| A3b | Repetir A2 con un segundo cliente activado, de otro operador si se puede, y llamar a los dos a la vez | Cada llamada llega a su propio celular; en el log sale `cli-<celular>` de cada uno |
| A4 | Llamada de alguien conocido que pide hablar con Héctor | Pasa al celular con el número de Aduana y **no** vuelve a desviarse |
| A5 | Llamada que simula un vendedor (de un número de la lista negra) | Cuelga o contestan los abuelitos, según el plan |
| A6 | Tres llamadas a la vez | Entran dos. La tercera da ocupado (el número trae 2 líneas) |
| A7 | Escuchar el audio en las dos direcciones | Se oye bien, sin cortes ni silencio de un lado |

### Secretaria VIP (número 2)

| # | Qué se hace | Qué debe pasar |
|---|---|---|
| S1 | Héctor llama desde su celular al número 2 | Entra la secretaria en modo jefe (configuración u órdenes). No suenan abuelitos |
| S2 | El otro celular llama directo al número 2 | Contesta la secretaria de Héctor, y si no hay ficha va a la demo o se cuelga |
| S3 | Desvío del celular de Héctor al número 2 y llamada rechazada | La secretaria toma el recado; llega el aviso |
| S4 | La secretaria pasa la llamada a Héctor | En su celular se ve el **número 2**. Marca 1 para hablar y 2 para que tome el mensaje |
| S5 | Sin minutos o fuera de horario | Buzón grabado; luego llega la transcripción |
| S6 | La central llama a Héctor (timbrazo o «llámala y dile») | Sale con el número 2 |

### Cruce

| # | Qué se hace | Qué debe pasar |
|---|---|---|
| C1 | Llamar al número 1 con desvío a Aduana y al número 2 a la vez | Cada uno contesta con lo suyo; no se ocupan las líneas del otro |

Sin número todavía se puede ensayar desde Linphone (cuenta «prueba»): 600 a 602 entran por el número
de Aduana; 603 (profesional), 604 (cliente) y 605 (no cliente) entran por el número de Secretaria
cuando `SECRETARIA_NUMERO` ya tiene un número.
