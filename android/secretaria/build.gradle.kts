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
        versionCode = 1          // subirlo en CADA versión: la app solo acepta versiones mayores
        versionName = "0.1.0"
        // Solo HTTPS y solo nuestro servidor
        buildConfigField("String", "SERVIDOR", "\"https://aduana.paenchanchar.com\"")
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
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            // Sin llave configurada, el release sale SIN firmar y no se puede publicar (a propósito).
            if (dato("archivo", "SECRETARIA_LLAVE_ARCHIVO") != null) {
                signingConfig = signingConfigs.getByName("nuestra")
            }
        }
    }
    buildFeatures { buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
}
