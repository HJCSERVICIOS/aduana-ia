import Foundation

/// Habla con nuestro servidor. Solo HTTPS: el iPhone (App Transport Security) rechaza http.
struct Servidor {
    struct Falla: LocalizedError {
        let codigo: Int
        let mensaje: String
        var errorDescription: String? { mensaje }
    }

    let base: String

    func pedir(_ metodo: String, _ ruta: String, cuerpo: [String: Any]? = nil,
               llave: String? = nil, encabezados: [String: String] = [:]) async throws -> [String: Any] {
        guard base.hasPrefix("https://"), let url = URL(string: base + ruta) else {
            throw Falla(codigo: 0, mensaje: "La dirección del servidor debe empezar con https://")
        }
        var r = URLRequest(url: url, timeoutInterval: 20)
        r.httpMethod = metodo
        if let llave { r.setValue("Bearer \(llave)", forHTTPHeaderField: "Authorization") }
        encabezados.forEach { r.setValue($0.value, forHTTPHeaderField: $0.key) }
        if let cuerpo {
            r.setValue("application/json", forHTTPHeaderField: "Content-Type")
            r.httpBody = try JSONSerialization.data(withJSONObject: cuerpo)
        }
        let (datos, resp) = try await URLSession.shared.data(for: r)
        let codigo = (resp as? HTTPURLResponse)?.statusCode ?? 0
        let json = (try? JSONSerialization.jsonObject(with: datos)) as? [String: Any] ?? [:]
        guard (200...299).contains(codigo) else {
            let detalle = json["detail"] as? String
            throw Falla(codigo: codigo, mensaje: detalle ?? "Error \(codigo)")
        }
        return json
    }
}
