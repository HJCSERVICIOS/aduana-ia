import SwiftUI

/// Números que el cliente quiere bloquear y trolear (la novia celosa, el prestamista, el vecino…).
struct MisNumerosView: View {
    @State private var numeros: [String] = Ajustes().listaNegra
    @State private var nuevo = ""
    @State private var mensaje: String?

    var body: some View {
        NavigationStack {
            List {
                Section {
                    HStack {
                        TextField("987 654 321", text: $nuevo).keyboardType(.phonePad)
                        Button("Agregar") { agregar() }.disabled(Filtro.normalizar(nuevo).count < 6)
                    }
                } footer: {
                    Text("Estos números no le sonarán nunca: caen directo donde los abuelitos. Las emergencias (105, 106, 116…) nunca se bloquean.")
                }
                Section("Bloqueados") {
                    if numeros.isEmpty { Text("Todavía no marcó ningún número.").foregroundStyle(.secondary) }
                    ForEach(numeros, id: \.self) { Text($0) }
                        .onDelete { numeros.remove(atOffsets: $0); guardar() }
                }
                if let mensaje { Section { Text(mensaje) } }
            }
            .navigationTitle("Mis números")
        }
    }

    private func agregar() {
        let n = Filtro.normalizar(nuevo)
        guard !Filtro.esEmergencia(n) else { mensaje = "Ese es un número de emergencia: no se puede bloquear."; return }
        numeros = Array(Set(numeros + [n])).sorted()
        nuevo = ""
        guardar()
    }

    private func guardar() {
        Ajustes().listaNegra = numeros
        Task {
            let ok = await Bloqueo.recargar()
            mensaje = ok ? "Lista actualizada en su iPhone." : "Guardado. Active el bloqueo (pestaña Activar, paso 1) para que funcione."
        }
    }
}
