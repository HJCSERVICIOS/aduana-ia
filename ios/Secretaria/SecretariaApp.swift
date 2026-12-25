import SwiftUI

/// Dirección fija del servidor (Info.plist → SERVIDOR). Solo HTTPS.
let servidor = Servidor(base: Bundle.main.object(forInfoDictionaryKey: "SERVIDOR") as? String ?? "")

@main
struct SecretariaApp: App {
    @State private var conectado = Llavero.leer(Llavero.llaveSesion) != nil

    var body: some Scene {
        WindowGroup {
            Group {
                if conectado { InicioView(conectado: $conectado) } else { EntrarView(conectado: $conectado) }
            }
            .pantallaPrivada()
        }
    }
}
