import SwiftUI

/// En iPhone no se pueden bloquear las capturas de pantalla (en Android sí, con FLAG_SECURE).
/// Lo que sí hacemos: tapar la pantalla cuando la app pasa a segundo plano, para que los datos
/// no salgan en la vista de apps abiertas, y avisar si alguien toma una captura.
struct PantallaPrivada: ViewModifier {
    @Environment(\.scenePhase) private var fase
    @State private var avisoCaptura = false

    func body(content: Content) -> some View {
        content
            .overlay {
                if fase != .active {
                    ZStack { Color(.systemBackground); Image(systemName: "lock.fill").font(.largeTitle) }
                        .ignoresSafeArea()
                }
            }
            .onReceive(NotificationCenter.default.publisher(for: UIApplication.userDidTakeScreenshotNotification)) { _ in
                avisoCaptura = true
            }
            .alert("Captura de pantalla", isPresented: $avisoCaptura) {
                Button("Entendido", role: .cancel) {}
            } message: {
                Text("Esta pantalla puede tener datos privados. Cuídela y no la comparta.")
            }
    }
}

extension View {
    func pantallaPrivada() -> some View { modifier(PantallaPrivada()) }
}
