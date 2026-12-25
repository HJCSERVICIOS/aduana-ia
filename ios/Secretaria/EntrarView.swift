import SwiftUI
import UIKit

/// Entrar con el celular y el código de 6 números que llega por WhatsApp. Sin contraseñas.
/// Usa las mismas rutas que la app de Android (/app/codigo y /app/entrar).
struct EntrarView: View {
    @Binding var conectado: Bool
    @State private var celular = ""
    @State private var codigo = ""
    @State private var esperandoCodigo = false
    @State private var mensaje = "Escriba su número de celular"
    @State private var ocupado = false

    var body: some View {
        VStack(spacing: 20) {
            Text("Secretaria VIP").font(.largeTitle.bold()).padding(.top, 40)
            Text(mensaje).font(.title3).multilineTextAlignment(.center)
            TextField("987 654 321", text: $celular)
                .keyboardType(.phonePad).textFieldStyle(.roundedBorder).disabled(esperandoCodigo)
            if esperandoCodigo {
                TextField("Código de 6 números", text: $codigo)
                    .keyboardType(.numberPad).textContentType(.oneTimeCode).textFieldStyle(.roundedBorder)
            }
            Button(esperandoCodigo ? "Entrar" : "Pedir código por WhatsApp") { Task { await siguiente() } }
                .buttonStyle(.borderedProminent).controlSize(.large).disabled(ocupado)
            Spacer()
        }
        .font(.title3)
        .padding(24)
    }

    private func siguiente() async {
        ocupado = true
        defer { ocupado = false }
        do {
            if !esperandoCodigo {
                let r = try await servidor.pedir("POST", "/app/codigo", cuerpo: ["celular": celular])
                mensaje = r["mensaje"] as? String ?? "Le enviamos un código por WhatsApp."
                esperandoCodigo = true
            } else {
                let equipo = "Apple \(UIDevice.current.model) iOS \(UIDevice.current.systemVersion)"
                let r = try await servidor.pedir("POST", "/app/entrar",
                                                 cuerpo: ["celular": celular, "codigo": codigo, "equipo": equipo])
                guard let llave = r["llave"] as? String else { mensaje = "Respuesta rara del servidor."; return }
                Llavero.guardar(Llavero.llaveSesion, llave)
                conectado = true
            }
        } catch {
            mensaje = error.localizedDescription
        }
    }
}
