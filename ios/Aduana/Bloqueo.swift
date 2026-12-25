import CallKit

/// Puente con la extensión de bloqueo del iPhone.
enum Bloqueo {
    static let extensionId = "pe.aduanaia.app.bloqueo"

    /// ¿El cliente ya activó «Aduana IA» en Ajustes → Apps → Teléfono → Bloqueo e identificación?
    static func estaActivo() async -> Bool {
        await withCheckedContinuation { c in
            CXCallDirectoryManager.sharedInstance.getEnabledStatusForExtension(withIdentifier: extensionId) { estado, _ in
                c.resume(returning: estado == .enabled)
            }
        }
    }

    /// Le pide al iPhone que vuelva a leer la lista (después de agregar o quitar números).
    static func recargar() async -> Bool {
        await withCheckedContinuation { c in
            CXCallDirectoryManager.sharedInstance.reloadExtension(withIdentifier: extensionId) { error in
                c.resume(returning: error == nil)
            }
        }
    }

    static func abrirAjustes() {
        CXCallDirectoryManager.sharedInstance.openSettings { _ in }
    }
}
