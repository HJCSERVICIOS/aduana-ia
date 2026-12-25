import SwiftUI

@main
struct AduanaApp: App {
    var body: some Scene {
        WindowGroup {
            TabView {
                GuiaView().tabItem { Label("Activar", systemImage: "checklist") }
                MisNumerosView().tabItem { Label("Mis números", systemImage: "person.crop.circle.badge.xmark") }
                AjustesView().tabItem { Label("Ajustes", systemImage: "gearshape") }
            }
            .pantallaPrivada()
        }
    }
}
