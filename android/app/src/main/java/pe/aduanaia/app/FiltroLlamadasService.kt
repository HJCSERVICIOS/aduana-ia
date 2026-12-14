package pe.aduanaia.app

import android.Manifest
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.ContactsContract
import android.telecom.Call
import android.telecom.CallScreeningService
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * Capa 1: decide en el teléfono, antes de que suene.
 * - Contactos y el número de la Aduana: pasan.
 * - Lista negra (y serie 500 si está activada): se cortan en silencio.
 * - Desconocidos: se rechazan para que el operador los desvíe a la Aduana (IA).
 */
class FiltroLlamadasService : CallScreeningService() {

    override fun onScreenCall(callDetails: Call.Details) {
        // Solo filtramos llamadas entrantes.
        if (callDetails.callDirection != Call.Details.DIRECTION_INCOMING) {
            respondToCall(callDetails, CallResponse.Builder().build())
            return
        }

        val ajustes = Ajustes(this)
        val numero = callDetails.handle?.schemeSpecificPart
        val veredicto = try {
            Filtro.decidir(
                EntradaFiltro(
                    numero = numero,
                    esContacto = esContacto(numero),
                    numeroAduana = ajustes.numeroAduana,
                    listaNegra = ajustes.listaNegra,
                    bloquearSerie500 = ajustes.bloquearSerie500,
                )
            )
        } catch (e: Exception) {
            Veredicto.PASA // ante cualquier error, la llamada suena: nunca perder llamadas
        }

        val respuesta = when (veredicto) {
            Veredicto.PASA -> CallResponse.Builder().build()
            Veredicto.A_LA_ADUANA -> CallResponse.Builder()
                .setDisallowCall(true)
                .setRejectCall(true)        // "ocupado": activa el desvío **67* hacia la Aduana
                .setSkipNotification(true)
                .build()
            Veredicto.BLOQUEADA -> CallResponse.Builder()
                .setDisallowCall(true)
                .setRejectCall(true)
                .setSkipNotification(true)
                .setSkipCallLog(false)      // queda en el registro, para revisar
                .build()
        }
        respondToCall(callDetails, respuesta)
        ajustes.anotar(Filtro.normalizar(numero), veredicto)
        if (veredicto == Veredicto.A_LA_ADUANA) avisarRechazo(ajustes, Filtro.normalizar(numero))
    }

    /**
     * Plan B: le cuenta al servidor "rechacé este número ahora" para que sepa
     * de quién es la llamada que va a entrar desviada al número compartido.
     * Se manda en segundo plano; si falla, atiende el portero genérico.
     */
    private fun avisarRechazo(ajustes: Ajustes, numero: String) {
        val url = ajustes.servidorUrl
        val token = ajustes.servidorToken
        if (!Filtro.urlServidorValida(url) || token.isEmpty()) return
        val cuerpo = JSONObject().put("numero", numero).toString()
        thread {
            try {
                val c = URL("$url/rechazo").openConnection() as HttpURLConnection
                c.requestMethod = "POST"
                c.connectTimeout = 2000
                c.readTimeout = 2000
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                c.setRequestProperty("X-Token", token)
                c.outputStream.use { it.write(cuerpo.toByteArray()) }
                c.responseCode
                c.disconnect()
            } catch (_: Exception) {
                // Sin datos o servidor caído: la llamada igual llega a la Aduana.
            }
        }
    }

    private fun esContacto(numero: String?): Boolean {
        if (numero.isNullOrBlank()) return false
        if (checkSelfPermission(Manifest.permission.READ_CONTACTS) != PackageManager.PERMISSION_GRANTED) {
            // Sin permiso no sabemos quién es contacto: tratamos a todos como contacto (todo suena).
            return true
        }
        val uri = Uri.withAppendedPath(ContactsContract.PhoneLookup.CONTENT_FILTER_URI, Uri.encode(numero))
        contentResolver.query(uri, arrayOf(ContactsContract.PhoneLookup._ID), null, null, null)?.use {
            return it.moveToFirst()
        }
        return false
    }
}
