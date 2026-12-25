import SwiftUI

/// Guía paso a paso. En iPhone ninguna app puede contestar ni rechazar llamadas, así que
/// usamos lo que Apple sí permite: silenciar desconocidos + desvío del operador a la central.
struct GuiaView: View {
    @State private var aceptado = Legal.aceptado
    @State private var bloqueoActivo = false
    @State private var copiado: String?
    private let ajustes = Ajustes()

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Text("Así funciona: los números que no tiene guardados no suenan y su operador los manda a la central de Aduana. Ahí contestan los abuelitos. Sus contactos suenan normal.")
                }
                Section {
                    CasillaLegal(aceptado: $aceptado)
                } footer: {
                    if !aceptado { Text("Marque la casilla para ver los pasos y activar Aduana.") }
                }
                if aceptado { pasos }
            }
            .navigationTitle("Activar Aduana")
            .task { bloqueoActivo = await Bloqueo.estaActivo() }
            .refreshable { bloqueoActivo = await Bloqueo.estaActivo() }
            .overlay(alignment: .bottom) {
                if let copiado { Text("Copiado: \(copiado)").padding().background(.thinMaterial, in: Capsule()).padding() }
            }
        }
    }

    @ViewBuilder private var pasos: some View {
        Section("Paso 1 · Activar el bloqueo") {
            Label(bloqueoActivo ? "Activado" : "Falta activar", systemImage: bloqueoActivo ? "checkmark.circle.fill" : "exclamationmark.circle")
                .foregroundStyle(bloqueoActivo ? .green : .orange)
            Text("Ajustes → Apps → Teléfono → Bloqueo e identificación de llamadas → prenda «Aduana IA».")
            Button("Abrir Ajustes") { Bloqueo.abrirAjustes() }
        }
        Section("Paso 2 · Silenciar desconocidos") {
            Text("Ajustes → Apps → Teléfono → Llamadas desconocidas → elija «Silenciar».")
            Text("Importante: NO elija «Preguntar motivo de la llamada». Si no, el iPhone contesta antes que los abuelitos.")
                .foregroundStyle(.red)
        }
        Section("Paso 3 · Desvío a la central") {
            if ajustes.numeroAduana.isEmpty {
                Text("Primero escriba el número de la central en la pestaña Ajustes.")
            } else {
                Text("Toque un código para copiarlo. Abra la app Teléfono, péguelo en el teclado y presione llamar. Repita con el segundo.")
                codigo(Filtro.codigoDesvioOcupado(ajustes.numeroAduana), "Si está ocupado o la silencia")
                codigo(Filtro.codigoDesvioNoContesta(ajustes.numeroAduana), "Si no contesta")
                codigo(Filtro.codigoQuitarDesvios, "Para quitar todos los desvíos")
            }
        }
        Section("Paso 4 · Probar") {
            Text("Pida a alguien que NO está en sus contactos que le llame. Su iPhone no debe sonar y la llamada debe aparecer en la app de Aduana.")
        }
    }

    private func codigo(_ texto: String, _ cuando: String) -> some View {
        Button {
            UIPasteboard.general.string = texto
            copiado = texto
        } label: {
            VStack(alignment: .leading) {
                Text(texto).font(.title3.monospaced())
                Text(cuando).font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}
