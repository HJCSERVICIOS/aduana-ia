import XCTest

/// Mismos casos que android/app/src/test/.../FiltroTest.kt, para que ambas apps decidan igual.
final class FiltroTests: XCTestCase {
    func testNormalizar() {
        XCTAssertEqual(Filtro.normalizar("+51 999 111 222"), "999111222")
        XCTAssertEqual(Filtro.normalizar("0051999111222"), "999111222")
        XCTAssertEqual(Filtro.normalizar("+51 1 4567890"), "014567890")
        XCTAssertEqual(Filtro.normalizar(nil), "")
    }

    func testEmergencias() {
        XCTAssertTrue(Filtro.esEmergencia("105"))
        XCTAssertTrue(Filtro.esEmergencia("01116"))
        XCTAssertFalse(Filtro.esEmergencia("999111222"))
    }

    func testListaParaAppleOrdenadaSinEmergenciasNiCentral() {
        let lista = Filtro.listaParaBloquear(["999111333", "+51 999 111 222", "105", "988000000", "999111222"],
                                             numeroAduana: "988 000 000")
        XCTAssertEqual(lista, [51_999_111_222, 51_999_111_333])
    }

    func testCodigosDesvio() {
        XCTAssertEqual(Filtro.codigoDesvioOcupado("999111222"), "**67*+51999111222#")
        XCTAssertEqual(Filtro.codigoDesvioNoContesta("01 4567890"), "**61*+5114567890#")
    }

    func testSoloHttps() {
        XCTAssertTrue(Filtro.urlServidorValida("https://aduana.paenchanchar.com"))
        XCTAssertFalse(Filtro.urlServidorValida("http://aduana.paenchanchar.com"))
        XCTAssertFalse(Filtro.urlServidorValida("https://1.2.3.4:8080"))
    }
}
