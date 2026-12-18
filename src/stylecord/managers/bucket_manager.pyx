from ..compatibility.smart_collections import SmartCache, SmartCounter
from ..http.route import Route
from ..http.buckets import Bucket

"""
CACHES ─
_make_bucket_ttl_policy, _default_on_bucket_delete
"""
def _make_bucket_ttl_policy(double base_ttl):
    def _policy(object bucket):
        cdef double reset_after = getattr(bucket, "reset_after", 0.0) or 0.0
        if reset_after > 0.0:
            return reset_after + 5.0
        return base_ttl
    return _policy


cpdef void _default_on_bucket_delete(object key, object value, str reason):
    pass


#=======================#
cdef class BucketManager:
    cdef object _metrics
    cdef object buckets
    cdef object _on_delete

    def __cinit__(
        self,
        object on_delete = None,
        *,
        int maxsize = 2048,
        int metrics_maxsize = 1024,
        double base_ttl = 300.0,
    ):
        self._on_delete = on_delete if on_delete is not None else _default_on_bucket_delete
        self.base_ttl = base_ttl
        self.metrics_maxsize = metrics_maxsize
        
        self.metrics = SmartCounter(maxsize=self.metrics_maxsize)
        self.buckets = SmartCache(
            maxsize=maxsize,
            default_ttl=self.base_ttl,
            type_rules={
                Bucket: _make_bucket_ttl_policy(self.base_ttl),
            },
            on_delete=_on_delete,
        )

    async def get_bucket(self, object route):
        cdef str key = route.bucket_key()
        cdef bint had_key = await self.buckets.ahas(key)

        cdef object bucket = await self.buckets.aget_or_set(
            key,
            loader=lambda: Bucket(route=route),
        )

        if not had_key:
            await self.metrics.ainc("BUCKET", amount=1, initial=0)

        return bucket

    async def get_bucket_metrics(self) -> int:
        return await self.metrics.aget("BUCKET", default=0)

    async def clear(self):
        await self.buckets.aclear()

    def __repr__(self):
        return (
            f"<{type(self).__name__} "
            f"buckets={len(self.buckets)} "
            f"base_ttl={self._base_ttl}>"
        )
