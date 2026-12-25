"""Protección común de la API: tope de tamaño de lo que se recibe y cabeceras de seguridad."""

from __future__ import annotations

MAX_CUERPO = 12 * 1024 * 1024   # la foto más grande que se acepta cabe; más que esto se corta sin leerlo


class CuerpoMuyGrande(Exception):
    pass


class Blindaje:
    """Middleware ASGI. Cuenta lo que LLEGA (no solo Content-Length, que se puede omitir o falsear)."""

    CABECERAS = ((b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"),
                 (b"referrer-policy", b"no-referrer"))

    def __init__(self, app, max_cuerpo: int = MAX_CUERPO):
        self.app, self.max = app, max_cuerpo

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        largo = dict(scope["headers"]).get(b"content-length", b"0")
        if not largo.isdigit() or int(largo) > self.max:
            return await self._rechazar(send)
        leido, pasado, empezo = 0, False, False

        async def recibir():
            nonlocal leido, pasado
            m = await receive()
            leido += len(m.get("body", b""))
            if leido > self.max:
                pasado = True
                raise CuerpoMuyGrande
            return m

        async def enviar(m):
            nonlocal empezo
            if pasado and not empezo:   # FastAPI convierte el corte en un 400: se contesta 413 al final
                return
            if m["type"] == "http.response.start":
                empezo = True
                ya = {k.lower() for k, _ in m["headers"]}
                m = {**m, "headers": [*m["headers"], *(c for c in self.CABECERAS if c[0] not in ya)]}
            await send(m)

        try:
            await self.app(scope, recibir, enviar)
        except CuerpoMuyGrande:
            pass
        if pasado and not empezo:
            await self._rechazar(send)

    @staticmethod
    async def _rechazar(send):
        await send({"type": "http.response.start", "status": 413, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": b'{"detail":"Demasiado grande"}'})
