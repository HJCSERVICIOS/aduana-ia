# sherpa-onnx lee por JNI los campos de sus clases de configuración (por nombre): R8 no debe renombrarlos.
-keep class com.k2fsa.sherpa.onnx.** { *; }

# Vosk usa JNA: llama a la librería nativa por reflexión.
-keep class org.vosk.** { *; }
-keep class com.sun.jna.** { *; }
-keepclassmembers class * extends com.sun.jna.** { public *; }
-dontwarn java.awt.**
