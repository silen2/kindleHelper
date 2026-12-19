from __future__ import annotations

from ..value_objects import PageItem


def partition_pages_balanced(pages: list[PageItem], max_volume_mb: float) -> list[list[PageItem]]:
    """Split pages into balanced volumes each safely under max_volume_mb."""
    if not pages:
        return []
    if max_volume_mb <= 0:
        return [pages]

    hard_limit = max(256 * 1024, int(max_volume_mb * 1024 * 1024 * 0.94) - 64 * 1024)
    per_page_overhead = 1200

    total_est = sum(p.size_bytes + per_page_overhead for p in pages)
    if total_est <= hard_limit:
        return [pages]

    min_vols = max(2, int((total_est + hard_limit - 1) // hard_limit))
    soft_target = min(hard_limit, int((total_est / min_vols) * 1.04))

    buckets: list[list[PageItem]] = []
    cur_bucket: list[PageItem] = []
    cur_bytes = 0

    for page in pages:
        cost = page.size_bytes + per_page_overhead
        if cur_bucket and (
            cur_bytes + cost > hard_limit
            or (cur_bytes + cost > soft_target and len(buckets) + 1 < min_vols)
        ):
            buckets.append(cur_bucket)
            cur_bucket = [page]
            cur_bytes = cost
        else:
            cur_bucket.append(page)
            cur_bytes += cost

    if cur_bucket:
        buckets.append(cur_bucket)
    return buckets
