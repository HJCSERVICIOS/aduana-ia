"""Pruebas de los arreglos P0 de la auditoría (Etapa 0)."""

from pathlib import Path

from app.config import EMERGENCIAS_PERU, TOPE_MINUTOS_TROLEO, Config
from app.emergencias import es_emergencia
from app.personajes import PERSONAJES
from app.prompts import instrucciones_sistema

RAIZ = Path(__file__).resolve().parents[1]


def test_prompt_no_ordena_ocultar_que_es_ia():
    for clave in PERSONAJES:
        p = instrucciones_sistema("Héctor", clave, 0)
        assert "Nunca reveles que eres una IA" not in p
        assert "no lo niegues" in p
        assert "asistente virtual" in p


def test_emergencias_de_peru():
    lista = list(EMERGENCIAS_PERU)
    for n in ("105", "106", "116", "01105", "1116"):
        assert es_emergencia(n, lista), n
    for n in ("", "999111222", "0105111222", "10599"):
        assert not es_emergencia(n, lista), n


def test_corte_duro_por_defecto_60_s():
    c = Config()
    assert c.segundos_corte_duro == 60
    assert c.minutos_max_troleo * 60 <= c.segundos_corte_duro
    assert TOPE_MINUTOS_TROLEO <= 1.5


def test_api_no_escucha_hacia_afuera():
    assert Config().api_host == "127.0.0.1"


def test_dialplan_sin_bucle_de_callerid():
    d = (RAIZ / "asterisk" / "extensions.conf").read_text()
    # Toda llamada que sale al celular del titular lleva el número de la central (el de Aduana, o el de
    # Secretaria VIP si llamaron a ese: NUMERO_SALIDA, que por defecto es NUMERO_ADUANA).
    lineas = d.splitlines()
    for i, l in enumerate(lineas):
        if "Dial(PJSIP/${MOVIL_TITULAR}@troncal" in l:
            previas = "\n".join(lineas[max(0, i - 3):i])
            assert "Set(CALLERID(num)=${NUMERO_SALIDA})" in previas, l
    assert "NUMERO_SALIDA=<NUMERO_ADUANA>" in d
    assert "S(${CORTE_DURO_S})" in d
    assert "PJSIP_HEADER(read,Diversion)" in d and "PJSIP_HEADER(read,History-Info)" in d


def test_vista_evidencia_cerrada():
    sql = (RAIZ.parent / "supabase" / "002_seguridad_evidencia.sql").read_text()
    assert "security_invoker = true" in sql
    assert "revoke all on public.evidencia_cobranza from public, anon, authenticated" in sql


def test_cierre_de_permisos_en_las_dos_bases():
    for archivo in ("006_aduana_cierre.sql", "007_secretaria_cierre.sql"):
        sql = (RAIZ.parent / "supabase" / archivo).read_text()
        for que in ("tables", "sequences", "functions"):
            assert f"revoke all on all {que}" in " ".join(sql.split())
        assert "alter default privileges revoke execute on functions from public" in sql
        assert "raise exception 'Tablas sin proteger" in sql


def test_ficha_sin_vendedor_va_como_null():
    import asyncio

    from secretaria.libreta import LibretaSupabase
    from secretaria.modelos import Ficha

    libreta, enviado = LibretaSupabase("https://x.supabase.co", "k"), {}

    async def _post(tabla, datos, upsert=False):
        enviado.update(datos)

    libreta._post = _post
    asyncio.run(libreta.guardar_ficha(Ficha("c1", "Estudio", "Ana")))
    assert enviado["vendedor"] is None
    assert libreta._ficha({**enviado, "creado": "2026-12-25"}).vendedor == ""


def _sesion_falsa(monkeypatch, transferida=False):
    import asyncio

    from app import llamada
    from app.almacen import AlmacenMemoria, Reputacion

    esperas = []
    sleep_real = asyncio.sleep

    async def sleep_rapido(s):
        esperas.append(s)
        await sleep_real(0)

    monkeypatch.setattr(llamada.asyncio, "sleep", sleep_rapido)

    class WorkerFalso:
        def __init__(self):
            self.frames = []

        async def queue_frame(self, f):
            self.frames.append(type(f).__name__)

    s = llamada.SesionLlamada(Config(), AlmacenMemoria(), None, "999111222", Reputacion())
    s.worker = WorkerFalso()
    s.transferida = transferida
    return s, esperas


def test_corte_duro_cuelga_a_los_60_s(monkeypatch):
    import asyncio

    s, esperas = _sesion_falsa(monkeypatch)
    asyncio.run(s.corte_duro())
    assert sum(esperas) == 60
    assert s.worker.frames == ["LLMMessagesAppendFrame", "EndFrame"]


def test_corte_duro_no_corta_llamada_transferida(monkeypatch):
    import asyncio

    s, _ = _sesion_falsa(monkeypatch, transferida=True)
    asyncio.run(s.corte_duro())
    assert s.worker.frames == []
