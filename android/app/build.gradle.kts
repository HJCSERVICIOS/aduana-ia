plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "pe.aduanaia.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "pe.aduanaia.app"
        minSdk = 29          // CallScreeningService con rol de filtro de llamadas
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
    }

    // Términos y Política de Privacidad: la misma copia que publica el servidor.
    sourceSets["main"].assets.srcDir("../../servidor/legal")

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
        }
    }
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
    testImplementation("junit:junit:4.13.2")
}
