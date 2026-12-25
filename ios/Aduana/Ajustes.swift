import Foundation

/// Preferencias compartidas entre la app y la extensión de bloqueo (App Group).
struct Ajustes {
    static let grupo = "group.pe.aduanaia.app"
    private let d = UserDefaults(suiteName: Ajustes.grupo) ?? .standard

    var numeroAduana: String {
        get { d.string(forKey: "numero_aduana") ?? "" }
        nonmutating set { d.set(newValue.trimmingCharacters(in: .whitespaces), forKey: "numero_aduana") }
    }
    /// Números que el cliente marcó para bloquear y trolear (novia celosa, prestamista…).
    var listaNegra: [String] {
        get { d.stringArray(forKey: "lista_negra") ?? [] }
        nonmutating set {
            let limpios = newValue.map(Filtro.normalizar).filter { !$0.isEmpty }
            d.set(Array(Set(limpios)).sorted(), forKey: "lista_negra")
        }
    }
    var servidorUrl: String {
        get { d.string(forKey: "servidor") ?? "" }
        nonmutating set {
            var v = newValue.trimmingCharacters(in: .whitespaces)
            while v.hasSuffix("/") { v.removeLast() }
            d.set(v, forKey: "servidor")
        }
    }
    /// Versión de los textos legales que aceptó (Legal.swift). Vacío = no aceptó.
    var legalAceptado: String {
        get { d.string(forKey: "legal_aceptado") ?? "" }
        nonmutating set { d.set(newValue, forKey: "legal_aceptado") }
    }
    var trolearSpam: Bool {
        get { d.object(forKey: "trolear_spam") as? Bool ?? true }
        nonmutating set { d.set(newValue, forKey: "trolear_spam") }
    }
    var trolearCobranza: Bool {
        get { d.object(forKey: "trolear_cobranza") as? Bool ?? true }
        nonmutating set { d.set(newValue, forKey: "trolear_cobranza") }
    }
}
