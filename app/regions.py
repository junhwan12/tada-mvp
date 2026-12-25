"""Seoul districts used to confirm that a trip was accepted inside Seoul."""

from typing import Literal, get_args

SeoulDistrict = Literal[
    "강남구", "강동구", "강북구", "강서구", "관악구", "광진구", "구로구", "금천구", "노원구",
    "도봉구", "동대문구", "동작구", "마포구", "서대문구", "서초구", "성동구", "성북구", "송파구",
    "양천구", "영등포구", "용산구", "은평구", "종로구", "중구", "중랑구",
]
SEOUL_DISTRICTS = frozenset(get_args(SeoulDistrict))


def seoul_district(address: str) -> str | None:
    """Return the district of a Seoul address such as '서울특별시 중구 세종대로 1'."""
    parts = address.split()
    if len(parts) >= 2 and parts[0] in ("서울", "서울시", "서울특별시") and parts[1] in SEOUL_DISTRICTS:
        return parts[1]
    return None
