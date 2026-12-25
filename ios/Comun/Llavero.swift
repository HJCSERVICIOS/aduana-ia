import Foundation
import Security

/// Guarda secretos (llave de sesión, token) en el Llavero del iPhone, cifrado por el propio
/// iPhone y solo legible con el teléfono desbloqueado. No pasa a copias de seguridad ni a otro equipo.
enum Llavero {
    static let llaveSesion = "llave_sesion"
    static let tokenServidor = "token_servidor"

    private static func consulta(_ nombre: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: Bundle.main.bundleIdentifier ?? "app",
         kSecAttrAccount as String: nombre]
    }

    static func guardar(_ nombre: String, _ valor: String) {
        borrar(nombre)
        var q = consulta(nombre)
        q[kSecValueData as String] = Data(valor.utf8)
        q[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        SecItemAdd(q as CFDictionary, nil)
    }

    static func leer(_ nombre: String) -> String? {
        var q = consulta(nombre)
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var dato: AnyObject?
        guard SecItemCopyMatching(q as CFDictionary, &dato) == errSecSuccess, let d = dato as? Data else { return nil }
        return String(data: d, encoding: .utf8)
    }

    static func borrar(_ nombre: String) { SecItemDelete(consulta(nombre) as CFDictionary) }
}
