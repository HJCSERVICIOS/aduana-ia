pluginManagement {
    repositories { google(); mavenCentral(); gradlePluginPortal() }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories { google(); mavenCentral() }
}
rootProject.name = "AduanaIA"
include(":app")
include(":secretaria")   // Secretaria VIP: APK fuera de Play Store (docs/seguridad-apk.md)
