package pe.secretariavip.app

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.Settings
import java.io.File
import java.security.MessageDigest

/**
 * Actualizaciones sin Play Store. Antes de instalar, revisa TRES cosas:
 *  1. que la versión sea mayor que la instalada (nadie nos regresa a una versión vieja con fallas),
 *  2. que el archivo descargado tenga exactamente la huella sha256 que publicó el servidor,
 *  3. que venga firmado con NUESTRA llave (la misma que firmó la app instalada).
 * Android además rechaza por su cuenta cualquier actualización con otra firma.
 */
object Actualizador {
    data class Version(val codigo: Long, val nombre: String, val sha256: String, val notas: String, val obligatoria: Boolean)

    sealed class Busqueda {
        object AlDia : Busqueda()
        data class Lista(val v: Version, val apk: File) : Busqueda()
        data class Rechazada(val motivo: String) : Busqueda()
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    private fun sha256(f: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        f.inputStream().use { entrada ->
            val buf = ByteArray(64 * 1024)
            while (true) { val n = entrada.read(buf); if (n < 0) break; md.update(buf, 0, n) }
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    @Suppress("DEPRECATION")
    private fun firmas(info: PackageInfo?): Set<String> =
        info?.signingInfo?.apkContentsSigners?.map { sha256(it.toByteArray()) }?.toSet().orEmpty()

    @Suppress("DEPRECATION")
    private fun instalada(ctx: Context): PackageInfo =
        ctx.packageManager.getPackageInfo(ctx.packageName, PackageManager.GET_SIGNING_CERTIFICATES)

    /** Se llama en un hilo aparte (hace red). */
    fun buscar(ctx: Context): Busqueda {
        val j = Servidor.get("/app/version")
        val v = Version(
            j.getLong("version_codigo"), j.optString("version_nombre"), j.getString("sha256").lowercase(),
            j.optString("notas"), j.optBoolean("obligatoria"),
        )
        val actual = instalada(ctx)
        if (v.codigo <= actual.longVersionCode) return Busqueda.AlDia

        val apk = File(ctx.cacheDir, "actualizacion.apk")
        Servidor.descargar("/app/secretaria-vip.apk", apk)

        if (sha256(apk) != v.sha256) {
            apk.delete(); return Busqueda.Rechazada("El archivo no coincide con la versión publicada")
        }
        @Suppress("DEPRECATION")
        val nueva = ctx.packageManager.getPackageArchiveInfo(apk.path, PackageManager.GET_SIGNING_CERTIFICATES)
        if (nueva == null || nueva.packageName != ctx.packageName || nueva.longVersionCode != v.codigo) {
            apk.delete(); return Busqueda.Rechazada("El archivo no es la app de Secretaria VIP")
        }
        val nuestras = firmas(actual)
        if (nuestras.isEmpty() || firmas(nueva) != nuestras) {
            apk.delete(); return Busqueda.Rechazada("La actualización no viene firmada por nosotros")
        }
        return Busqueda.Lista(v, apk)
    }

    /** Falso = primero hay que darle permiso de «instalar apps desconocidas» a esta app. */
    fun puedeInstalar(ctx: Context) = ctx.packageManager.canRequestPackageInstalls()

    fun pedirPermiso(ctx: Context) = ctx.startActivity(
        Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${ctx.packageName}"))
    )

    fun instalar(ctx: Context, apk: File) {
        val pi = ctx.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
            .apply { setAppPackageName(ctx.packageName) }
        val id = pi.createSession(params)
        pi.openSession(id).use { s ->
            s.openWrite("secretaria-vip.apk", 0, apk.length()).use { salida ->
                apk.inputStream().use { it.copyTo(salida) }
                s.fsync(salida)
            }
            val aviso = PendingIntent.getBroadcast(
                ctx, id, Intent(ctx, Resultado::class.java),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE,
            )
            s.commit(aviso.intentSender)
        }
    }

    /** Android pide confirmación al usuario: le mostramos su pantalla de «¿Actualizar?». */
    class Resultado : BroadcastReceiver() {
        override fun onReceive(ctx: Context, intent: Intent) {
            if (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, -999) == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                @Suppress("DEPRECATION")
                val confirmar = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT) ?: return
                ctx.startActivity(confirmar.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
        }
    }
}
