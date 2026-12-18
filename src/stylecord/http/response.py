import httpx

from ..compatibility import jsonlib

class Response(httpx.Response):
    @property
    def dict(self):
        content = self.content
        if not content:
            return None

        return jsonlib.loads(content)

    #def json(self, **kwargs):
    #    return self.dict()