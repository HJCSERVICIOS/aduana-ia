import SwiftUI
import WebKit

/// Términos y Condiciones y Política de Privacidad.
enum Legal {
    enum Documento: String, Identifiable {
        case terminos, privacidad
        var id: String { rawValue }
        var titulo: String { self == .terminos ? "Términos y Condiciones" : "Política de Privacidad" }
    }

    static let web = "https://aduana.paenchanchar.com"

    // Igual que servidor/herramientas/legal/datos.json (lo revisa tests/test_legal.py).
    // Al cambiarla, la app vuelve a pedir que acepten.
    static let version = "2026-12-25"

    static let casilla = "He leído y acepto los [Términos y Condiciones](legal:terminos) y la [Política de Privacidad](legal:privacidad) de Aduana IA. Entiendo y autorizo que las llamadas desviadas a la central de Aduana IA serán atendidas, procesadas y grabadas por un sistema automatizado, conforme a la ley vigente."

    static var aceptado: Bool {
        get { Ajustes().legalAceptado == version }
        set { Ajustes().legalAceptado = newValue ? version : "" }
    }

    /// Copia que viene dentro de la app (servidor/legal).
    static func copia(_ d: Documento, _ ext: String) -> URL? {
        Bundle.main.url(forResource: d.rawValue, withExtension: ext)
    }
}

/// Casilla que nunca viene marcada (Apple lo exige). Tocar un enlace abre el documento, no la marca.
struct CasillaLegal: View {
    @Binding var aceptado: Bool
    @State private var documento: Legal.Documento?

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Button { aceptado.toggle() } label: {
                Image(systemName: aceptado ? "checkmark.square.fill" : "square")
                    .font(.title2)
                    .frame(width: 44, height: 44)
            }
            .buttonStyle(.plain)
            .foregroundStyle(aceptado ? Color.accentColor : Color.secondary)
            .accessibilityLabel("Acepto los Términos y Condiciones y la Política de Privacidad, y autorizo la grabación de las llamadas desviadas")
            .accessibilityValue(aceptado ? "Marcada" : "Sin marcar")
            Text((try? AttributedString(markdown: Legal.casilla)) ?? AttributedString(Legal.casilla))
                .font(.subheadline)
                .environment(\.openURL, OpenURLAction { url in
                    documento = Legal.Documento(rawValue: url.absoluteString.replacingOccurrences(of: "legal:", with: ""))
                    return .handled
                })
        }
        .onChange(of: aceptado) { _, nuevo in Legal.aceptado = nuevo }
        .sheet(item: $documento) { DocumentoLegal(documento: $0) }
    }
}

/// Las dos filas de la sección «Legal» de Ajustes.
struct FilasLegales: View {
    @State private var documento: Legal.Documento?

    var body: some View {
        Section("Legal") {
            Button("📄 Términos y Condiciones") { documento = .terminos }
            Button("🔒 Política de Privacidad") { documento = .privacidad }
        }
        .sheet(item: $documento) { DocumentoLegal(documento: $0) }
    }
}

/// Navegador interno de los documentos legales.
struct DocumentoLegal: View {
    let documento: Legal.Documento
    @Environment(\.dismiss) private var cerrar
    @State private var pdf: Legal.Documento?

    var body: some View {
        NavigationStack {
            NavegadorLegal(documento: documento) { pdf = $0 }
                .ignoresSafeArea(edges: .bottom)
                .navigationTitle(documento.titulo)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cerrar") { cerrar() } }
                }
        }
        .sheet(item: $pdf) { d in
            if let archivo = Legal.copia(d, "pdf") { CompartirArchivo(archivo: archivo) }
        }
    }
}

/// Abre la página publicada; si no hay internet o todavía no está publicada, la copia de la app.
private struct NavegadorLegal: UIViewRepresentable {
    let documento: Legal.Documento
    let alPedirPdf: (Legal.Documento) -> Void

    func makeCoordinator() -> Coordinador { Coordinador(documento, alPedirPdf) }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.defaultWebpagePreferences.allowsContentJavaScript = false   // las páginas son solo texto
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = context.coordinator
        web.allowsBackForwardNavigationGestures = true
        if let url = URL(string: "\(Legal.web)/\(documento.rawValue).html") {
            web.load(URLRequest(url: url, timeoutInterval: 10))
        }
        return web
    }

    func updateUIView(_ web: WKWebView, context: Context) {}

    final class Coordinador: NSObject, WKNavigationDelegate {
        private var actual: Legal.Documento
        private let alPedirPdf: (Legal.Documento) -> Void

        init(_ documento: Legal.Documento, _ alPedirPdf: @escaping (Legal.Documento) -> Void) {
            actual = documento
            self.alPedirPdf = alPedirPdf
        }

        func webView(_ web: WKWebView, decidePolicyFor accion: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = accion.request.url else { return decisionHandler(.cancel) }
            let d = Legal.Documento(rawValue: url.deletingPathExtension().lastPathComponent)
            if let d, url.pathExtension == "pdf" {
                alPedirPdf(d)
                return decisionHandler(.cancel)
            }
            if url.isFileURL || url.host == URL(string: Legal.web)?.host {
                if let d { actual = d }
                return decisionHandler(.allow)
            }
            UIApplication.shared.open(url)
            decisionHandler(.cancel)
        }

        func webView(_ web: WKWebView, decidePolicyFor respuesta: WKNavigationResponse,
                     decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            if respuesta.isForMainFrame, let r = respuesta.response as? HTTPURLResponse, r.statusCode >= 400 {
                decisionHandler(.cancel)
                return abrirCopia(web)
            }
            decisionHandler(.allow)
        }

        func webView(_ web: WKWebView, didFailProvisionalNavigation _: WKNavigation!, withError error: Error) {
            // Los avisos de "cancelado" y "política" los provoca esta misma clase (PDF, enlaces, error 404).
            let e = error as NSError
            if e.code == NSURLErrorCancelled || e.domain == "WebKitErrorDomain" { return }
            abrirCopia(web)
        }

        private func abrirCopia(_ web: WKWebView) {
            guard let archivo = Legal.copia(actual, "html") else { return }
            web.loadFileURL(archivo, allowingReadAccessTo: archivo.deletingLastPathComponent())
        }
    }
}

/// Hoja del iPhone para guardar el PDF en Archivos o compartirlo.
private struct CompartirArchivo: UIViewControllerRepresentable {
    let archivo: URL
    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: [archivo], applicationActivities: nil)
    }
    func updateUIViewController(_ vc: UIActivityViewController, context: Context) {}
}
