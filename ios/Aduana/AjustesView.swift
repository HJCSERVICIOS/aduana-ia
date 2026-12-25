import SwiftUI

struct AjustesView: View {
    private let ajustes = Ajustes()
    @State private var numeroAduana = Ajustes().numeroAduana
    @State private var servidor = Ajustes().servidorUrl
    @State private var token = Llavero.leer(Llavero.tokenServidor) ?? ""
    @State private var trolearSpam = Ajustes().trolearSpam
    @State private var trolearCobranza = Ajustes().trolearCobranza
    @State private var mensaje: String?
    @State private var enviando = false

    var body: some View {
        NavigationStack {
            Form {
                Section("Central de Aduana") {
                    TextField("Número de la central", text: $numeroAduana).keyboardType(.phonePad)
                }
                Section("Abuelitos") {
                    Toggle("Trolear vendedores y spam", isOn: $trolearSpam)
                    Toggle("Trolear cobranzas", isOn: $trolearCobranza)
                }
                Section("Servidor") {
                    TextField("https://…", text: $servidor).keyboardType(.URL).textInputAutocapitalization(.never)
                    SecureField("Clave", text: $token)
                }
                Section {
                    Button(enviando ? "Guardando…" : "Guardar") { Task { await guardar() } }.disabled(enviando)
                    if let mensaje { Text(mensaje) }
                }
                FilasLegales()
            }
            .navigationTitle("Ajustes")
        }
    }

    private func guardar() async {
        ajustes.numeroAduana = numeroAduana
        ajustes.servidorUrl = servidor
        ajustes.trolearSpam = trolearSpam
        ajustes.trolearCobranza = trolearCobranza
        Llavero.guardar(Llavero.tokenServidor, token)
        _ = await Bloqueo.recargar()

        guard !ajustes.servidorUrl.isEmpty, !token.isEmpty else {
            mensaje = "Guardado en el iPhone. Falta la dirección o la clave del servidor."; return
        }
        guard Filtro.urlServidorValida(ajustes.servidorUrl) else {
            mensaje = "La dirección del servidor debe empezar con https:// (sin :8080)."; return
        }
        enviando = true
        defer { enviando = false }
        do {
            _ = try await Servidor(base: ajustes.servidorUrl).pedir("POST", "/ajustes", cuerpo: [
                "trolear_spam": trolearSpam,
                "trolear_cobranza": trolearCobranza,
                "lista_negra": ajustes.listaNegra,
            ], encabezados: ["X-Token": token])
            mensaje = "Guardado en el iPhone y en el servidor."
        } catch {
            mensaje = "Guardado en el iPhone. El servidor respondió: \(error.localizedDescription)"
        }
    }
}
