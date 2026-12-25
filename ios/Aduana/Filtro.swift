import Foundation

/// Reglas del filtro de Aduana, iguales a las de Android (android/app/.../Filtro.kt).
/// En iPhone no se decide llamada por llamada (Apple no lo permite): estas reglas arman
/// la lista que el iPhone bloquea y los códigos de desvío hacia la central.
enum Filtro {
    /// Solo dígitos y sin el 51 de Perú: "+51 999 111 222" -> "999111222".
    static func normalizar(_ numero: String?) -> String {
        var d = (numero ?? "").filter(\.isNumber)
        if d.hasPrefix("0051") { d = String(d.dropFirst(2)) }
        if d.hasPrefix("51") && d.count >= 10 {
            let resto = String(d.dropFirst(2))
            return (resto.count == 9 && resto.hasPrefix("9")) ? resto : "0" + resto
        }
        return d
    }

    /// PNP 105, SAMU 106, Bomberos 116, EsSalud 117, Minsa 113, Defensa Civil 115,
    /// Policía de Carreteras 110, Línea 100, 911.
    static let emergencias: Set<String> = ["105", "106", "116", "117", "113", "115", "110", "100", "911"]

    static func esEmergencia(_ n: String) -> Bool {
        if n.isEmpty { return false }
        if emergencias.contains(n) { return true }
        return ["01", "1"].contains { n.hasPrefix($0) && emergencias.contains(String(n.dropFirst($0.count))) }
    }

    /// Número con +51 para el desvío y para la lista del iPhone.
    static func conPais(_ n: String) -> String {
        let d = normalizar(n)
        if d.count == 9 && d.hasPrefix("9") { return "+51" + d }                      // celular
        if (8...9).contains(d.count) && d.hasPrefix("0") { return "+51" + d.dropFirst() } // fijo
        return d
    }

    /// Formato que pide Apple para la lista de bloqueo: solo dígitos con código de país.
    static func paraApple(_ n: String) -> Int64? {
        let d = conPais(n).filter(\.isNumber)
        guard d.count >= 10, let v = Int64(d) else { return nil }
        return v
    }

    /// Lista que el iPhone bloquea: ordenada, sin repetidos, sin emergencias y sin la central.
    static func listaParaBloquear(_ listaNegra: [String], numeroAduana: String) -> [Int64] {
        let aduana = normalizar(numeroAduana)
        let validos = listaNegra
            .map(normalizar)
            .filter { !$0.isEmpty && !esEmergencia($0) && $0 != aduana }
            .compactMap(paraApple)
        return Array(Set(validos)).sorted()
    }

    /// Solo se aceptan direcciones del servidor con HTTPS.
    static func urlServidorValida(_ url: String) -> Bool { url.hasPrefix("https://") && !url.contains(":8080") }

    // Códigos GSM de desvío. En iPhone no se pueden marcar desde una app (Apple bloquea * y #
    // en los enlaces tel:), así que la app los copia y el cliente los pega en Teléfono.
    static func codigoDesvioOcupado(_ aduana: String) -> String { "**67*\(conPais(aduana))#" }
    static func codigoDesvioNoContesta(_ aduana: String) -> String { "**61*\(conPais(aduana))#" }
    static func codigoDesvioInalcanzable(_ aduana: String) -> String { "**62*\(conPais(aduana))#" }
    static let codigoQuitarDesvios = "##002#"
}
