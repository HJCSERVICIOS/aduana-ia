import SwiftUI

/// Pantalla principal (esqueleto, igual que en Android). Aquí irán: resumen del día, recados,
/// agenda, «Darle órdenes» y la guía del desvío de llamadas.
/// En iPhone NO hay precios, Yape ni botón de pagar: la app es gratis y el servicio se contrata
/// por WhatsApp (norma 3.1.3(f) de Apple). Las actualizaciones las da la App Store.
struct InicioView: View {
    @Binding var conectado: Bool
    @State private var saludo = "Cargando…"
    @State private var confirmarBorrado = false

    private var llave: String? { Llavero.leer(Llavero.llaveSesion) }

    var body: some View {
        NavigationStack {
            List {
                Section { Text(saludo).font(.title2) }
                Section {
                    Button("Salir de este celular") { Task { await salir() } }
                    Button("Borrar mi cuenta", role: .destructive) { confirmarBorrado = true }
                }
            }
            .navigationTitle("Secretaria VIP")
            .task { await cargar() }
            .refreshable { await cargar() }
            .confirmationDialog("¿Borrar su cuenta?", isPresented: $confirmarBorrado, titleVisibility: .visible) {
                Button("Sí, borrar todo", role: .destructive) { Task { await borrarCuenta() } }
            } message: {
                Text("Se borran sus datos, recados y grabaciones. No se puede deshacer.")
            }
        }
    }

    private func cargar() async {
        do {
            let r = try await servidor.pedir("GET", "/app/yo", llave: llave)
            saludo = "Hola, \(r["nombre"] as? String ?? "")"
        } catch let f as Servidor.Falla where f.codigo == 401 {
            volverAEntrar()
        } catch {
            saludo = "Sin conexión. Intente de nuevo."
        }
    }

    private func salir() async {
        _ = try? await servidor.pedir("POST", "/app/salir", cuerpo: [:], llave: llave)
        volverAEntrar()
    }

    /// Apple exige que la cuenta se pueda borrar desde la app (norma 5.1.1(v)).
    private func borrarCuenta() async {
        do {
            _ = try await servidor.pedir("POST", "/app/borrar-cuenta", cuerpo: [:], llave: llave)
            volverAEntrar()
        } catch {
            saludo = "No se pudo borrar ahora: \(error.localizedDescription)"
        }
    }

    private func volverAEntrar() {
        Llavero.borrar(Llavero.llaveSesion)
        conectado = false
    }
}
