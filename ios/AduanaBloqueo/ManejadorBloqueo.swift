import CallKit
import Foundation

/// Extensión «Call Directory» de Apple: el iPhone le pide la lista y él mismo bloquea esos números.
/// Una llamada bloqueada se va al buzón, es decir, al desvío hacia la central de Aduana,
/// donde contestan los abuelitos. También le pone nombre a la central para reconocer las transferencias.
final class ManejadorBloqueo: CXCallDirectoryProvider {
    override func beginRequest(with context: CXCallDirectoryExtensionContext) {
        context.delegate = self
        let ajustes = Ajustes()

        // Siempre la lista completa: es corta y así no hay que llevar la cuenta de cambios.
        if context.isIncremental {
            context.removeAllBlockingEntries()
            context.removeAllIdentificationEntries()
        }
        for numero in Filtro.listaParaBloquear(ajustes.listaNegra, numeroAduana: ajustes.numeroAduana) {
            context.addBlockingEntry(withNextSequentialPhoneNumber: numero)
        }
        if let central = Filtro.paraApple(ajustes.numeroAduana) {
            context.addIdentificationEntry(withNextSequentialPhoneNumber: central, label: "Aduana IA (llamada aprobada)")
        }
        context.completeRequest()
    }
}

extension ManejadorBloqueo: CXCallDirectoryExtensionContextDelegate {
    func requestFailed(for extensionContext: CXCallDirectoryExtensionContext, withError error: Error) {
        // El iPhone vuelve a pedir la lista la próxima vez que la app la recargue.
    }
}
