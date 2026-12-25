"""Optional NAVER place search and driving estimates for the trip form."""

import json
import os
import re
from datetime import datetime, timezone
from html import unescape
from typing import Annotated
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .regions import seoul_district

SEARCH_URL = "https://openapi.naver.com/v1/search/local.json"
DIRECTIONS_URL = "https://maps.apigw.ntruss.com/map-direction/v1/driving"
router = APIRouter(prefix="/api/maps", tags=["maps"])


class PlaceQuery(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class Point(BaseModel):
    model_config = ConfigDict(frozen=True)

    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]

    def as_parameter(self) -> str:
        return f"{self.longitude:.7f},{self.latitude:.7f}"


class DrivingQuery(BaseModel):
    origin: Point
    destination: Point


def request_json(url: str, parameters: dict[str, str], prefix: str, headers: tuple[str, str]) -> dict:
    client_id = os.getenv(f"{prefix}_CLIENT_ID", "").strip()
    client_secret = os.getenv(f"{prefix}_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        raise HTTPException(503, "지도 API가 아직 설정되지 않았습니다.")

    request = Request(f"{url}?{urlencode(parameters)}", headers={
        "Accept": "application/json", headers[0]: client_id, headers[1]: client_secret,
    })
    try:
        with urlopen(request, timeout=5) as response:
            data = json.load(response)
    except HTTPError as error:
        if error.code in (401, 403):
            raise HTTPException(503, "네이버 API 인증과 사용 권한을 확인하세요.") from error
        if error.code == 429:
            raise HTTPException(503, "네이버 API 호출 한도 또는 사용 설정을 확인하세요.") from error
        if url == DIRECTIONS_URL and error.code == 400:
            raise HTTPException(422, "자동차 경로를 찾을 수 없습니다. 승하차 지점을 확인하세요.") from error
        raise HTTPException(502, "네이버 API 요청에 실패했습니다.") from error
    except (URLError, TimeoutError, ValueError) as error:
        raise HTTPException(502, "네이버 API 응답을 받을 수 없습니다.") from error
    if not isinstance(data, dict):
        raise HTTPException(502, "네이버 API 응답 형식을 확인할 수 없습니다.")
    return data


@router.post("/places")
def search_places(payload: PlaceQuery):
    data = request_json(
        SEARCH_URL, {"query": payload.query, "display": "5"}, "NAVER_SEARCH",
        ("X-Naver-Client-Id", "X-Naver-Client-Secret"),
    )
    if not isinstance(data.get("items"), list):
        raise HTTPException(502, "장소 검색 응답 형식을 확인할 수 없습니다.")
    places = []
    for item in data["items"][:5]:
        try:
            title = unescape(re.sub(r"<[^>]*>", "", item["title"])).strip()[:80]
            point = Point(
                longitude=int(item["mapx"]) / 10_000_000,
                latitude=int(item["mapy"]) / 10_000_000,
            )
            address = item.get("roadAddress") or item.get("address") or ""
        except (KeyError, TypeError, ValueError):
            continue
        if title and isinstance(address, str):
            places.append({
                "title": title, "address": address, "point": point, "district": seoul_district(address),
            })
    return places


@router.post("/route")
def driving_estimate(payload: DrivingQuery):
    origin = payload.origin.as_parameter()
    destination = payload.destination.as_parameter()
    if origin == destination:
        raise HTTPException(422, "승차와 하차 지점이 같습니다.")
    data = request_json(
        DIRECTIONS_URL, {"start": origin, "goal": destination, "option": "traoptimal"},
        "NAVER_MAPS", ("X-NCP-APIGW-API-KEY-ID", "X-NCP-APIGW-API-KEY"),
    )
    try:
        summary = data["route"]["traoptimal"][0]["summary"]
        duration = summary["duration"]
        distance = summary["distance"]
        toll_fare = summary["tollFare"]
    except (KeyError, IndexError, TypeError) as error:
        raise HTTPException(502, "경로 요약 정보를 확인할 수 없습니다.") from error
    if data.get("code") != 0 or any(
        type(value) is not int or value < 0 for value in (duration, distance, toll_fare)
    ):
        raise HTTPException(502, "경로 요약 정보를 확인할 수 없습니다.")
    return {
        "duration_ms": duration,
        "distance_m": distance,
        "toll_fare": toll_fare,
        "queried_at": datetime.now(timezone.utc).isoformat(),
    }
