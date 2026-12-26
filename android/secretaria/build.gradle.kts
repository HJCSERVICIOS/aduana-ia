import java.net.URI
import java.security.MessageDigest
import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// La llave de firma NUNCA va en el repo ni en el chat (docs/seguridad-apk.md).
// Se lee de android/keystore.properties (gitignored) o de variables de entorno:
//   archivo=C:/llaves/secretaria-vip.jks   (fuera de la carpeta del repo)
//   alias=secretaria-vip
//   clave_almacen=...      clave_llave=...
val firma = Properties().apply {
    val f = rootProject.file("keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}
fun dato(nombre: String, env: String): String? = firma.getProperty(nombre) ?: System.getenv(env)

android {
    namespace = "pe.secretariavip.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "pe.secretariavip.app"
        minSdk = 29
        targetSdk = 35
        versionCode = 4          // subirlo en CADA versión: la app solo acepta versiones mayores
        versionName = "0.4.0"
        // Solo HTTPS y solo nuestro servidor
        buildConfigField("String", "SERVIDOR", "\"https://secretaria.paenchanchar.com\"")
    }

    signingConfigs {
        create("nuestra") {
            val archivo = dato("archivo", "SECRETARIA_LLAVE_ARCHIVO")
            if (archivo != null) {
                storeFile = file(archivo)
                storePassword = dato("clave_almacen", "SECRETARIA_LLAVE_CLAVE_ALMACEN")
                keyAlias = dato("alias", "SECRETARIA_LLAVE_ALIAS") ?: "secretaria-vip"
                keyPassword = dato("clave_llave", "SECRETARIA_LLAVE_CLAVE")
                enableV2Signing = true
                enableV3Signing = true   // permite rotar la llave en el futuro sin perder a los clientes
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            // Sin llave configurada, el release sale SIN firmar y no se puede publicar (a propósito).
            if (dato("archivo", "SECRETARIA_LLAVE_ARCHIVO") != null) {
                signingConfig = signingConfigs.getByName("nuestra")
            }
        }
    }
    // Solo celulares ARM (todos los Android reales): sin x86 la APK pesa ~40 MB menos.
    defaultConfig { ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a") } }
    packaging { jniLibs { useLegacyPackaging = false } }
    buildFeatures { buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

// sherpa-onnx (Apache-2.0): detector de voz Silero + Whisper (la orden) dentro del celular. El .aar (50 MB) NO va en el
// repo: se baja de la versión oficial en GitHub y se revisa su sha256 antes de compilar.
val sherpaVersion = "1.13.8"
val sherpaSha256 = "633c24321e06b1fe79feafa03ea16cbc0f8a286641e2da3559bac91bdb13bd96"
val sherpaAar = layout.projectDirectory.file("libs/sherpa-onnx-$sherpaVersion.aar").asFile
// Se revisa al configurar (también al «Sync» de Android Studio), para que el .aar exista antes de resolver.
fun shaDe(f: File) = MessageDigest.getInstance("SHA-256").digest(f.readBytes())
    .joinToString("") { "%02x".format(it) }
if (!sherpaAar.isFile || shaDe(sherpaAar) != sherpaSha256) {
    sherpaAar.parentFile.mkdirs()
    val url = "https://github.com/k2-fsa/sherpa-onnx/releases/download/v$sherpaVersion/sherpa-onnx-$sherpaVersion.aar"
    logger.lifecycle("Bajando sherpa-onnx $sherpaVersion (50 MB, una sola vez)…")
    URI(url).toURL().openStream().use { e -> sherpaAar.outputStream().use { e.copyTo(it) } }
    val sha = shaDe(sherpaAar)
    if (sha != sherpaSha256) {
        sherpaAar.delete()
        throw GradleException("sherpa-onnx.aar con sha256 distinto ($sha). No se compila.")
    }
}

dependencies {
    implementation(files(sherpaAar))
    // Vosk (Apache-2.0): activación principal «secretaria + nombre» con lista cerrada de palabras (trae JNA).
    implementation("com.alphacephei:vosk-android:0.3.75")
    testImplementation("junit:junit:4.13.2")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
}
