import httpx

from .._shareability import jsonlib

class Response(httpx.Response):
    """httpx.Response que sabe se transformar em dict/list com o jsonlib (orjson).

    O restapi.request já devolve esta classe, então:

        r = await restapi.request("users/@me")
        data = r.dict()

    `json()` também passa a usar o orjson (os kwargs do json.loads são ignorados).
    Corpo vazio (204, por exemplo) devolve None em vez de levantar erro.
    """

    def dict(self):
        content = self.content
        if not content:
            return None

        return jsonlib.loads(content)

    def json(self, **kwargs):
        return self.dict()
